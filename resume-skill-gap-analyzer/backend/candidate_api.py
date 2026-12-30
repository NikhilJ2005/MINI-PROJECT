"""
The candidate side: check one resume against a job.

Uses the same matching as the recruiter side, so both always agree. GitHub can mark
skills as verified, and AI writes tips. Neither changes the result.
"""

import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Tuple

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from loguru import logger

from jobs_api import MAX_FILE_BYTES, MAX_RESUME_CHARS, read_job_description
from modules.groq_llm import (
    generate_ai_feedback, generate_interview_questions, generate_learning_path,
    is_available as groq_available,
)
from modules.resume_match import match_resume
from modules.resume_parser import hide_contact_details
from modules.web_search import enrich_learning_path, is_available as serper_available
from pdf_report import build_pdf

_GITHUB_NAME = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?")


# ---------------------------------------------------------------------------
#  Working out the result
# ---------------------------------------------------------------------------
def things_to_fix(match: Dict, github_skills: List[str], info: Dict, scanned: bool) -> List[Dict]:
    """The most useful changes, most important first. Needs no AI."""
    def names(skills):
        return ", ".join(s["skill"] for s in skills)

    fixes = []
    missing = [s for s in match["must_have"] if not s["found"]]
    hidden = [s for s in missing if s["skill"] in github_skills]
    absent = [s for s in missing if s["skill"] not in github_skills]
    listed = [s for s in match["must_have"] if s["found"] and not s["from_work"]]
    if scanned:
        fixes.append(("Send a real document, not a scan",
                      "Your resume is a picture. Many companies' software can't read those, and some words "
                      "may be wrong here. Save it as a PDF from Word or Google Docs instead."))
    if hidden:
        fixes.append((f"Add {names(hidden)}", "It is on your GitHub, but your resume doesn't say so."))
    if absent:
        fixes.append((f"Missing: {names(absent)}",
                      "If you have used it, add a line saying where. If not, see Learn below."))
    if listed:
        fixes.append((f"Show where you used {names(listed)}",
                      "It is only mentioned. A line under a job or project counts for more."))
    if not info.get("email"):
        fixes.append(("Add your email address", "We couldn't find one, so a recruiter may not be able to reach you."))
    return [{"title": title, "detail": detail} for title, detail in fixes]


def ai_sections(resume_text: str, job_title: str, match: Dict, analysis: Dict, skills: List[str]) -> Dict:
    """Tips, practice questions and a learning plan, asked for at the same time to save waiting."""
    found = [s["skill"] for s in match["must_have"] + match["nice_to_have"] if s["found"]]
    with ThreadPoolExecutor(3) as pool:
        tasks = {
            "ai_feedback": pool.submit(
                generate_ai_feedback, resume_text=hide_contact_details(resume_text), target_role=job_title,
                missing_skills=match["missing"], strengths=found, match_score=analysis["match_score"]),
            "ai_interview_questions": pool.submit(
                generate_interview_questions, target_role=job_title, claimed_skills=skills,
                missing_skills=match["missing"], claims_not_proven=analysis["claims_not_proven"]),
            "ai_learning_path": pool.submit(
                generate_learning_path, target_role=job_title, current_skills=skills,
                missing_skills=analysis["missing_required"] + analysis["missing_nice_to_have"]),
        }
    sections = {}
    for name, task in tasks.items():
        try:
            if task.result():
                sections[name] = task.result()
        except Exception as e:
            logger.warning(f"[AI] {name} failed: {e}")
    if "ai_learning_path" in sections and serper_available():
        try:
            sections["ai_learning_path"] = enrich_learning_path(sections["ai_learning_path"])
        except Exception as e:
            logger.warning(f"[WebSearch] Could not look up links: {e}")
    return sections


def github_warning(github: Dict) -> List[str]:
    """Say so when GitHub limits what we can show. None of these change the result."""
    if github["status"] == "unavailable":
        return ["GitHub could not be checked right now, so no skills are marked as verified. This does not lower your result."]
    if github["status"] == "not_found":
        return ["That GitHub profile was not found, so no skills are marked as verified. This does not lower your result."]
    if github.get("partial"):
        return ["GitHub limited our requests part-way through, so some GitHub skills may be missing."]
    return []


def create_candidate_router(state, limiter) -> APIRouter:
    router = APIRouter()

    def job_for_request(target_role: str, description: str) -> Tuple[str, List[str], List[str]]:
        """The job to check against, as (title, must-haves, nice-to-haves)."""
        if description.strip():
            job = read_job_description(description)
            must = [s["name"] for s in job["skills"] if s["must_have"]]
            nice = [s["name"] for s in job["skills"] if not s["must_have"]]
            if not must and not nice:
                raise HTTPException(
                    422, "We found no skills in that job description. Paste the part that lists what they want.")
            # When everything is worded as optional, treat it all as what they want.
            return job["title"] or "This job", must or nice, nice if must else []
        role = state.job_roles.get(target_role)
        if not role:
            raise HTTPException(400, "Paste a job description, or choose a role from the list.")
        return target_role, role["required_skills"], role.get("nice_to_have", [])

    async def check_github(username: str) -> Dict:
        nothing = {"demonstrated_skills": [], "repos_analyzed": 0, "raw_languages": {}, "raw_topics": []}
        if not username:
            return {**nothing, "status": "not_provided"}
        if not _GITHUB_NAME.fullmatch(username):
            return {**nothing, "status": "not_found"}
        try:
            return await state.github_analyzer.analyze_github_profile(username, state.skills_master)
        except Exception as e:
            logger.exception(f"GitHub analysis failed: {e}")
            return {**nothing, "status": "unavailable"}

    def build_report(text: str, scanned: bool, info: Dict, title: str, must: List[str], nice: List[str],
                     github: Dict, username: str) -> Tuple[Dict, Dict, List[str]]:
        """Returns (report, analysis, resume_skills)."""
        match = match_resume(
            text, [{"name": s, "must_have": True} for s in must] + [{"name": s, "must_have": False} for s in nice])
        found = {s["skill"] for s in match["must_have"] + match["nice_to_have"] if s["found"]}
        # For this job's skills, the match above has the last word.
        skills = set(state.resume_parser.extract_skills(text, state.skills_master))
        skills = sorted((skills - set(must) - set(nice)) | found)
        github_skills = github["demonstrated_skills"]

        matrix = state.feature_engineer.create_skill_matrix(
            skills, github_skills, must, nice, repos_analyzed=github["repos_analyzed"],
            skills_master=state.skills_master)
        X, _ = state.feature_engineer.encode_for_model(matrix)
        predictions = state.ml_model.predict(X)
        analysis = state.skill_gap_analyzer.analyze(
            claimed_skills=skills, demonstrated_skills=github_skills, target_role=title,
            job_roles_data={title: {"required_skills": must, "nice_to_have": nice}},
            ml_predictions=predictions, probabilities=predictions["ensemble_probabilities"],
            skill_matrix=matrix, github_checked=github["status"] == "ok")
        report = state.report_generator.generate_report(
            analysis_result=analysis, target_role=title, github_username=username, resume_skills=skills,
            github_skills=github_skills, model_summary=state.ml_model.get_model_summary(),
            github_insights_data=github)

        report.update(
            match=match, candidate_info=info, warnings=github_warning(github),
            fixes=things_to_fix(match, github_skills, info, scanned))
        if groq_available():
            sections = ai_sections(text, title, match, analysis, skills)
            report.update(sections)
            if not sections:
                report["warnings"].append("The AI tips could not be written this time. Everything else is complete.")
        return report, analysis, skills

    def save(text: str, filename: str, info: Dict, report: Dict, analysis: Dict, skills: List[str]) -> int:
        candidate_id = state.db.insert_candidate({
            **info, "name": info.get("name") or filename, "github_username": report["github_username"],
            "resume_text": text, "resume_filename": filename, "extracted_skills": skills,
        })
        return state.db.insert_analysis({
            **{k: analysis[k] for k in ("match_score", "gap_score", "confidence", "composite_score")},
            "candidate_id": candidate_id, "target_role": report["target_role"], "report": report,
            "github_skills": report["github_skills"], "missing_skills": analysis["missing_required"],
        })

    def own_analysis(analysis_id: int, x_analysis_token: str = Header("")) -> Dict:
        analysis = None
        if state.tokens.is_valid(analysis_id, x_analysis_token):
            analysis = state.db.get_analysis(analysis_id)
        if not analysis or "match" not in analysis["report_json"]:  # the same answer either way, so ids can't be probed
            raise HTTPException(404, "That check was not found. It may have been deleted after 7 days.")
        return analysis

    # ----------------------------------------------------------- endpoints
    @router.get("/job-roles")
    def job_roles():
        return {"job_roles": sorted(state.job_roles)}

    @router.post("/analyze")
    @limiter.limit("20/minute")
    async def analyze(
        request: Request,
        resume_file: UploadFile = File(...),
        description: str = Form("", max_length=20_000),
        target_role: str = Form("", max_length=200),
        github_username: str = Form("", max_length=39),
    ):
        """Check a resume against a pasted job description, or one of the listed roles."""
        filename = (resume_file.filename or "resume")[:200]
        data = await resume_file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "This file is larger than 10 MB.")

        # Reading files and asking the AI are slow, so they stay off the main loop.
        title, must, nice = await asyncio.to_thread(job_for_request, target_role, description)
        try:
            text, scanned = await asyncio.to_thread(state.resume_parser.read_file, data, filename)
        except ValueError as e:
            raise HTTPException(422, str(e))
        text = text[:MAX_RESUME_CHARS]
        info = await asyncio.to_thread(state.resume_parser.extract_personal_info, text)
        username = github_username.strip() or info.get("github_username", "")
        github = await check_github(username)
        try:
            report, analysis, skills = await asyncio.to_thread(
                build_report, text, scanned, info, title, must, nice, github, username)
            analysis_id = await asyncio.to_thread(save, text, filename, info, report, analysis, skills)
        except Exception as e:
            logger.exception(f"Check failed: {e}")
            raise HTTPException(500, "The check failed. Please try again.")
        return {**report, "analysis_id": analysis_id, "access_token": state.tokens.create(analysis_id)}

    @router.get("/analysis/{analysis_id}")
    def get_analysis(analysis: Dict = Depends(own_analysis)):
        return {**analysis["report_json"], "analysis_id": analysis["id"]}

    @router.delete("/analysis/{analysis_id}")
    def delete_analysis(analysis: Dict = Depends(own_analysis)):
        """Delete the check and the resume it was made from."""
        state.db.delete_candidate(analysis["candidate_id"])
        return {"deleted": True}

    @router.get("/export/pdf/{analysis_id}")
    def export_pdf(analysis: Dict = Depends(own_analysis)):
        name = re.sub(r"[^A-Za-z0-9]+", "-", analysis["target_role"]).strip("-") or "job"
        return Response(
            build_pdf(analysis["report_json"]), media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="Resume-check-{name}.pdf"'})

    @router.get("/how-it-works")
    def how_it_works():
        """What the ML models are and how they were tested, for the page that explains the app."""
        summary = state.ml_model.get_model_summary()
        importance = summary["feature_importance"].get("dt_importance") or {}
        return {
            **{k: summary[k] for k in ("lr_accuracy", "dt_accuracy", "training_explanation")},
            "top_features": sorted(importance.items(), key=lambda kv: -kv[1])[:5],
        }

    return router
