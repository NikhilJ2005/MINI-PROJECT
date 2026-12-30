"""
Interview questions for one shortlisted person, based on the proof found in their resume.

Groq writes them when it is available. Otherwise they are put together from the same
proof, so a recruiter always gets something useful. Groq only sees the job title, the
skills and the matching resume lines, with emails, links and phone numbers removed.
"""

from typing import Dict, List

from modules.groq_llm import generate_recruiter_questions
from modules.resume_parser import hide_contact_details

MAX_QUESTIONS = 8


def questions_from_proof(match: Dict) -> List[Dict]:
    """Questions that need no AI: ask about real work first, then bare claims, then gaps."""
    skills = match["must_have"] + match["nice_to_have"]
    used = {}
    for s in skills:
        if s["from_work"]:
            used.setdefault(s["line"], s["skill"])  # one question per line, not per skill
    listed = [s["skill"] for s in skills if s["found"] and not s["from_work"]]
    questions = [{
        "skill": skill,
        "question": f"Your resume says: \u201c{line}\u201d What was your own part in this, and what would you do differently now?",
        "listen_for": "What they did themselves, why they chose it, and how it turned out.",
    } for line, skill in list(used.items())[:3]]
    questions += [{
        "skill": skill,
        "question": f"You mention {skill}. Tell me about something you built or fixed with it.",
        "listen_for": "A real example with details. A vague answer can mean they have only read about it.",
    } for skill in listed[:3]]
    unclear = [s for s in match["must_have"] if s.get("possible") and not s["found"]]
    questions += [{
        "skill": s["skill"],
        "question": f"Your resume says: \u201c{s['possible']['line']}\u201d Would you call that {s['skill']}? Tell me more.",
        "listen_for": f"Whether what they did really was {s['skill']}, and how much of it was their own work.",
    } for s in unclear[:2]]
    asked = {s["skill"] for s in unclear}
    questions += [{
        "skill": skill,
        "question": f"This job uses {skill}, which is not on your resume. Have you used it, or something close to it?",
        "listen_for": "Related experience, and how they go about learning a new tool.",
    } for skill in [m for m in match["missing"] if m not in asked][:2]]
    return questions


def _clean(items) -> List[Dict]:
    """Keep only well-formed questions from the AI."""
    questions = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        fields = {k: item.get(k) for k in ("skill", "question", "listen_for")}
        if isinstance(fields["question"], str) and fields["question"].strip():
            questions.append({k: v.strip()[:600] if isinstance(v, str) else "" for k, v in fields.items()})
    return questions[:MAX_QUESTIONS]


def write_questions(job_title: str, match: Dict) -> Dict:
    """Returns {"source": "ai" or "resume", "items": [{skill, question, listen_for}]}."""
    def useful_line(s: Dict) -> str:
        """The proof to ask about. A bare list of skills is left out: it only leads to vague questions."""
        if s["found"]:
            return hide_contact_details(s["line"]) if s["from_work"] else ""
        return hide_contact_details(s["possible"]["line"]) if s.get("possible") else ""

    safe = {key: [{**s, "line": useful_line(s)} for s in match[key]] for key in ("must_have", "nice_to_have")}
    questions = _clean(generate_recruiter_questions(job_title, safe))
    if len(questions) >= 3:
        return {"source": "ai", "items": questions}
    return {"source": "resume", "items": questions_from_proof(match)}
