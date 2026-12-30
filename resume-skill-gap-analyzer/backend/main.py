"""
=============================================================================
 Automated Recruiting Platform — FastAPI Backend
=============================================================================
 Full-stack recruiting platform that analyzes resumes and GitHub profiles
 against target job roles using ML. Supports:
   - Single resume analysis
   - Batch multi-resume upload with candidate ranking
   - Candidate database (Postgres, or SQLite when running locally)
   - Side-by-side candidate comparison
   - Auto-extraction of GitHub URLs from resumes
   - Deep GitHub repo analysis (deps, READMEs, commit activity)
   - Job description parsing for custom roles
   - Dashboard analytics

 Run with: uvicorn main:app --reload --port 8000
=============================================================================
"""

import asyncio
import io
import json
import os
import re
import secrets
import textwrap
import time
from contextlib import asynccontextmanager
from typing import Dict, List, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field, ValidationError
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# Settings are read when the modules below load, so .env has to come first.
load_dotenv()

# Import all pipeline modules
from modules.auth import AuthService
from modules.config import UNSAFE_CODE_RUNNER_ENABLED
from modules.job_store import WORKSPACE_DAYS, JobStore
from modules.resume_parser import (
    ResumeParser, compile_skill_patterns, find_skills, set_compiled_patterns,
    set_flat_skills, set_skill_aliases,
)
from modules.github_analyzer import GitHubAnalyzer
from modules.feature_engineering import FeatureEngineer
from modules.ml_model import SkillGapMLModel
from modules.skill_gap_analyzer import SkillGapAnalyzer
from modules.report_generator import ReportGenerator
from modules.database import Database
from modules.groq_llm import (
    is_available as groq_available,
    extract_skills_with_llm,
    generate_ai_feedback,
    generate_interview_questions,
    generate_learning_path,
    generate_candidate_summary,
    generate_batch_executive_report,
    generate_jd_skills_extraction,
    generate_skill_credibility_assessment,
    generate_role_fit_narrative,
)
from modules.code_quality_analyzer import (
    analyze_code_quality,
    analyze_code_batch,
    is_code_file,
    detect_language,
)
from modules.web_search import (
    is_available as serper_available,
    enrich_learning_path,
)
from data.dataset_loader import DatasetLoader
from jobs_api import create_jobs_router

# ---------------------------------------------------------------------------
#  Load Environment Variables
# ---------------------------------------------------------------------------
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

RECRUITER_PASSWORD = os.getenv("RECRUITER_PASSWORD", "")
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


# Rate limiter
limiter = Limiter(key_func=client_ip)

# ---------------------------------------------------------------------------
#  Application State — all pipeline components in one place
# ---------------------------------------------------------------------------
class AppState:
    """Holds all pipeline components. Initialized once at startup."""
    def __init__(self):
        self.job_roles_data: Dict = {}
        self.builtin_roles: frozenset = frozenset()
        self.auth: AuthService = None                    # type: ignore
        self.skills_master: Dict[str, List[str]] = {}
        self.resume_parser: ResumeParser = None          # type: ignore
        self.github_analyzer: GitHubAnalyzer = None      # type: ignore
        self.feature_engineer: FeatureEngineer = None    # type: ignore
        self.ml_model: SkillGapMLModel = None            # type: ignore
        self.skill_gap_analyzer: SkillGapAnalyzer = None # type: ignore
        self.report_generator: ReportGenerator = None    # type: ignore
        self.dataset_loader: DatasetLoader = None        # type: ignore
        self.db: Database = None                         # type: ignore
        self.jobs: JobStore = None                       # type: ignore
        self.last_retrain_time: float = 0.0

state = AppState()


def delete_old_data() -> None:
    """Keep the promise that uploads are deleted after a week."""
    expired = state.jobs.delete_expired()
    old = state.db.delete_candidates_before(time.time() - WORKSPACE_DAYS * 86400)
    if expired or old:
        logger.info(f"[Cleanup] Deleted {expired} expired workspaces and {old} old analyses")


async def _cleanup_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(delete_old_data)
        except Exception as e:
            logger.error(f"[Cleanup] Failed, will try again in an hour: {e}")
        await asyncio.sleep(3600)


# ---------------------------------------------------------------------------
#  Application Lifespan
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("AUTOMATED RECRUITING PLATFORM — Starting Up")

    # Load data files
    data_dir = os.path.join(os.path.dirname(__file__), "data")

    with open(os.path.join(data_dir, "job_roles.json"), "r") as f:
        state.job_roles_data = json.load(f)
    # Validate job roles structure
    for role_name, role_data in state.job_roles_data.items():
        if "required_skills" not in role_data:
            logger.warning(f"Job role '{role_name}' missing 'required_skills' — adding empty list")
            role_data["required_skills"] = []
        if "nice_to_have" not in role_data:
            role_data["nice_to_have"] = []
    logger.info(f"Loaded {len(state.job_roles_data)} job roles.")

    with open(os.path.join(data_dir, "skills_master.json"), "r") as f:
        state.skills_master = json.load(f)
    total_skills = sum(len(v) for v in state.skills_master.values())
    logger.info(f"Loaded {total_skills} skills across {len(state.skills_master)} categories.")

    # Load skill aliases
    skill_aliases = {}
    aliases_path = os.path.join(data_dir, "skill_aliases.json")
    if os.path.exists(aliases_path):
        with open(aliases_path, "r") as f:
            skill_aliases = json.load(f)
        set_skill_aliases(skill_aliases)
        logger.info(f"Loaded {len(skill_aliases)} skill aliases.")

    # Pre-compile regex patterns for skill matching (used across all modules)
    compiled_patterns = compile_skill_patterns(state.skills_master, skill_aliases)
    set_compiled_patterns(compiled_patterns)
    logger.info(f"Pre-compiled {len(compiled_patterns)} skill regex patterns.")

    # Flatten skills_master once for reuse across modules
    set_flat_skills(state.skills_master)

    # Initialize pipeline modules
    logger.info("Initializing pipeline modules...")
    state.resume_parser = ResumeParser()
    state.github_analyzer = GitHubAnalyzer(github_token=GITHUB_TOKEN if GITHUB_TOKEN else None)
    state.feature_engineer = FeatureEngineer()
    state.ml_model = SkillGapMLModel()
    state.skill_gap_analyzer = SkillGapAnalyzer(skills_master=state.skills_master)
    state.report_generator = ReportGenerator()
    state.dataset_loader = DatasetLoader()
    state.db = Database()
    state.jobs = JobStore(state.db)

    # Roles recruiters created earlier. Built-in roles always win a name clash.
    state.builtin_roles = frozenset(state.job_roles_data)
    state.job_roles_data = {**state.db.get_custom_roles(), **state.job_roles_data}

    secret = os.getenv("SECRET_KEY") or state.db.get_or_create_setting(
        "secret_key", secrets.token_urlsafe(32)
    )
    state.auth = AuthService(secret, RECRUITER_PASSWORD)
    if not state.auth.login_enabled:
        logger.warning("[Security] RECRUITER_PASSWORD is not set, so recruiter features are locked.")
    if UNSAFE_CODE_RUNNER_ENABLED:
        logger.warning("[Security] The code runner is ON. Submitted code can read this server's secrets.")

    # Load saved models or train fresh
    models_loaded = state.ml_model.load_models()
    if not models_loaded:
        logger.info("Training ML models from scratch...")
        X, y, source = state.dataset_loader.load_training_data()
        state.ml_model.train(X, y, dataset_source=source, use_cross_validation=True)
    else:
        logger.info("Using cached models — skipping retraining")

    # Check Groq LLM availability
    llm_status = "enabled" if groq_available() else "disabled (set GROQ_API_KEY to enable)"
    logger.info(f"Groq LLM integration: {llm_status}")

    logger.info(f"Server ready | LR acc: {state.ml_model.lr_accuracy}% | "
                f"DT acc: {state.ml_model.dt_accuracy}% | "
                f"Roles: {len(state.job_roles_data)} | Skills: {total_skills}")

    cleanup = asyncio.create_task(_cleanup_loop())
    yield
    cleanup.cancel()

    if state.github_analyzer:
        await state.github_analyzer.close()
    state.db.close()
    logger.info("Shutting down Automated Recruiting Platform.")


# ---------------------------------------------------------------------------
#  Create FastAPI Application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Automated Recruiting Platform",
    description="Analyzes resumes and GitHub profiles to rank candidates for target job roles using ML.",
    version="2.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        {"detail": "Too many requests. Please wait a minute and try again."}, status_code=429
    )


# ---------------------------------------------------------------------------
#  Access control
# ---------------------------------------------------------------------------
def is_recruiter(authorization: str = Header("")) -> bool:
    scheme, _, token = authorization.partition(" ")
    return scheme.lower() == "bearer" and state.auth.is_recruiter(token)


def require_recruiter(recruiter: bool = Depends(is_recruiter)) -> None:
    if not recruiter:
        raise HTTPException(401, "Please sign in as a recruiter.")


def require_analysis_access(
    analysis_id: int,
    recruiter: bool = Depends(is_recruiter),
    authorization: str = Header(""),
    x_analysis_token: str = Header(""),
) -> bool:
    """Allow recruiters, or the candidate holding this analysis's token."""
    if not recruiter and not state.auth.can_open_analysis(analysis_id, x_analysis_token):
        if authorization:
            raise HTTPException(401, "Please sign in as a recruiter.")
        # Same answer as a missing analysis, so IDs can't be probed.
        raise HTTPException(404, "Analysis not found.")
    return recruiter


# Written about the candidate for the hiring team, so never sent to the candidate.
RECRUITER_ONLY_SECTIONS = (
    "ai_candidate_summary", "ai_skill_credibility", "ai_role_fit_narrative", "ai_culture_fit",
)


def visible_report(report: Dict, recruiter: bool) -> Dict:
    if recruiter:
        return report
    return {k: v for k, v in report.items() if k not in RECRUITER_ONLY_SECTIONS}


# CORS — allow Railway domain + any env-configured origins
_default_origins = [
    "https://mini-project-production-b783.up.railway.app",
    "http://localhost:5173",   # Vite dev server
    "http://localhost:8000",   # Local backend
]
_env_origins = os.getenv("CORS_ORIGINS", "")
if _env_origins == "*":
    logger.warning("[Security] CORS_ORIGINS='*' is unsafe with credentials; using defaults")
    cors_origins = _default_origins
elif _env_origins:
    cors_origins = list(set(_default_origins + _env_origins.split(",")))
else:
    cors_origins = _default_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Requested-With", "X-Analysis-Token", "X-Workspace-Token"],
    expose_headers=["Content-Disposition"],
)


# Security headers middleware
@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'"
    )
    return response


# ---------------------------------------------------------------------------
#  Pydantic Models
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    password: str = Field(max_length=500)


class CustomRole(BaseModel):
    required_skills: List[str] = Field(max_length=200)
    nice_to_have: List[str] = Field(default=[], max_length=200)


class TextAnalyzeRequest(BaseModel):
    resume_text: str = Field(max_length=500_000)
    github_username: str = Field(default="", max_length=39)
    target_role: str = Field(max_length=200)
    custom_role: str = Field(default="", max_length=20_000)


class CompareRequest(BaseModel):
    candidate_ids: List[int]
    target_role: str = Field(max_length=200)


class JobDescriptionRequest(BaseModel):
    description: str = Field(max_length=100_000)
    role_name: str = Field(default="", max_length=200)


# ---------------------------------------------------------------------------
#  Helper: Run full analysis pipeline for one candidate
# ---------------------------------------------------------------------------
async def _run_single_analysis(
    resume_text: str,
    claimed_skills: List[str],
    github_username: str,
    target_role: str,
    personal_info: Dict = None,
    filename: str = "",
    role_data: Dict = None,
    for_recruiter: bool = True,
) -> Dict:
    """Run the full pipeline for a single candidate. Returns report + metadata."""
    role_data = role_data or state.job_roles_data[target_role]

    # GitHub analysis — auto-detect username from resume if not provided
    if not github_username and personal_info and personal_info.get("github_username"):
        github_username = personal_info["github_username"]

    github_result = {"status": "not_provided", "demonstrated_skills": [], "repos_analyzed": 0,
                     "raw_languages": {}, "raw_topics": [],
                     "commit_activity": {}, "error": "No GitHub username provided"}
    demonstrated_skills = []

    # Validate GitHub username format (1-39 chars, alphanumeric + hyphens)
    _gh_user_re = re.compile(r'^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?$')
    if github_username and not _gh_user_re.match(github_username):
        logger.warning(f"[Security] Invalid GitHub username format, skipping: {github_username!r}")
        github_username = ""
        github_result.update(status="not_found", error="That is not a valid GitHub username")

    if github_username:
        try:
            github_result = await state.github_analyzer.analyze_github_profile(
                github_username, state.skills_master, analyze_code=True,
            )
            demonstrated_skills = github_result["demonstrated_skills"]
        except Exception as e:
            logger.exception(f"GitHub analysis failed: {e}")
            github_result.update(status="unavailable", error="GitHub analysis failed")

    # The rest is blocking (ML and AI calls), so keep it off the event loop.
    return await asyncio.to_thread(
        _build_report, resume_text, claimed_skills, demonstrated_skills, github_username,
        github_result, role_data, target_role, personal_info, filename, for_recruiter,
    )


def _analysis_warnings(github_result: Dict, ai_failed: bool) -> List[str]:
    """Plain-language notes about anything that limits how far to trust a report."""
    warnings = []
    status = github_result.get("status")
    if status == "unavailable":
        warnings.append(
            "GitHub could not be checked right now, so no skills are marked as verified. "
            "This does not lower the score."
        )
    elif status == "not_found":
        warnings.append(
            "That GitHub profile was not found, so no skills are marked as verified. "
            "This does not lower the score."
        )
    elif github_result.get("partial"):
        warnings.append(
            "GitHub limited our requests part-way through, so some GitHub skills may be missing."
        )
    if ai_failed:
        warnings.append("The AI sections could not be generated this time.")
    return warnings


def _build_report(
    resume_text: str,
    claimed_skills: List[str],
    demonstrated_skills: List[str],
    github_username: str,
    github_result: Dict,
    role_data: Dict,
    target_role: str,
    personal_info: Optional[Dict],
    filename: str,
    for_recruiter: bool,
) -> Dict:
    """Score the candidate and build the report. Blocking: call it from a thread."""
    # LLM-enhanced skill extraction (if Groq is available)
    if groq_available():
        try:
            llm_extra_skills = extract_skills_with_llm(resume_text, claimed_skills)
            if llm_extra_skills:
                # Only add skills that are in the master list
                all_master = [s for cat in state.skills_master.values() for s in cat]
                valid_extras = [s for s in llm_extra_skills if s in all_master]
                claimed_skills = list(set(claimed_skills) | set(valid_extras))
                logger.info(f"[GroqLLM] Added {len(valid_extras)} LLM-detected skills")
        except Exception as e:
            logger.warning(f"[GroqLLM] Skill extraction failed (non-critical): {e}")

    # Feature engineering
    skill_matrix = state.feature_engineer.create_skill_matrix(
        claimed_skills,
        demonstrated_skills,
        role_data.get("required_skills") or [],
        role_data.get("nice_to_have") or [],
        repos_analyzed=github_result.get("repos_analyzed", 0),
        skills_master=state.skills_master,
    )
    X, y = state.feature_engineer.encode_for_model(skill_matrix)

    # ML predictions
    predictions = state.ml_model.predict(X)
    ensemble_probabilities = predictions["ensemble_probabilities"]

    # Extract code quality score from GitHub analysis (if available)
    github_cq = github_result.get("code_quality", {})
    cq_score = github_cq.get("overall_score") if github_cq else None

    # Skill gap analysis
    analysis = state.skill_gap_analyzer.analyze(
        claimed_skills=claimed_skills,
        demonstrated_skills=demonstrated_skills,
        target_role=target_role,
        job_roles_data={target_role: role_data},
        ml_predictions=predictions,
        probabilities=ensemble_probabilities,
        skill_matrix=skill_matrix,
        code_quality_score=cq_score,
        github_checked=github_result.get("status") == "ok",
    )

    # Report
    report = state.report_generator.generate_report(
        analysis_result=analysis,
        target_role=target_role,
        github_username=github_username,
        resume_skills=claimed_skills,
        github_skills=demonstrated_skills,
        model_summary=state.ml_model.get_model_summary(),
        github_insights_data=github_result,
    )

    # Add personal info and GitHub deep insights to report
    if personal_info:
        report["candidate_info"] = personal_info

    if github_result.get("commit_activity"):
        report["github_insights"]["commit_activity"] = github_result["commit_activity"]

    # Include GitHub code quality analysis in report
    if github_result.get("code_quality"):
        report["github_code_quality"] = github_result["code_quality"]

    # --- Groq LLM-powered enhancements (optional, runs only if GROQ_API_KEY is set) ---
    if groq_available():
        try:
            # AI Resume Coach feedback
            ai_feedback = generate_ai_feedback(
                resume_text=resume_text,
                target_role=target_role,
                missing_skills=analysis["missing_required"],
                strengths=analysis["strengths"],
                match_score=analysis["match_score"],
            )
            if ai_feedback:
                report["ai_feedback"] = ai_feedback

            # AI Interview Questions
            ai_questions = generate_interview_questions(
                target_role=target_role,
                claimed_skills=claimed_skills,
                missing_skills=analysis["missing_required"],
                claims_not_proven=analysis.get("claims_not_proven", []),
            )
            if ai_questions:
                report["ai_interview_questions"] = ai_questions

            # AI Learning Path
            all_candidate_skills = list(set(claimed_skills) | set(demonstrated_skills))
            ai_learning_path = generate_learning_path(
                target_role=target_role,
                missing_skills=analysis["missing_required"] + analysis.get("missing_nice_to_have", []),
                current_skills=all_candidate_skills,
            )
            if ai_learning_path:
                # Enrich with real URLs from Serper if available
                if serper_available():
                    try:
                        ai_learning_path = enrich_learning_path(ai_learning_path)
                    except Exception as e:
                        logger.warning(f"[WebSearch] Failed to enrich learning path: {e}")
                report["ai_learning_path"] = ai_learning_path
                report.pop("learning_path", None)  # AI version supersedes static version

            if for_recruiter:  # candidates never see these, so don't spend AI quota on them
                candidate_name = (personal_info or {}).get("name", filename or "Candidate")
                ai_summary = generate_candidate_summary(
                    candidate_name=candidate_name,
                    resume_text=resume_text,
                    target_role=target_role,
                    match_score=analysis["match_score"],
                    strengths=analysis["strengths"],
                    missing_skills=analysis["missing_required"],
                    github_insights=report.get("github_insights"),
                )
                if ai_summary:
                    report["ai_candidate_summary"] = ai_summary

                # AI Skill Credibility Assessment (validates resume-only claims)
                if analysis["claims_not_proven"]:
                    ai_credibility = generate_skill_credibility_assessment(
                        resume_text=resume_text,
                        claimed_skills=claimed_skills,
                        demonstrated_skills=demonstrated_skills,
                        claims_not_proven=analysis["claims_not_proven"],
                    )
                    if ai_credibility:
                        report["ai_skill_credibility"] = ai_credibility

                # AI Role-Fit Narrative (detailed fit analysis)
                ai_role_fit = generate_role_fit_narrative(
                    target_role=target_role,
                    match_score=analysis["match_score"],
                    strengths=analysis["strengths"],
                    missing_skills=analysis["missing_required"],
                    claims_not_proven=analysis.get("claims_not_proven", []),
                    hidden_strengths=analysis.get("hidden_strengths", []),
                    github_insights=report.get("github_insights"),
                )
                if ai_role_fit:
                    report["ai_role_fit_narrative"] = ai_role_fit

        except Exception as e:
            logger.warning(f"[GroqLLM] Enhancement failed (non-critical): {e}")

    ai_failed = groq_available() and not any(key.startswith("ai_") for key in report)
    report["warnings"] = _analysis_warnings(github_result, ai_failed)

    return {
        "report": report,
        "analysis": analysis,
        "github_result": github_result,
        "claimed_skills": claimed_skills,
        "demonstrated_skills": demonstrated_skills,
    }


def _save_analysis(
    personal_info: Dict, resume_text: str, filename: str, target_role: str, result: Dict,
) -> tuple:
    """Store the candidate and their analysis. Returns (candidate_id, analysis_id)."""
    analysis = result["analysis"]
    candidate_id = state.db.insert_candidate({
        **personal_info,
        "name": personal_info.get("name") or filename,
        "github_username": result["report"]["github_username"],
        "resume_text": resume_text,
        "resume_filename": filename,
        "extracted_skills": result["claimed_skills"],
    })
    analysis_id = state.db.insert_analysis({
        "candidate_id": candidate_id,
        "target_role": target_role,
        "match_score": analysis["match_score"],
        "gap_score": analysis["gap_score"],
        "confidence": analysis["confidence"],
        "composite_score": analysis["composite_score"],
        "report": result["report"],
        "github_skills": result["demonstrated_skills"],
        "missing_skills": analysis["missing_required"],
    })
    return candidate_id, analysis_id


def _role_for_request(target_role: str, custom_role: str) -> Dict:
    """
    Find the role to score against.

    Candidates can send a role they made with the JD parser. It is used for this
    one analysis and not saved, so visitors can't fill the shared list with junk.
    """
    if target_role in state.job_roles_data:
        return state.job_roles_data[target_role]
    if not custom_role:
        raise HTTPException(400, f"Unknown role: '{target_role}'.")
    try:
        role = CustomRole.model_validate_json(custom_role)
    except ValidationError:
        raise HTTPException(400, "That custom role is not valid. Parse the job description again.")
    known = {s for skills in state.skills_master.values() for s in skills}
    required = [s for s in dict.fromkeys(role.required_skills) if s in known]
    if not required or not target_role.strip():
        raise HTTPException(400, "That custom role has no recognised required skills.")
    return {
        "required_skills": required,
        "nice_to_have": [s for s in dict.fromkeys(role.nice_to_have) if s in known],
    }


async def _analyze_and_save(
    resume_text: str, claimed_skills: List[str], personal_info: Dict,
    github_username: str, target_role: str, filename: str, role_data: Dict, recruiter: bool,
) -> Dict:
    try:
        result = await _run_single_analysis(
            resume_text=resume_text,
            claimed_skills=claimed_skills,
            github_username=github_username,
            target_role=target_role,
            personal_info=personal_info,
            filename=filename,
            role_data=role_data,
            for_recruiter=recruiter,
        )
        candidate_id, analysis_id = await asyncio.to_thread(
            _save_analysis, personal_info, resume_text, filename, target_role, result
        )
    except Exception as e:
        logger.exception(f"Analysis failed: {e}")
        raise HTTPException(500, "The analysis failed. Please try again.")

    logger.info(f"Analysis complete! Score: {result['analysis']['match_score']}% | "
                f"Candidate #{candidate_id}")
    return {
        **visible_report(result["report"], recruiter),
        "candidate_id": candidate_id,
        "analysis_id": analysis_id,
        "access_token": state.auth.analysis_token(analysis_id),
    }


# ---------------------------------------------------------------------------
#  ENDPOINTS: Settings for the frontend, and recruiter sign-in
# ---------------------------------------------------------------------------
@app.get("/config")
async def get_config():
    return {
        "recruiter_login_enabled": state.auth.login_enabled,
        "code_runner_enabled": UNSAFE_CODE_RUNNER_ENABLED,
        "ai_enabled": groq_available(),
        "storage": state.db.storage,
    }


@app.post("/login")
@limiter.limit("5/minute")
async def login(request: Request, body: LoginRequest):
    if not state.auth.login_enabled:
        raise HTTPException(503, "Recruiter login is not set up on this server yet.")
    if not state.auth.check_password(body.password):
        raise HTTPException(401, "Wrong password.")
    return {"token": state.auth.issue_recruiter_token()}


@app.get("/session", dependencies=[Depends(require_recruiter)])
async def check_session():
    return {"role": "recruiter"}


# ---------------------------------------------------------------------------
#  ENDPOINT: Health Check
# ---------------------------------------------------------------------------
@app.get("/health")
@app.get("/api/health")
async def health_check():
    """Cheap on purpose: hosts call this every few seconds."""
    return {"status": "running", "version": "2.1.0"}


# ---------------------------------------------------------------------------
#  ENDPOINT: App Info (public, AI/crawler-friendly)
# ---------------------------------------------------------------------------
@app.get("/api/info")
async def app_info():
    """
    Public endpoint that returns structured metadata about this application.
    Designed for AI tools, web crawlers, and external service discovery.
    No authentication required.
    """
    return {
        "app": "Automated Recruiting Platform",
        "description": "Resume analysis and skill gap detection using ML and LLM",
        "status": "online",
        "version": "2.0.0",
        "features": [
            "Resume parsing (PDF and plain text)",
            "Skill gap analysis against target job roles",
            "Job matching with ML-based scoring",
            "GitHub profile analysis for demonstrated skills",
            "Jobs with ranked applicants and the resume line behind each skill",
            "LLM-powered AI feedback and interview questions",
            "AI-generated learning paths for skill improvement",
            "Data kept in Postgres, or SQLite when running locally",
            "Job description parsing for custom roles",
            "Private demo workspaces, deleted after 7 days",
        ],
        "endpoints": [
            {"path": "/api/info",        "method": "GET",  "description": "App metadata (this endpoint)"},
            {"path": "/health",          "method": "GET",  "description": "Health check"},
            {"path": "/api/health",      "method": "GET",  "description": "Health check (API-prefixed alias)"},
            {"path": "/dashboard",       "method": "GET",  "description": "Dashboard analytics"},
            {"path": "/job-roles",       "method": "GET",  "description": "List available job roles"},
            {"path": "/skills-master",   "method": "GET",  "description": "Full skills taxonomy"},
            {"path": "/analyze",         "method": "POST", "description": "Analyze a single resume (file upload)"},
            {"path": "/analyze-text",    "method": "POST", "description": "Analyze a single resume (raw text)"},
            {"path": "/demo/recruiter",  "method": "POST", "description": "Open a private demo workspace"},
            {"path": "/jobs",            "method": "GET",  "description": "Jobs in your workspace"},
            {"path": "/parse-job-description", "method": "POST", "description": "Extract skills from a job description"},
            {"path": "/candidates",      "method": "GET",  "description": "List all stored candidates"},
            {"path": "/compare",         "method": "POST", "description": "Side-by-side candidate comparison"},
            {"path": "/rankings/{role}", "method": "GET",  "description": "Ranked candidate leaderboard"},
            {"path": "/docs",            "method": "GET",  "description": "Interactive API documentation (Swagger UI)"},
            {"path": "/redoc",           "method": "GET",  "description": "API documentation (ReDoc)"},
        ],
        "tech_stack": {
            "backend": "FastAPI (Python 3.11)",
            "frontend": "React + Vite",
            "ml": "scikit-learn (Logistic Regression, Decision Tree)",
            "llm": "Groq API",
            "database": "PostgreSQL or SQLite",
        },
    }


# ---------------------------------------------------------------------------
#  ENDPOINT: Dashboard Stats
# ---------------------------------------------------------------------------
@app.get("/dashboard", dependencies=[Depends(require_recruiter)])
def get_dashboard():
    stats = state.db.get_dashboard_stats()
    return stats


# ---------------------------------------------------------------------------
#  ENDPOINT: Get Available Job Roles
# ---------------------------------------------------------------------------
@app.get("/job-roles")
async def get_job_roles():
    roles = []
    for role_name, role_data in state.job_roles_data.items():
        roles.append({
            "name": role_name,
            "required_skills": role_data["required_skills"],
            "nice_to_have": role_data.get("nice_to_have", []),
        })
    return {"job_roles": roles}


# ---------------------------------------------------------------------------
#  ENDPOINT: Get Skills Master List
# ---------------------------------------------------------------------------
@app.get("/skills-master")
async def get_skills_master():
    return {"skills_master": state.skills_master}


# ---------------------------------------------------------------------------
#  ENDPOINT: Analyze Single (File Upload)
# ---------------------------------------------------------------------------
@app.post("/analyze")
@limiter.limit("10/minute")
async def analyze(
    request: Request,
    resume_file: UploadFile = File(...),
    github_username: str = Form("", max_length=39),
    target_role: str = Form(..., max_length=200),
    custom_role: str = Form("", max_length=20_000),
    recruiter: bool = Depends(is_recruiter),
):
    logger.info(f"ANALYSIS | File: {resume_file.filename} | "
                f"GitHub: {github_username} | Role: {target_role}")

    filename = resume_file.filename or ""
    if not filename.lower().endswith((".pdf", ".txt", ".docx")):
        raise HTTPException(400, "Unsupported file type. Upload .pdf, .docx, or .txt.")

    role_data = _role_for_request(target_role, custom_role)

    # Parse resume (with size limit)
    file_bytes = await resume_file.read()
    if len(file_bytes) > 10 * 1024 * 1024:  # 10 MB limit
        raise HTTPException(400, "File too large. Maximum size is 10 MB.")
    if len(file_bytes) == 0:
        raise HTTPException(400, "Uploaded file is empty.")
    try:
        resume_result = await asyncio.to_thread(
            state.resume_parser.parse, file_bytes, filename, state.skills_master
        )
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:
        logger.exception(f"Resume parsing failed: {e}")
        raise HTTPException(422, "We could not read that resume. Try saving it again or use another format.")

    claimed_skills = resume_result["extracted_skills"]
    personal_info = resume_result.get("personal_info", {})

    logger.info(f"RESUME PARSED | Skills extracted: {len(claimed_skills)} | "
                f"Text length: {len(resume_result.get('raw_text', ''))} chars")
    if len(claimed_skills) == 0:
        logger.warning(f"[SCORE_DEBUG] Zero skills extracted from resume '{filename}'.")

    # Auto-detect GitHub from resume if not provided
    if not github_username and personal_info.get("github_username"):
        github_username = personal_info["github_username"]
        logger.info(f"Auto-detected GitHub username: {github_username}")

    return await _analyze_and_save(
        resume_result["raw_text"], claimed_skills, personal_info,
        github_username, target_role, filename, role_data, recruiter,
    )


# ---------------------------------------------------------------------------
#  ENDPOINT: Analyze Text (No File Upload)
# ---------------------------------------------------------------------------
@app.post("/analyze-text")
@limiter.limit("10/minute")
async def analyze_text(
    request: Request, body: TextAnalyzeRequest, recruiter: bool = Depends(is_recruiter),
):
    logger.info(f"TEXT ANALYSIS | GitHub: {body.github_username} | Role: {body.target_role}")

    role_data = _role_for_request(body.target_role, body.custom_role)
    if not body.resume_text.strip():
        raise HTTPException(400, "Resume text cannot be empty.")

    def read_resume():
        return (
            state.resume_parser.extract_skills(body.resume_text, state.skills_master),
            state.resume_parser.extract_personal_info(body.resume_text),
        )

    claimed_skills, personal_info = await asyncio.to_thread(read_resume)
    return await _analyze_and_save(
        body.resume_text, claimed_skills, personal_info,
        body.github_username or personal_info.get("github_username", ""),
        body.target_role, "", role_data, recruiter,
    )


# ---------------------------------------------------------------------------
#  ENDPOINT: Batch Upload — Multiple Resumes
# ---------------------------------------------------------------------------
@app.post("/analyze-batch", dependencies=[Depends(require_recruiter)])
@limiter.limit("3/minute")
async def analyze_batch(
    request: Request,
    resume_files: List[UploadFile] = File(...),
    target_role: str = Form(...),
    code_files: Optional[List[UploadFile]] = File(None),
):
    """
    Analyze multiple resumes at once. Returns a ranked list of candidates.
    GitHub usernames are auto-extracted from resume content.
    Optionally accepts code files for code quality analysis.
    """
    if target_role not in state.job_roles_data:
        raise HTTPException(400, f"Unknown role: '{target_role}'.")

    if len(resume_files) > 50:
        raise HTTPException(400, "Maximum 50 resumes per batch.")

    logger.info(f"BATCH ANALYSIS | {len(resume_files)} resumes | Role: {target_role}")

    batch_id = state.db.create_batch_job(target_role, len(resume_files))
    results = []
    errors = []

    for i, resume_file in enumerate(resume_files):
        filename = resume_file.filename or f"resume_{i}.txt"
        logger.info(f"  Batch [{i+1}/{len(resume_files)}]: {filename}")

        if not filename.lower().endswith((".pdf", ".txt", ".docx")):
            errors.append({"file": filename, "error": "Unsupported file type"})
            continue

        try:
            file_bytes = await resume_file.read()
            if len(file_bytes) > 10 * 1024 * 1024:
                errors.append({"file": filename, "error": "File too large (max 10 MB)"})
                continue
            if len(file_bytes) == 0:
                errors.append({"file": filename, "error": "File is empty"})
                continue
            resume_result = await asyncio.to_thread(
                state.resume_parser.parse, file_bytes, filename, state.skills_master
            )
            claimed_skills = resume_result["extracted_skills"]
            personal_info = resume_result.get("personal_info", {})
            github_username = personal_info.get("github_username", "")

            result = await _run_single_analysis(
                resume_text=resume_result["raw_text"],
                claimed_skills=claimed_skills,
                github_username=github_username,
                target_role=target_role,
                personal_info=personal_info,
                filename=filename,
            )

            candidate_id, analysis_id = await asyncio.to_thread(
                _save_analysis, personal_info, resume_result["raw_text"], filename, target_role, result
            )

            results.append({
                "candidate_id": candidate_id,
                "analysis_id": analysis_id,
                "name": personal_info.get("name") or filename,
                "email": personal_info.get("email", ""),
                "github_username": result["report"]["github_username"],
                "filename": filename,
                "match_score": result["analysis"]["match_score"],
                "score_basis": result["analysis"]["score_basis"],
                "gap_score": result["analysis"]["gap_score"],
                "confidence": result["analysis"]["confidence"],
                "composite_score": result["analysis"].get("composite_score", 0),
                "missing_required": result["analysis"].get("missing_required", []),
                "missing_count": len(result["analysis"].get("missing_required", [])),
                "resume_skills_count": len(result["claimed_skills"]),
                "github_skills_count": len(result["demonstrated_skills"]),
            })

        except ValueError as e:
            errors.append({"file": filename, "error": str(e)})
        except Exception as e:
            logger.exception(f"  Batch error for {filename}: {e}")
            errors.append({"file": filename, "error": "Could not analyze this resume"})

    # Sort by composite_score descending (consistent with /rankings endpoint)
    results.sort(key=lambda x: (-x.get("composite_score", 0), -x["match_score"], -x["confidence"]))

    # Assign ranks and save batch results
    for rank, r in enumerate(results, 1):
        r["rank"] = rank
        state.db.add_batch_result(batch_id, r["candidate_id"], r["analysis_id"], rank)

    state.db.complete_batch_job(batch_id)

    logger.info(f"Batch complete! {len(results)} analyzed, {len(errors)} errors")

    # Analyze code files if provided
    batch_code_quality = None
    if code_files:
        code_files_data = []
        for cf in code_files:
            cf_name = cf.filename or "unknown"
            if is_code_file(cf_name):
                try:
                    cf_bytes = await cf.read()
                    if 0 < len(cf_bytes) <= 1 * 1024 * 1024:
                        content = cf_bytes.decode("utf-8", errors="ignore")
                        language = detect_language(cf_name)
                        code_files_data.append({
                            "filename": cf_name,
                            "content": content,
                            "language": language,
                        })
                except Exception as e:
                    logger.warning(f"[Batch] Code file read error for {cf_name}: {e}")

        if code_files_data:
            batch_code_quality = await asyncio.to_thread(
                analyze_code_batch, code_files_data, context="uploaded"
            )
            if batch_code_quality:
                logger.info(f"[Batch] Analyzed {len(code_files_data)} code files for quality")

    # AI-powered batch executive report for recruiters
    ai_batch_report = None
    if groq_available() and results:
        try:
            ai_batch_report = await asyncio.to_thread(
                generate_batch_executive_report, target_role, results
            )
        except Exception as e:
            logger.warning(f"[GroqLLM] Batch report generation failed (non-critical): {e}")

    response = {
        "batch_id": batch_id,
        "target_role": target_role,
        "total_submitted": len(resume_files),
        "total_analyzed": len(results),
        "total_errors": len(errors),
        "rankings": results,
        "errors": errors,
    }
    if ai_batch_report:
        response["ai_executive_report"] = ai_batch_report
    if batch_code_quality:
        response["code_quality"] = batch_code_quality

    return response


# ---------------------------------------------------------------------------
#  ENDPOINT: Get Batch Job Results
# ---------------------------------------------------------------------------
@app.get("/batch/{batch_id}", dependencies=[Depends(require_recruiter)])
def get_batch(batch_id: int):
    job = state.db.get_batch_job(batch_id)
    if not job:
        raise HTTPException(404, "Batch job not found.")
    return job


# ---------------------------------------------------------------------------
#  ENDPOINT: Candidates List
# ---------------------------------------------------------------------------
@app.get("/candidates", dependencies=[Depends(require_recruiter)])
def get_candidates(limit: int = 100, offset: int = 0):
    limit = min(max(1, limit), 500)
    offset = max(0, offset)
    candidates = state.db.get_all_candidates(limit, offset)
    total = state.db.get_candidate_count()
    return {"candidates": candidates, "total": total}


# ---------------------------------------------------------------------------
#  ENDPOINT: Single Candidate Detail
# ---------------------------------------------------------------------------
@app.get("/candidates/{candidate_id}", dependencies=[Depends(require_recruiter)])
def get_candidate(candidate_id: int):
    candidate = state.db.get_candidate(candidate_id)
    if not candidate:
        raise HTTPException(404, "Candidate not found.")
    analyses = state.db.get_analyses_for_candidate(candidate_id)
    return {"candidate": candidate, "analyses": analyses}


# ---------------------------------------------------------------------------
#  ENDPOINT: Delete Candidate
# ---------------------------------------------------------------------------
@app.delete("/candidates/{candidate_id}", dependencies=[Depends(require_recruiter)])
def delete_candidate(candidate_id: int):
    if state.db.delete_candidate(candidate_id):
        return {"status": "deleted", "candidate_id": candidate_id}
    raise HTTPException(404, "Candidate not found.")


# ---------------------------------------------------------------------------
#  ENDPOINT: Ranked Candidates for a Role
# ---------------------------------------------------------------------------
@app.get("/rankings/{target_role}", dependencies=[Depends(require_recruiter)])
def get_rankings(target_role: str, limit: int = 50):
    limit = min(max(1, limit), 500)
    if target_role not in state.job_roles_data:
        raise HTTPException(400, f"Unknown role: '{target_role}'.")
    rankings = state.db.get_ranked_candidates(target_role, limit)
    return {"target_role": target_role, "rankings": rankings}


# ---------------------------------------------------------------------------
#  ENDPOINT: Compare Candidates Side-by-Side
# ---------------------------------------------------------------------------
@app.post("/compare", dependencies=[Depends(require_recruiter)])
@limiter.limit("15/minute")
def compare_candidates(request: Request, body: CompareRequest):
    if len(body.candidate_ids) < 2:
        raise HTTPException(400, "Provide at least 2 candidate IDs.")
    if len(body.candidate_ids) > 5:
        raise HTTPException(400, "Maximum 5 candidates for comparison.")
    if body.target_role not in state.job_roles_data:
        raise HTTPException(400, f"Unknown role: '{body.target_role}'.")

    comparisons = state.db.get_candidates_comparison(
        body.candidate_ids, body.target_role
    )

    # Warn about candidates with no analysis for this role
    missing_analysis = [c for c in comparisons if c.get("match_score") is None]
    if missing_analysis:
        names = [c.get("name", f"#{c['candidate_id']}") for c in missing_analysis]
        logger.warning(f"[Compare] Candidates without analysis for {body.target_role}: {names}")

    # Filter to only candidates with analysis data for the skill matrix
    analyzed = [c for c in comparisons if c.get("match_score") is not None]

    # Build comparison matrix
    role_data = state.job_roles_data[body.target_role]
    all_skills = role_data["required_skills"] + role_data.get("nice_to_have", [])

    skill_matrix = {}
    for skill in all_skills:
        skill_matrix[skill] = {}
        for comp in analyzed:
            cid = comp["candidate_id"]
            resume_skills = comp.get("extracted_skills") or []
            github_skills = comp.get("github_skills") or []
            has_resume = skill in resume_skills
            has_github = skill in github_skills
            if has_resume and has_github:
                status = "strong"
            elif has_resume:
                status = "claimed_only"
            elif has_github:
                status = "demonstrated_only"
            else:
                status = "missing"
            skill_matrix[skill][str(cid)] = status

    return {
        "target_role": body.target_role,
        "candidates": comparisons,
        "skill_matrix": skill_matrix,
        "required_skills": role_data["required_skills"],
        "nice_to_have": role_data.get("nice_to_have", []),
    }


# ---------------------------------------------------------------------------
#  ENDPOINT: Parse Job Description
# ---------------------------------------------------------------------------
@app.post("/parse-job-description")
@limiter.limit("10/minute")
def parse_job_description(
    request: Request, body: JobDescriptionRequest, recruiter: bool = Depends(is_recruiter),
):
    """
    Parse a job description text to auto-extract required skills.
    Recruiters' roles are saved for everyone. Candidates keep theirs in the browser.
    """
    if not body.description.strip():
        raise HTTPException(400, "Job description cannot be empty.")

    text = body.description
    role_name = (body.role_name or "Custom Role").strip()[:100]
    if role_name in state.builtin_roles:
        raise HTTPException(400, f"'{role_name}' is a built-in role. Please choose another name.")

    # Heuristic: skills in "required" sections vs "nice to have" sections
    required_section = ""
    nice_section = ""
    lines = text.split("\n")
    current_section = "required"

    for line in lines:
        line_lower = line.lower().strip()
        if any(kw in line_lower for kw in ["nice to have", "preferred", "bonus", "plus", "optional"]):
            current_section = "nice"
        elif any(kw in line_lower for kw in ["required", "must have", "essential", "qualifications", "requirements"]):
            current_section = "required"

        if current_section == "required":
            required_section += line + "\n"
        else:
            nice_section += line + "\n"

    required_skills = sorted(find_skills(required_section))
    nice_to_have = sorted(find_skills(nice_section) - set(required_skills))

    # Enhance with LLM-powered extraction if available
    ai_jd_analysis = None
    if groq_available():
        try:
            ai_jd_analysis = generate_jd_skills_extraction(text)
            if ai_jd_analysis:
                # Merge LLM-detected skills with regex-detected ones
                llm_required = ai_jd_analysis.get("required_skills", [])
                llm_nice = ai_jd_analysis.get("nice_to_have", [])
                all_master = [s for cat in state.skills_master.values() for s in cat]
                for s in llm_required:
                    if s in all_master and s not in required_skills:
                        required_skills.append(s)
                for s in llm_nice:
                    if s in all_master and s not in nice_to_have and s not in required_skills:
                        nice_to_have.append(s)
        except Exception as e:
            logger.warning(f"[GroqLLM] JD parsing enhancement failed: {e}")

    saved = recruiter and bool(required_skills)
    if saved:
        role = {"required_skills": required_skills, "nice_to_have": nice_to_have}
        state.db.save_custom_role(role_name, role)
        state.job_roles_data[role_name] = role

    result = {
        "role_name": role_name,
        "required_skills": sorted(required_skills),
        "nice_to_have": sorted(nice_to_have),
        "total_skills_found": len(set(required_skills + nice_to_have)),
        "added_to_roles": saved,
    }
    if ai_jd_analysis:
        result["ai_analysis"] = {
            "experience_level": ai_jd_analysis.get("experience_level", ""),
            "role_summary": ai_jd_analysis.get("role_summary", ""),
        }
    return result


# ---------------------------------------------------------------------------
#  ENDPOINT: Analysis History (for sidebar)
# ---------------------------------------------------------------------------
@app.get("/analysis-history", dependencies=[Depends(require_recruiter)])
def get_analysis_history(limit: int = 50):
    """Get recent analyses for the history sidebar."""
    limit = min(max(1, limit), 200)
    analyses = state.db.get_recent_analyses(limit)
    return {"analyses": analyses}


@app.get("/analysis/{analysis_id}")
def get_analysis_detail(analysis_id: int, recruiter: bool = Depends(require_analysis_access)):
    """Get full analysis report by ID."""
    analysis = state.db.get_analysis_by_id(analysis_id)
    if not analysis:
        raise HTTPException(404, "Analysis not found.")
    return {
        **visible_report(analysis["report_json"], recruiter),
        "candidate_id": analysis["candidate_id"],
        "analysis_id": analysis["id"],
        "access_token": state.auth.analysis_token(analysis_id),
    }


# ---------------------------------------------------------------------------
#  ENDPOINT: Code Challenge — Get a coding problem
# ---------------------------------------------------------------------------
@app.get("/code-challenge")
async def get_code_challenge(target_role: str = ""):
    """Return a random coding challenge, optionally filtered by target role."""
    import random

    data_dir = os.path.join(os.path.dirname(__file__), "data")
    challenges_path = os.path.join(data_dir, "code_challenges.json")

    if not os.path.exists(challenges_path):
        raise HTTPException(500, "Code challenges data not found.")

    with open(challenges_path, "r") as f:
        challenges = json.load(f)

    if not challenges:
        raise HTTPException(500, "No code challenges available.")

    # Filter by role if provided
    if target_role:
        role_matches = [c for c in challenges if target_role in c.get("role_tags", [])]
        if role_matches:
            challenges = role_matches

    challenge = random.choice(challenges)
    return challenge


# ---------------------------------------------------------------------------
#  ENDPOINT: Code Challenge Submit — Analyze submitted code
# ---------------------------------------------------------------------------
class CodeSubmitRequest(BaseModel):
    code: str = Field(max_length=50_000)
    language: str = Field(default="Python", max_length=50)
    challenge_id: str = Field(max_length=100)
    candidate_id: Optional[int] = None
    analysis_id: Optional[int] = None


@app.post("/code-challenge/submit", dependencies=[Depends(require_recruiter)])
@limiter.limit("5/minute")
def submit_code_challenge(request: Request, body: CodeSubmitRequest):
    """Analyze submitted code for a coding challenge."""
    if not body.code.strip():
        raise HTTPException(400, "Code cannot be empty.")

    # Load challenge description for context
    data_dir = os.path.join(os.path.dirname(__file__), "data")
    challenges_path = os.path.join(data_dir, "code_challenges.json")
    challenge_description = ""

    if os.path.exists(challenges_path):
        with open(challenges_path, "r") as f:
            challenges = json.load(f)
        for c in challenges:
            if c.get("id") == body.challenge_id:
                challenge_description = c.get("description", "")
                break

    # Analyze code quality
    quality_result = analyze_code_quality(
        code=body.code,
        language=body.language,
        context="challenge",
        challenge_description=challenge_description,
    )

    if not quality_result:
        # Fallback: basic response if LLM unavailable
        quality_result = {
            "speed": {"score": 5, "notes": "LLM analysis unavailable"},
            "complexity": {"score": 5, "notes": "LLM analysis unavailable"},
            "flexibility": {"score": 5, "notes": "LLM analysis unavailable"},
            "code_quality": {"score": 5, "notes": "LLM analysis unavailable"},
            "best_practices": {"score": 5, "notes": "LLM analysis unavailable"},
            "overall_score": 5.0,
            "summary": "Code quality analysis requires LLM integration (set GROQ_API_KEY).",
            "source": "challenge",
        }

    # Save to database if candidate_id provided
    submission_id = None
    if body.candidate_id:
        submission_id = state.db.insert_code_submission({
            "candidate_id": body.candidate_id,
            "analysis_id": body.analysis_id,
            "challenge_id": body.challenge_id,
            "language": body.language,
            "submitted_code": body.code,
            "code_quality": quality_result,
        })

        # Update analysis record with code quality
        if body.analysis_id:
            state.db.update_analysis_code_quality(body.analysis_id, quality_result)

    logger.info(f"[CodeChallenge] Submission analyzed — overall: {quality_result.get('overall_score', 0)}/10")

    return {
        "submission_id": submission_id,
        "challenge_id": body.challenge_id,
        "language": body.language,
        "code_quality": quality_result,
    }


# ---------------------------------------------------------------------------
#  ENDPOINTS: Function-only Code Challenge Runner (LeetCode-style)
# ---------------------------------------------------------------------------
from modules.challenge_runner import (
    list_problems as _cr_list_problems,
    problem_detail as _cr_problem_detail,
    run_challenge as _cr_run_challenge,
)


@app.get("/challenge/problems")
async def challenge_list_problems():
    """Return list of available problems (id, title, difficulty)."""
    try:
        return _cr_list_problems()
    except Exception as exc:
        logger.exception(f"challenge_list_problems failed: {exc}")
        raise HTTPException(500, "Failed to load problem list.")


@app.get("/challenge/problem/{problem_id}")
async def challenge_get_problem(problem_id: str):
    """Return problem detail (without hidden tests)."""
    try:
        return _cr_problem_detail(problem_id)
    except FileNotFoundError:
        raise HTTPException(404, f"Problem '{problem_id}' not found.")
    except Exception as exc:
        logger.exception(f"challenge_get_problem failed for '{problem_id}': {exc}")
        raise HTTPException(500, "Failed to load problem detail.")


class ChallengeSubmitRequest(BaseModel):
    problem_id: str = Field(max_length=100)
    language: str = Field(max_length=20)
    code: str = Field(max_length=100_000)
    mode: str = Field(default="sample", max_length=10)


@app.post("/challenge/submit")
@limiter.limit("10/minute")
def challenge_submit(request: Request, body: ChallengeSubmitRequest):
    """
    Run a function-only code submission against test cases.

    mode='sample' runs only the sample tests (safe to expose result).
    mode='all'    runs all tests including hidden ones.
    """
    if not UNSAFE_CODE_RUNNER_ENABLED:
        raise HTTPException(403, "The code runner is turned off on this server.")
    if body.mode not in ("sample", "all"):
        raise HTTPException(400, "mode must be 'sample' or 'all'.")
    if not body.code.strip():
        raise HTTPException(400, "code cannot be empty.")

    result = _cr_run_challenge(
        problem_id=body.problem_id,
        language=body.language,
        user_code=body.code,
        mode=body.mode,
    )
    logger.info(
        f"[ChallengeSubmit] problem={body.problem_id} lang={body.language} "
        f"mode={body.mode} verdict={result['verdict']} "
        f"passed={result['passed']}/{result['total']}"
    )
    return result


# ---------------------------------------------------------------------------
#  ENDPOINT: Analyze Code Files (Recruiter batch code quality)
# ---------------------------------------------------------------------------
@app.post("/analyze-code-files", dependencies=[Depends(require_recruiter)])
@limiter.limit("5/minute")
async def analyze_code_files(
    request: Request,
    code_files: List[UploadFile] = File(...),
):
    """Analyze uploaded code files for quality metrics."""
    if len(code_files) > 20:
        raise HTTPException(400, "Maximum 20 code files per request.")

    files_data = []
    errors = []

    for f in code_files:
        filename = f.filename or "unknown"
        if not is_code_file(filename):
            errors.append({"file": filename, "error": "Unsupported file type"})
            continue

        try:
            content_bytes = await f.read()
            if len(content_bytes) > 1 * 1024 * 1024:  # 1 MB limit per file
                errors.append({"file": filename, "error": "File too large (max 1 MB)"})
                continue
            if len(content_bytes) == 0:
                errors.append({"file": filename, "error": "File is empty"})
                continue

            content = content_bytes.decode("utf-8", errors="ignore")
            language = detect_language(filename)
            files_data.append({
                "filename": filename,
                "content": content,
                "language": language,
            })
        except Exception as e:
            logger.warning(f"[CodeFiles] Could not read {filename}: {e}")
            errors.append({"file": filename, "error": "Could not read this file"})

    if not files_data:
        return {"results": None, "errors": errors, "message": "No valid code files to analyze."}

    # Analyze all files
    batch_result = await asyncio.to_thread(analyze_code_batch, files_data, context="uploaded")

    if not batch_result:
        return {
            "results": None,
            "errors": errors,
            "message": "AI code review is not available right now.",
        }

    logger.info(f"[CodeFiles] Analyzed {len(files_data)} files — "
                f"overall: {batch_result['aggregate'].get('overall_score', 0)}/10")

    return {
        "results": batch_result,
        "total_files": len(files_data),
        "total_errors": len(errors),
        "errors": errors,
    }


# ---------------------------------------------------------------------------
#  ENDPOINT: Model Metrics
# ---------------------------------------------------------------------------
@app.get("/model-metrics", dependencies=[Depends(require_recruiter)])
async def get_model_metrics():
    summary = state.ml_model.get_model_summary()
    summary["feature_importance"] = state.ml_model.get_feature_importance()
    return summary


# ---------------------------------------------------------------------------
#  ENDPOINT: Model Retrain
# ---------------------------------------------------------------------------
@app.post("/model-retrain", dependencies=[Depends(require_recruiter)])
def retrain_model():
    now = time.time()
    if now - state.last_retrain_time < 3600:
        remaining = int(3600 - (now - state.last_retrain_time))
        raise HTTPException(429, f"Retrain rate limited. Try again in {remaining}s.")

    logger.info("Retraining ML models with fresh data...")
    state.last_retrain_time = now

    X, y, source = state.dataset_loader.load_training_data()
    metrics = state.ml_model.train(X, y, dataset_source=source, use_cross_validation=True)
    return {"status": "retrained", "metrics": metrics}


# ---------------------------------------------------------------------------
#  ENDPOINT: Dataset Status
# ---------------------------------------------------------------------------
@app.get("/dataset-status", dependencies=[Depends(require_recruiter)])
async def get_dataset_status():
    return {
        "training_data_source": state.ml_model.dataset_source,
        "model_trained": state.ml_model.is_trained,
        "dataset_details": state.dataset_loader.get_status(),
    }


# ---------------------------------------------------------------------------
#  ENDPOINT: Export Candidate Report as PDF (server-side generation)
# ---------------------------------------------------------------------------
@app.get("/export/pdf/{analysis_id}")
def export_pdf_report(analysis_id: int, recruiter: bool = Depends(require_analysis_access)):
    """
    Generate a professional PDF report for a candidate analysis.
    Server-side PDF generation handles large reports that crash browser-based
    html2canvas. Uses structured text layout for recruiter-friendly output.
    """
    analysis = state.db.get_analysis_by_id(analysis_id)
    if not analysis:
        raise HTTPException(404, "Analysis not found.")

    report = visible_report(analysis["report_json"], recruiter)
    candidate = state.db.get_candidate(analysis["candidate_id"])

    try:
        import fitz  # PyMuPDF

        doc = fitz.open()
        WIDTH, HEIGHT = fitz.paper_size("a4")
        MARGIN = 50
        TEXT_WIDTH = WIDTH - 2 * MARGIN

        def new_page():
            page = doc.new_page(width=WIDTH, height=HEIGHT)
            return page, MARGIN + 40

        page, y = new_page()

        def write_text(text, fontsize=10, bold=False, color=(0, 0, 0)):
            nonlocal page, y
            font = "helv" if not bold else "hebo"
            # Built-in PDF fonts only cover basic Latin characters.
            text = str(text).replace("—", "-").replace("’", "'")
            indent = " " * (len(text) - len(text.lstrip()))
            average_width = fitz.get_text_length("abcdefghij nopqrst", fontname=font, fontsize=fontsize) / 18
            lines = [
                part
                for line in text.split("\n")
                for part in textwrap.wrap(
                    line, width=int(TEXT_WIDTH / average_width),
                    initial_indent=indent, subsequent_indent=indent,
                ) or [""]
            ]
            for line in lines:
                if y > HEIGHT - MARGIN - 20:
                    page, y = new_page()
                page.insert_text(
                    fitz.Point(MARGIN, y), line,
                    fontsize=fontsize, fontname=font, color=color,
                )
                y += fontsize + 4

        def write_separator():
            nonlocal page, y
            if y > HEIGHT - MARGIN - 20:
                page, y = new_page()
            page.draw_line(
                fitz.Point(MARGIN, y), fitz.Point(WIDTH - MARGIN, y),
                color=(0.8, 0.8, 0.8), width=0.5,
            )
            y += 12

        # --- Title ---
        write_text("SKILL GAP ANALYSIS REPORT", fontsize=18, bold=True, color=(0.1, 0.2, 0.5))
        y += 5
        write_text(f"Target Role: {report.get('target_role', 'N/A')}", fontsize=12, bold=True)
        y += 3

        # --- Candidate Info ---
        if candidate:
            name = candidate.get("name", "Unknown")
            email = candidate.get("email", "")
            github = candidate.get("github_username", "")
            write_text(f"Candidate: {name}", fontsize=11)
            if email:
                write_text(f"Email: {email}", fontsize=10)
            if github:
                write_text(f"GitHub: {github}", fontsize=10)
        y += 5
        write_separator()

        # --- Executive Summary ---
        es = report.get("executive_summary", {})
        write_text("EXECUTIVE SUMMARY", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
        y += 3
        write_text(f"Match Score: {es.get('match_score', 0):.1f}% ({es.get('match_label', '')})", fontsize=11, bold=True)
        for warning in report.get("warnings") or []:
            write_text(f"Note: {warning}", fontsize=9, color=(0.6, 0.4, 0))
        write_text(f"Resume Skills: {es.get('total_resume_skills', 0)}  |  GitHub Skills: {es.get('total_github_skills', 0)}", fontsize=10)
        write_text(f"Missing Critical Skills: {es.get('missing_critical_skills', 0)}", fontsize=10)
        write_text(f"Confidence: {es.get('confidence_score', 0):.1f}% — {es.get('confidence_rating', '')}", fontsize=10)
        y += 5

        # --- AI Candidate Summary (if available) ---
        ai_sum = report.get("ai_candidate_summary")
        if ai_sum:
            write_separator()
            write_text("AI CANDIDATE ASSESSMENT", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            if ai_sum.get("headline"):
                write_text(ai_sum["headline"], fontsize=11, bold=True)
            if ai_sum.get("executive_summary"):
                write_text(ai_sum["executive_summary"], fontsize=10)
            if ai_sum.get("hiring_recommendation"):
                write_text(f"Recommendation: {ai_sum['hiring_recommendation']}", fontsize=10, bold=True,
                           color=(0.0, 0.5, 0.0) if "Hire" in ai_sum["hiring_recommendation"] else (0.7, 0.0, 0.0))
            y += 5

        # --- Skill Breakdown ---
        write_separator()
        write_text("SKILL BREAKDOWN", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
        y += 3

        sb = report.get("skill_breakdown", {})
        for skill_data in (sb.get("required_analysis") or []):
            status = skill_data.get("status", "missing")
            symbol = {"strong": "[OK]", "claimed_only": "[RESUME]", "demonstrated_only": "[GITHUB]", "missing": "[MISSING]"}.get(status, "[?]")
            color = {"strong": (0, 0.5, 0), "claimed_only": (0.7, 0.5, 0), "demonstrated_only": (0, 0.4, 0.7), "missing": (0.8, 0, 0)}.get(status, (0, 0, 0))
            write_text(f"  {symbol} {skill_data.get('skill', '?')} — {status}", fontsize=9, color=color)

        y += 5
        if sb.get("nice_to_have_analysis"):
            write_text("Nice-to-Have Skills:", fontsize=10, bold=True)
            for skill_data in sb["nice_to_have_analysis"]:
                status = skill_data.get("status", "missing")
                write_text(f"  {skill_data.get('skill', '?')} — {status}", fontsize=9)
            y += 5

        # --- Recommendations ---
        recs = report.get("recommendations", [])
        if recs:
            write_separator()
            write_text("RECOMMENDATIONS", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            for rec in recs[:10]:
                priority_color = (0.8, 0, 0) if rec.get("priority") == "Urgent" else (0.6, 0.4, 0)
                write_text(f"  [{rec.get('priority', '')}] {rec.get('action', '')}", fontsize=9, color=priority_color)
            y += 5

        # --- Learning Path ---
        learning_path = report.get("learning_path") or []
        if learning_path and not report.get("ai_learning_path"):
            write_separator()
            write_text("LEARNING PATH", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            for lp in learning_path:
                priority_color = (0.8, 0, 0) if lp.get("priority") == "Critical" else (0.6, 0.4, 0)
                meta = f" ({lp.get('difficulty', '')}, {lp.get('estimated_time', '')})" if lp.get("difficulty") else ""
                write_text(f"  [{lp.get('priority', '')}] {lp.get('skill', '')}{meta}", fontsize=9, color=priority_color)
                if lp.get("suggested_path"):
                    write_text(f"    {lp['suggested_path']}", fontsize=8, color=(0.3, 0.3, 0.3))
            y += 5

        # --- ML Insights ---
        ml = report.get("ml_insights") or {}
        if ml.get("lr_accuracy") is not None:
            write_separator()
            write_text("ML MODEL INSIGHTS", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            write_text(f"Logistic Regression Accuracy: {ml.get('lr_accuracy', 0)}%", fontsize=10)
            write_text(f"Decision Tree Accuracy: {ml.get('dt_accuracy', 0)}%", fontsize=10)
            if ml.get("ensemble_explanation"):
                write_text(f"Ensemble: {ml['ensemble_explanation']}", fontsize=9)
            if ml.get("model_explanation"):
                write_text(f"How it works: {ml['model_explanation']}", fontsize=9)
            y += 5

        # --- Skill Credibility (if available) ---
        cred = report.get("ai_skill_credibility")
        if cred:
            write_separator()
            write_text("SKILL CREDIBILITY ASSESSMENT", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            if cred.get("overall_credibility_score") is not None:
                write_text(f"Credibility Score: {cred['overall_credibility_score']}/10", fontsize=11, bold=True)
            if cred.get("assessment"):
                write_text(cred["assessment"], fontsize=9)
            if cred.get("verified_skills"):
                write_text(f"Verified: {', '.join(cred['verified_skills'])}", fontsize=9, color=(0, 0.5, 0))
            if cred.get("questionable_skills"):
                write_text(f"Needs Verification: {', '.join(cred['questionable_skills'])}", fontsize=9, color=(0.8, 0, 0))
            y += 5

        # --- Role-Fit Analysis (if available) ---
        rolefit = report.get("ai_role_fit_narrative")
        if rolefit:
            write_separator()
            write_text("ROLE-FIT ANALYSIS", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            if rolefit.get("fit_score") is not None:
                write_text(f"Role Fit Score: {rolefit['fit_score']}/10", fontsize=11, bold=True)
            if rolefit.get("narrative"):
                write_text(rolefit["narrative"], fontsize=9)
            if rolefit.get("standout_qualities"):
                write_text(f"Standout Qualities: {', '.join(rolefit['standout_qualities'])}", fontsize=9, color=(0, 0.5, 0))
            if rolefit.get("growth_areas"):
                write_text(f"Growth Areas: {', '.join(rolefit['growth_areas'])}", fontsize=9, color=(0.7, 0.5, 0))
            if rolefit.get("onboarding_estimate"):
                write_text(f"Estimated Onboarding: {rolefit['onboarding_estimate']}", fontsize=9)
            y += 5

        # --- AI Resume Coach (if available) ---
        feedback = report.get("ai_feedback")
        if feedback:
            write_separator()
            write_text("AI RESUME COACH", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            if feedback.get("overall_advice"):
                write_text(feedback["overall_advice"], fontsize=9)
            if feedback.get("resume_tips"):
                write_text("Improvement Tips:", fontsize=10, bold=True)
                for tip in feedback["resume_tips"][:5]:
                    write_text(f"  - {tip}", fontsize=9)
            if feedback.get("keyword_suggestions"):
                write_text(f"ATS Keywords to Add: {', '.join(feedback['keyword_suggestions'])}", fontsize=9)
            y += 5

        # --- AI Interview Prep (if available) ---
        questions = report.get("ai_interview_questions") or []
        if questions:
            write_separator()
            write_text("AI INTERVIEW PREP", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            for q in questions[:5]:
                diff_color = (0.8, 0, 0) if q.get("difficulty") == "hard" else (0.6, 0.4, 0) if q.get("difficulty") == "medium" else (0, 0.5, 0)
                write_text(f"  [{q.get('difficulty', '')}] ({q.get('skill', '')}) {q.get('question', '')}", fontsize=9, color=diff_color)
                if q.get("prep_hint"):
                    write_text(f"    Prep: {q['prep_hint']}", fontsize=8, color=(0.3, 0.3, 0.3))
            y += 5

        # --- AI Learning Path (if available) ---
        ai_lp = report.get("ai_learning_path") or []
        if ai_lp:
            write_separator()
            write_text("AI LEARNING PATH", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            for item in ai_lp[:8]:
                week = item.get("week", "")
                write_text(f"  Week {week}: {item.get('skill', '')}", fontsize=10, bold=True)
                if item.get("resources"):
                    for r in item["resources"][:3]:
                        name_str = r.get("name", r) if isinstance(r, dict) else str(r)
                        write_text(f"    - {name_str}", fontsize=8, color=(0.3, 0.3, 0.3))
                if item.get("project_idea"):
                    write_text(f"    Project: {item['project_idea']}", fontsize=8, color=(0.3, 0.3, 0.3))
            y += 5

        # --- GitHub Insights ---
        gi = report.get("github_insights") or {}
        if gi.get("repos_analyzed"):
            write_separator()
            write_text("GITHUB INSIGHTS", fontsize=13, bold=True, color=(0.1, 0.2, 0.5))
            y += 3
            write_text(f"Repositories Analyzed: {gi['repos_analyzed']}", fontsize=10)
            if gi.get("total_topics"):
                write_text(f"Topics Found: {gi['total_topics']}", fontsize=10)
            if gi.get("hidden_strengths"):
                write_text(f"Hidden Strengths: {', '.join(gi['hidden_strengths'])}", fontsize=9, color=(0, 0.4, 0.7))
            for lang in (gi.get("top_languages") or [])[:5]:
                kb = lang.get("bytes", 0) / 1000
                write_text(f"  {lang.get('language', '?')}: {kb:.1f} KB", fontsize=9)
            y += 5

        # --- Footer ---
        write_separator()
        generated_at = report.get("generated_at", "")
        if generated_at:
            write_text(f"Generated: {generated_at}", fontsize=8, color=(0.5, 0.5, 0.5))
        write_text("Generated by Automated Recruiting Platform", fontsize=8, color=(0.5, 0.5, 0.5))

        # Save to buffer
        buf = io.BytesIO()
        doc.save(buf)
        doc.close()
        buf.seek(0)

        name = (candidate or {}).get("name", "Candidate")
        role = report.get("target_role", "Role")
        filename = _safe_filename(f"Report_{name}_{role}.pdf")

        return StreamingResponse(
            buf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    except Exception as e:
        logger.exception(f"PDF generation failed: {e}")
        raise HTTPException(500, "The PDF could not be created.")


# ---------------------------------------------------------------------------
#  ENDPOINT: Export Batch Results as CSV (server-side, handles big data)
# ---------------------------------------------------------------------------
def _safe_filename(name: str) -> str:
    """Keep download names to characters that are safe in an HTTP header."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)


def _csv_safe(val):
    """Prefix strings that start with formula-triggering chars to prevent CSV injection."""
    if isinstance(val, str) and val and val[0] in "=+@-\t\r":
        return "'" + val
    return val


@app.get("/export/batch-csv/{batch_id}", dependencies=[Depends(require_recruiter)])
def export_batch_csv(batch_id: int):
    """
    Generate a comprehensive CSV export for a batch job.
    Handles large batches that would be slow to export client-side.
    """
    job = state.db.get_batch_job(batch_id)
    if not job:
        raise HTTPException(404, "Batch job not found.")

    import csv
    buf = io.StringIO()
    writer = csv.writer(buf)

    # Header
    writer.writerow([
        "Rank", "Name", "Email", "GitHub", "Match Score (%)",
        "Composite Score", "Gap Score (%)", "Confidence (%)",
        "Resume Skills Count", "GitHub Skills Count",
        "Missing Skills Count", "Missing Skills", "Filename", "Score Based On",
    ])

    rankings = job.get("results", [])
    for r in rankings:
        writer.writerow([
            r.get("rank", ""),
            _csv_safe(r.get("name", "")),
            _csv_safe(r.get("email", "")),
            _csv_safe(r.get("github_username", "")),
            f"{r.get('match_score', 0):.1f}",
            f"{r.get('composite_score', 0):.1f}",
            f"{r.get('gap_score', 0):.1f}",
            f"{r.get('confidence', 0):.1f}",
            r.get("resume_skills_count", 0),
            r.get("github_skills_count", 0),
            r.get("missing_count", 0),
            _csv_safe("; ".join(r.get("missing_required") or [])),
            _csv_safe(r.get("filename", "")),
            "Resume only" if r.get("score_basis") == "resume_only" else "Resume and GitHub",
        ])

    buf.seek(0)
    role = job.get("target_role", "Role")
    filename = _safe_filename(f"Batch_{role}_{batch_id}.csv")

    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
#  ENDPOINT: Export All Candidates as CSV
# ---------------------------------------------------------------------------
@app.get("/export/candidates-csv", dependencies=[Depends(require_recruiter)])
def export_candidates_csv(target_role: str = ""):
    """Export all candidates (optionally filtered by role) as CSV for ATS import."""
    import csv

    if target_role and target_role in state.job_roles_data:
        rankings = state.db.get_ranked_candidates(target_role, limit=500)
    else:
        candidates_raw = state.db.get_all_candidates(limit=500, offset=0)
        rankings = candidates_raw

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Candidate ID", "Name", "Email", "Phone", "GitHub",
        "LinkedIn", "Education", "Skills Count",
    ])

    for c in rankings:
        writer.writerow([
            c.get("id", c.get("candidate_id", "")),
            _csv_safe(c.get("name", "")),
            _csv_safe(c.get("email", "")),
            _csv_safe(c.get("phone", "")),
            _csv_safe(c.get("github_username", "")),
            _csv_safe(c.get("linkedin_url", "")),
            _csv_safe(c.get("education", "")),
            c.get("resume_skills_count", len(c.get("extracted_skills", []))),
        ])

    buf.seek(0)
    filename = _safe_filename(f"Candidates_{target_role or 'All'}.csv")

    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


app.include_router(create_jobs_router(state, limiter))


# ---------------------------------------------------------------------------
#  Serve React Frontend (static files from unified Docker build)
# ---------------------------------------------------------------------------
from fastapi.staticfiles import StaticFiles  # noqa: E402

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(static_dir):
    # Serve /assets (JS, CSS, images)
    assets_dir = os.path.join(static_dir, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="static-assets")

    from pathlib import Path as _Path
    _static_root = _Path(static_dir).resolve()

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        """Catch-all: serve index.html for React SPA routing."""
        requested = (_static_root / full_path).resolve()
        if requested.is_relative_to(_static_root) and requested.is_file():
            return FileResponse(requested)
        return FileResponse(_static_root / "index.html")


# ---------------------------------------------------------------------------
#  Run with Uvicorn (if executed directly)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
