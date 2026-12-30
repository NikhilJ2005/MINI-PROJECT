"""
SkillSync backend: ranks resumes for a job and shows the resume line behind each skill.

- jobs_api.py       recruiters: jobs, applicants, decisions, interview questions, Excel
- candidate_api.py  candidates: check one resume against a job
- main.py           startup, security headers, cleanup, and serving the website

Run with: uvicorn main:app --reload --port 8000
"""

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# Settings are read when the modules below load, so .env has to come first.
load_dotenv()

from candidate_api import create_candidate_router
from data.dataset_loader import DatasetLoader
from jobs_api import create_jobs_router
from modules.auth import ReportTokens
from modules.database import Database
from modules.feature_engineering import FeatureEngineer
from modules.github_analyzer import GitHubAnalyzer
from modules.groq_llm import is_available as groq_available
from modules.job_store import WORKSPACE_DAYS, JobStore
from modules.ml_model import SkillGapMLModel
from modules.report_generator import ReportGenerator
from modules.resume_parser import (
    ResumeParser, compile_skill_patterns, set_compiled_patterns, set_flat_skills, set_skill_aliases,
)
from modules.skill_gap_analyzer import SkillGapAnalyzer

VERSION = "2.1.0"
BACKEND_DIR = Path(__file__).resolve().parent
ON_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT_NAME") or os.getenv("RAILWAY_ENVIRONMENT"))


def client_ip(request: Request) -> str:
    """
    The visitor's address, for rate limiting.

    Behind Railway every request comes from its proxy, which puts the visitor in
    X-Real-IP. Elsewhere that header could be faked, so it is ignored.
    """
    if ON_RAILWAY:
        return request.headers.get("x-real-ip") or get_remote_address(request)
    return get_remote_address(request)


limiter = Limiter(key_func=client_ip)


class AppState:
    """Everything that is loaded once at startup and shared by all requests."""
    job_roles: Dict[str, Dict]
    skills_master: Dict[str, List[str]]
    resume_parser: ResumeParser
    github_analyzer: GitHubAnalyzer
    feature_engineer: FeatureEngineer
    ml_model: SkillGapMLModel
    skill_gap_analyzer: SkillGapAnalyzer
    report_generator: ReportGenerator
    db: Database
    jobs: JobStore
    tokens: ReportTokens


state = AppState()


# ---------------------------------------------------------------------------
#  Startup and cleanup
# ---------------------------------------------------------------------------
def _load_data(name: str) -> Dict:
    return json.loads((BACKEND_DIR / "data" / name).read_text(encoding="utf-8"))


def start_up() -> None:
    state.job_roles = _load_data("job_roles.json")
    state.skills_master = _load_data("skills_master.json")
    aliases = _load_data("skill_aliases.json")
    set_skill_aliases(aliases)
    set_compiled_patterns(compile_skill_patterns(state.skills_master, aliases))
    set_flat_skills(state.skills_master)

    state.resume_parser = ResumeParser()
    state.github_analyzer = GitHubAnalyzer(github_token=os.getenv("GITHUB_TOKEN") or None)
    state.feature_engineer = FeatureEngineer()
    state.skill_gap_analyzer = SkillGapAnalyzer(skills_master=state.skills_master)
    state.report_generator = ReportGenerator()

    state.db = Database()
    state.jobs = JobStore(state.db)
    state.tokens = ReportTokens(
        os.getenv("SECRET_KEY") or state.db.get_or_create_setting("secret_key", secrets.token_urlsafe(32)))

    state.ml_model = SkillGapMLModel()
    if not state.ml_model.load_models():
        logger.info("No saved models found, so training them now")
        X, y, source = DatasetLoader().load_training_data()
        state.ml_model.train(X, y, dataset_source=source, use_cross_validation=True)
    logger.info(f"SkillSync {VERSION} is ready (AI {'on' if groq_available() else 'off'})")


def delete_old_data() -> None:
    """Keep the promise that uploads are deleted after a week."""
    expired = state.jobs.delete_expired()
    old = state.db.delete_candidates_before(time.time() - WORKSPACE_DAYS * 86400)
    if expired or old:
        logger.info(f"[Cleanup] Deleted {expired} expired workspaces and {old} old checks")


async def _cleanup_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(delete_old_data)
        except Exception as e:
            logger.error(f"[Cleanup] Failed, will try again in an hour: {e}")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_up()
    cleanup = asyncio.create_task(_cleanup_loop())
    yield
    cleanup.cancel()
    await state.github_analyzer.close()
    state.db.close()


# ---------------------------------------------------------------------------
#  The app
# ---------------------------------------------------------------------------
app = FastAPI(
    title="SkillSync API",
    description="Ranks resumes for a job and shows the resume line behind each skill.",
    version=VERSION,
    lifespan=lifespan,
    redoc_url=None,
)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def too_many_requests(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        {"detail": "Too many requests. Please wait a minute and try again."}, status_code=429)


# The website and API share one address, so other sites need no access by default.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", *filter(None, (
        origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip() != "*"))],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Analysis-Token", "X-Workspace-Token"],
    expose_headers=["Content-Disposition"],
)

_CONTENT_POLICY = (
    "default-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
# The API page at /docs loads its viewer from a public library host.
_DOCS_POLICY = (
    "default-src 'self'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src data: https://fastapi.tiangolo.com; frame-ancestors 'none'"
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": _DOCS_POLICY if request.url.path == "/docs" else _CONTENT_POLICY,
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    })
    if ON_RAILWAY:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.get("/health")
async def health():
    """Cheap on purpose: hosts call this every few seconds."""
    return {"status": "running", "version": VERSION}


@app.get("/config")
def config():
    """Which parts are switched on, to check a deployment at a glance."""
    return {"version": VERSION, "ai_enabled": groq_available(), "storage": state.db.storage}


app.include_router(create_jobs_router(state, limiter))
app.include_router(create_candidate_router(state, limiter))


# ---------------------------------------------------------------------------
#  The website (built into ./static by the Dockerfile)
# ---------------------------------------------------------------------------
STATIC_DIR = BACKEND_DIR / "static"
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def website(path: str):
        file = (STATIC_DIR / path).resolve()
        if file.is_relative_to(STATIC_DIR) and file.is_file():
            return FileResponse(file)
        # The page may change with the next deploy, so browsers must always ask for it.
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
