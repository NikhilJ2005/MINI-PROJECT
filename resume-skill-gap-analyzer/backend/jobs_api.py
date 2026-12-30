"""
The recruiter side: create a job, add resumes, see who fits and why, decide, export.

Visitors use it through a demo sign-in, which gives them a private workspace.
"""

import io
import json
import os
import re
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, Response, UploadFile
from loguru import logger
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from pydantic import BaseModel, Field

from modules.groq_llm import generate_jd_skills_extraction
from modules.interview import write_questions
from modules.job_store import WORKSPACE_DAYS, JobStore, LimitReached
from modules.resume_match import canonical_skill, confirm, match_resume, rank, suggest_job
from modules.resume_parser import find_skills

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_RESUME_CHARS = 60_000
DECISIONS = {"new": "Not decided", "shortlist": "Shortlist", "maybe": "Maybe", "reject": "Reject"}
_SAMPLE_PATH = os.path.join(os.path.dirname(__file__), "data", "sample_job.json")


class Skill(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    must_have: bool = True


class JobBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=20_000)
    skills: List[Skill] = Field(max_length=40)


class SuggestBody(BaseModel):
    description: str = Field(min_length=1, max_length=20_000)


class ApplicantChanges(BaseModel):
    status: Optional[Literal["new", "shortlist", "maybe", "reject"]] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class Confirmation(BaseModel):
    skill: str = Field(max_length=60)
    confirmed: bool


def _clean_job(body: JobBody) -> Dict:
    skills = {}
    for skill in body.skills:
        name = canonical_skill(skill.name)
        if name:
            must_have = skill.must_have or skills.get(name, False)
            skills[name] = must_have
    if not any(skills.values()):
        raise HTTPException(400, "Add at least one must-have skill.")
    if not body.title.strip():
        raise HTTPException(400, "Give the job a title.")
    return {
        "title": body.title.strip(),
        "description": body.description,
        "skills": [{"name": n, "must_have": m} for n, m in skills.items()],
    }


def _add_ai_skills(suggestion: Dict, description: str) -> None:
    """Add skills our list doesn't know, such as Tally. Only ones the description really names."""
    ai = generate_jd_skills_extraction(description) or {}
    known = {s["name"].lower() for s in suggestion["skills"]}
    for key, must_have in (("required_skills", True), ("nice_to_have", False)):
        for name in ai.get(key) or []:
            if not isinstance(name, str) or not 1 < len(name) <= 40 or len(name.split()) > 4:
                continue
            if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", description, re.IGNORECASE):
                continue
            name = canonical_skill(name)
            if name.lower() not in known and len(suggestion["skills"]) < 40:
                known.add(name.lower())
                suggestion["skills"].append({"name": name, "must_have": must_have})


def read_job_description(description: str) -> Dict:
    """Suggest a title and up to 40 skills from a job description."""
    suggestion = suggest_job(description, find_skills)
    suggestion["skills"] = suggestion["skills"][:40]
    _add_ai_skills(suggestion, description)
    return suggestion


def _result_label(s: Dict) -> str:
    if s.get("confirmed"):
        return "Confirmed by you, worded differently"
    if s["found"]:
        label = "Used in a job or project" if s["from_work"] else "Mentioned"
        return label + (f" (through {s['via']})" if s["via"] else "")
    return "Possible match, worded differently" if s.get("possible") else "Not found"


def _build_excel(job: Dict, applicants: List[Dict]) -> bytes:
    book = Workbook()
    people, proof = book.active, book.create_sheet("Proof")
    people.title = "Applicants"

    def fill(sheet, header, rows, widths):
        for r, row in enumerate([header, *rows], 1):
            for c, value in enumerate(row, 1):
                cell = sheet.cell(r, c)
                if isinstance(value, str):
                    # Written as text, so a name like "=1+1" can't run as a formula.
                    cell.value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
                    cell.data_type = "s"
                else:
                    cell.value = value
                cell.font = Font(bold=r == 1)
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for c, width in enumerate(widths):
            sheet.column_dimensions["ABCDEFGHIJK"[c]].width = width
        sheet.freeze_panes = "A2"

    fill(people, [
        "Rank", "Name", "Decision", "Must-haves met", "Missing must-haves", "Nice-to-haves met",
        "Email", "Phone", "Education", "Notes", "Resume file",
    ], [[
        a["rank"], a["name"], DECISIONS[a["status"]],
        f"{a['match']['must_met']} of {a['match']['must_total']}", ", ".join(a["match"]["missing"]),
        f"{a['match']['nice_met']} of {a['match']['nice_total']}",
        a["email"], a["phone"], a["education"], a["notes"], a["filename"],
    ] for a in applicants], [6, 24, 12, 12, 28, 12, 28, 18, 36, 36, 24])
    fill(proof, ["Name", "Skill", "Type", "Result", "Line from the resume"], [[
        a["name"], s["skill"], label, _result_label(s), s["line"] or (s.get("possible") or {}).get("line", ""),
    ] for a in applicants for label, key in (("Must-have", "must_have"), ("Nice-to-have", "nice_to_have"))
        for s in a["match"][key]], [24, 20, 14, 26, 90])

    questions = [
        [a["name"], q["skill"], q["question"], q["listen_for"]]
        for a in applicants if a["questions"] for q in a["questions"]["items"]
    ]
    if questions:
        fill(book.create_sheet("Interview questions"),
             ["Name", "Skill", "Question", "Listen for"], questions, [24, 20, 80, 50])

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def create_jobs_router(state, limiter) -> APIRouter:
    router = APIRouter()
    sample_cache: Dict = {}

    def store() -> JobStore:
        return state.jobs

    # -------------------------------------------------------------- access
    def workspace(x_workspace_token: str = Header("")) -> Dict:
        found = store().open_workspace(x_workspace_token) if x_workspace_token else None
        if not found:
            raise HTTPException(401, "Your demo session has ended. Please start a new one.")
        return found

    def own_job(job_id: int, x_workspace_token: str = Header("")) -> Dict:
        job = store().get_job(x_workspace_token, job_id)
        if not job:
            workspace(x_workspace_token)  # explains it when the whole session has ended
            raise HTTPException(404, "That job was not found.")
        return job

    def read_resume(text: str) -> Dict:
        return state.resume_parser.extract_personal_info(text)

    def ranked(job: Dict) -> List[Dict]:
        return rank(store().list_applicants(job["id"]))

    def sample_job() -> Dict:
        if not sample_cache:
            with open(_SAMPLE_PATH, encoding="utf-8") as f:
                sample = json.load(f)
            sample["people"] = [
                (read_resume(r["text"]), r["filename"], r["text"], match_resume(r["text"], sample["skills"]))
                for r in sample.pop("resumes")
            ]
            sample_cache.update(sample)
        return sample_cache

    # ------------------------------------------------------------- sign-in
    @router.post("/demo/recruiter")
    @limiter.limit("120/hour")  # a whole class can share one address
    def start_recruiter_demo(request: Request):
        """Open a private workspace with a sample job in it. Asks for no personal details."""
        try:
            token, expires_at = store().create_workspace(sample_job())
        except LimitReached as e:
            raise HTTPException(503, str(e))
        return {"token": token, "expires_at": expires_at, "days": WORKSPACE_DAYS}

    @router.delete("/workspace")
    def delete_everything(ws: Dict = Depends(workspace)):
        store().delete_workspace(ws["id"])
        return {"deleted": True}

    # ---------------------------------------------------------------- jobs
    @router.get("/jobs")
    def list_jobs(ws: Dict = Depends(workspace)):
        return {"jobs": store().list_jobs(ws["id"]), "expires_at": ws["expires_at"]}

    @router.post("/jobs/suggest-skills", dependencies=[Depends(workspace)])
    @limiter.limit("20/minute")
    def suggest_skills(request: Request, body: SuggestBody):
        """Read a job description and suggest a title and skills. The recruiter has the last word."""
        return read_job_description(body.description)

    @router.post("/jobs", status_code=201)
    @limiter.limit("30/minute")
    def create_job(request: Request, body: JobBody, ws: Dict = Depends(workspace)):
        try:
            return {"id": store().create_job(ws["id"], **_clean_job(body))}
        except LimitReached as e:
            raise HTTPException(409, str(e))

    @router.get("/jobs/{job_id}")
    def get_job(job: Dict = Depends(own_job)):
        return {"job": job, "applicants": ranked(job)}

    @router.put("/jobs/{job_id}")
    @limiter.limit("30/minute")
    def update_job(request: Request, body: JobBody, job: Dict = Depends(own_job)):
        clean = _clean_job(body)
        store().update_job(job["id"], **clean, match=lambda text: match_resume(text, clean["skills"]))
        return {"job": {**job, **clean}, "applicants": ranked(job)}

    @router.delete("/jobs/{job_id}")
    def delete_job(job: Dict = Depends(own_job)):
        store().delete_job(job["id"])
        return {"deleted": True}

    @router.get("/jobs/{job_id}/export")
    @limiter.limit("20/minute")
    def export_job(request: Request, only: Literal["all", "shortlist"] = "all", job: Dict = Depends(own_job)):
        applicants = [a for a in ranked(job) if only == "all" or a["status"] == only]
        name = re.sub(r"[^A-Za-z0-9]+", "-", job["title"]).strip("-") or "job"
        return Response(
            _build_excel(job, applicants),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}-{only}.xlsx"'},
        )

    # ---------------------------------------------------------- applicants
    @router.post("/jobs/{job_id}/applicants")
    @limiter.limit("200/minute")
    def add_applicant(request: Request, job: Dict = Depends(own_job), resume: UploadFile = File(...)):
        """Add one resume. The page sends a batch one file at a time, to show real progress."""
        filename = os.path.basename(resume.filename or "resume")[:200]
        data = resume.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "This file is larger than 10 MB.")
        try:
            text, scanned = state.resume_parser.read_file(data, filename)
        except ValueError as e:
            raise HTTPException(422, str(e))
        text = text[:MAX_RESUME_CHARS]
        info = read_resume(text)
        info["name"] = info["name"] or os.path.splitext(filename)[0]
        try:
            applicant_id, updated = store().save_applicant(
                job["id"], info, filename, text, match_resume(text, job["skills"]), scanned)
        except LimitReached as e:
            raise HTTPException(409, str(e))
        logger.info(f"[Jobs] Resume added to job {job['id']} (updated={updated})")
        return {"id": applicant_id, "name": info["name"], "updated": updated}

    @router.patch("/jobs/{job_id}/applicants/{applicant_id}")
    def change_applicant(applicant_id: int, body: ApplicantChanges, job: Dict = Depends(own_job)):
        changes = body.model_dump(exclude_none=True)
        if not changes:
            raise HTTPException(400, "Nothing to change.")
        if not store().update_applicant(job["id"], applicant_id, changes):
            raise HTTPException(404, "That applicant was not found.")
        return changes

    @router.post("/jobs/{job_id}/applicants/{applicant_id}/confirm")
    def confirm_skill(applicant_id: int, body: Confirmation, job: Dict = Depends(own_job)):
        """Count a suggested match, or stop counting it. Returns everyone in their new order."""
        if not store().change_match(
                job["id"], applicant_id, lambda match: confirm(match, body.skill, body.confirmed)):
            raise HTTPException(404, "There is no suggestion for that skill.")
        return {"job": job, "applicants": ranked(job)}

    @router.post("/jobs/{job_id}/applicants/{applicant_id}/questions")
    @limiter.limit("20/minute")
    def interview_questions(request: Request, applicant_id: int, job: Dict = Depends(own_job)):
        """Write interview questions for someone on the shortlist, and keep them."""
        applicant = store().get_applicant(job["id"], applicant_id)
        if not applicant:
            raise HTTPException(404, "That applicant was not found.")
        if applicant["status"] != "shortlist":
            raise HTTPException(409, "Shortlist this person first.")
        questions = write_questions(job["title"], applicant["match"])
        store().save_questions(job["id"], applicant_id, questions)
        return questions

    @router.get("/jobs/{job_id}/applicants/{applicant_id}/resume")
    def get_resume(applicant_id: int, job: Dict = Depends(own_job)):
        text = store().get_resume_text(job["id"], applicant_id)
        if text is None:
            raise HTTPException(404, "That applicant was not found.")
        return {"text": text}

    @router.delete("/jobs/{job_id}/applicants/{applicant_id}")
    def delete_applicant(applicant_id: int, job: Dict = Depends(own_job)):
        if not store().delete_applicant(job["id"], applicant_id):
            raise HTTPException(404, "That applicant was not found.")
        return {"deleted": True}

    return router
