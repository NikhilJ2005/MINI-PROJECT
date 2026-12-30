"""
Matches resumes against a job's skills and shows the resume line behind each match.

The result comes from plain text matching, so it is fast and gives the same answer
every time. A recruiter can check every result, because each skill comes with the line
it was found in. For skills that are not found, modules/meaning.py may suggest a line
that describes one in other words. Suggestions don't count until a person confirms them.
"""

import re
from typing import Dict, List, Optional, Tuple

from modules import meaning
from modules.resume_parser import (
    _term_pattern, get_compiled_patterns, get_flat_skills, get_skill_aliases,
)

MAX_EVIDENCE_LENGTH = 220

# Using one of these is proof of the skill on the left: nobody writes Django
# without Python. Only clear-cut cases belong here.
IMPLIED_BY = {
    "SQL": ["MySQL", "PostgreSQL", "SQLite", "SQL Server", "MariaDB"],
    "Python": ["Django", "Flask", "FastAPI", "Pandas", "NumPy", "Scikit-learn", "PyTorch", "PyTest"],
    "JavaScript": ["TypeScript", "React", "Node.js", "Next.js", "Vue", "Angular", "Express", "jQuery"],
    "Java": ["Spring Boot"],
    "CSS": ["Tailwind CSS", "Bootstrap", "SASS"],
    "PHP": ["Laravel"],
    "Ruby": ["Ruby on Rails"],
    "Dart": ["Flutter"],
    "Git": ["GitHub", "GitLab", "Bitbucket", "GitHub Actions", "GitLab CI"],
    "CI/CD": ["GitHub Actions", "GitLab CI", "Jenkins", "CircleCI", "Travis CI"],
    "Machine Learning": ["Scikit-learn", "TensorFlow", "PyTorch", "Keras", "XGBoost"],
}

# Resume headings, by what a skill mentioned under them tells us.
_WORK_HEADINGS = (
    "experience", "employment", "work history", "internship", "project", "professional background",
)
_OTHER_HEADINGS = (
    "skill", "technologies", "tools", "education", "academic", "certification", "certificate", "course",
    "summary", "objective", "profile", "about", "interest", "hobbies", "language", "achievement",
    "award", "publication", "reference", "contact", "strength", "declaration",
)
# Links and emails say nothing about skills: github.com/priya is not proof of Git.
_LINK = re.compile(
    r"\S+@\S+|(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|in|io|org|net|dev|app|me|co)/\S*", re.IGNORECASE)
_CARRIES_ON = re.compile(r"(?:[,&]|\b(?:and|or|with|using|in|for|to|of|the|a|an|by|on|from|via))$", re.IGNORECASE)
_BULLET = re.compile(r"^[\s•●▪◦‣∙·○■□➢➤*–\-]+")
_NOT_YET = re.compile(
    r"\b(?:no|without|lack(?:s|ing)?)\s+(?:\w+\s+){0,2}(?:experience|knowledge|exposure)\b"
    r"|\b(?:want|wants|eager|keen|hope|hoping|looking|plan|plans|planning|willing)\s+to\s+learn\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
#  Skill names
# ---------------------------------------------------------------------------
def canonical_skill(name: str) -> str:
    """'golang' -> 'Go', 'python' -> 'Python'. Skills we don't know stay as typed."""
    name = " ".join(name.split())
    key = name.lower()
    for skill in get_flat_skills():
        if skill.lower() == key:
            return skill
    for alias, skill in get_skill_aliases().items():
        if alias.lower() == key:
            return skill
    return name


def _own_patterns(skill: str) -> List["re.Pattern"]:
    """Patterns for a skill and its other spellings. Works for skills we don't know, too."""
    compiled = get_compiled_patterns()
    patterns = [compiled.get(skill) or _term_pattern(skill)]
    for alias, canonical in get_skill_aliases().items():
        if canonical == skill:
            patterns.append(compiled.get(f"__alias__{alias}") or _term_pattern(alias))
    return patterns


# ---------------------------------------------------------------------------
#  Reading a resume into lines
# ---------------------------------------------------------------------------
def _heading_kind(line: str) -> Optional[str]:
    """'work', 'other', or None when the line is not a heading."""
    text = re.sub(r"\(.*?\)", "", line).strip(" :-–|_=#*").lower()
    if not text or len(text.split()) > 5 or re.search(r"[.,;:@\d]|\b(?:with|using|in)\b", text):
        return None
    if any(re.search(rf"\b{word}", text) for word in _OTHER_HEADINGS):
        return "other"
    if any(re.search(rf"\b{word}s?\b", text) for word in _WORK_HEADINGS):
        return "work"
    return None


def _is_list(line: str) -> bool:
    """True for 'Python, Django, SQL, Docker' and 'Tools: Git | Jira | Figma'."""
    parts = [p.strip() for p in re.split(r"[,|/•·;]", line.split(":", 1)[-1]) if p.strip()]
    return len(parts) >= 3 and sum(len(p.split()) for p in parts) / len(parts) <= 2


def _is_skill_line(line: str) -> bool:
    """True for a list, or a labelled line such as 'Skills: Python'."""
    label, colon, _ = line.partition(":")
    return _is_list(line) or bool(colon and _heading_kind(label) == "other")


def read_lines(text: str) -> List[Tuple[str, bool]]:
    """
    Split a resume into (line, from_work) pairs.

    PDFs break sentences across lines, so a line that carries on the previous one
    is joined back to it. `from_work` is True for lines about a job or a project.
    """
    lines: List[List] = []
    in_work, can_join = False, False
    for raw in text.splitlines():
        stripped = raw.strip()
        line = _BULLET.sub("", stripped).strip()
        if not line:
            can_join = False
            continue
        kind = _heading_kind(line)
        if kind:
            in_work, can_join = kind == "work", False
            continue
        is_bullet = stripped != line
        if can_join and not is_bullet and (line[0].islower() or _CARRIES_ON.search(lines[-1][0])):
            lines[-1][0] += f" {line}"
        else:
            lines.append([line, in_work])
        can_join = not line.endswith((".", ":", "!", "?"))
    return [(line, work and not _is_skill_line(line)) for line, work in lines]


def _shorten(line: str, start: int, end: int) -> str:
    """Trim a long line to the part around the match."""
    if len(line) <= MAX_EVIDENCE_LENGTH:
        return line
    left = max(0, min(start - MAX_EVIDENCE_LENGTH // 3, len(line) - MAX_EVIDENCE_LENGTH))
    right = max(end, left + MAX_EVIDENCE_LENGTH)
    if left:
        left = line.find(" ", left) + 1 if line.find(" ", left) < start else left
    if right < len(line):
        right = line.rfind(" ", end, right) if line.rfind(" ", end, right) > end else right
    return ("…" if left else "") + line[left:right].strip() + ("…" if right < len(line) else "")


# ---------------------------------------------------------------------------
#  Matching
# ---------------------------------------------------------------------------
def _best_line(lines, patterns) -> Optional[Dict]:
    """The strongest line for these patterns: work or project lines first, then any other."""
    fallback = None
    for line, from_work in lines:
        searchable = _LINK.sub(lambda m: " " * len(m.group()), line)
        match = next((m for m in (p.search(searchable) for p in patterns) if m), None)
        if not match or _NOT_YET.search(line):
            continue
        found = {"line": _shorten(line, *match.span()), "from_work": from_work}
        if from_work:
            return found
        fallback = fallback or found
    return fallback


def match_skill(lines, skill: str) -> Dict:
    """
    Look for one skill. Returns {skill, found, from_work, line, via}.

    `via` names the related skill that proved it, such as Django for Python.
    """
    best, via = _best_line(lines, _own_patterns(skill)), ""
    if not (best and best["from_work"]):
        # PostgreSQL in a job beats "SQL" in a list.
        for related in IMPLIED_BY.get(skill, []):
            hit = _best_line(lines, _own_patterns(related))
            if hit and (not best or (hit["from_work"] and not best["from_work"])):
                best, via = hit, related
    return {
        "skill": skill, "found": bool(best), "via": via,
        "from_work": bool(best and best["from_work"]), "line": best["line"] if best else "",
        "possible": None, "confirmed": False,
    }


def _add_suggestions(lines, results: List[Dict]) -> None:
    """For skills that were not found, look for a line that describes them in other words."""
    missing = {s["skill"]: s for s in results if not s["found"]}
    sentences = [
        (line, from_work) for line, from_work in lines
        if len(line.split()) >= 4 and not _is_skill_line(line) and not _NOT_YET.search(line)
    ]
    for skill, number in meaning.suggest([line for line, _ in sentences], list(missing)).items():
        line, from_work = sentences[number]
        missing[skill]["possible"] = {"line": _shorten(line, 0, 0), "from_work": from_work}


def _totals(must: List[Dict], nice: List[Dict]) -> Dict:
    return {
        "must_have": must, "nice_to_have": nice,
        "must_met": sum(s["found"] for s in must), "must_total": len(must),
        "nice_met": sum(s["found"] for s in nice), "nice_total": len(nice),
        "must_from_work": sum(s["from_work"] for s in must),
        "missing": [s["skill"] for s in must if not s["found"]],
    }


def confirm(match: Dict, skill: str, confirmed: bool) -> Optional[Dict]:
    """The match with a suggestion counted, or no longer counted. None if there is no such suggestion."""
    changed = False

    def update(s: Dict) -> Dict:
        nonlocal changed
        if s["skill"] != skill or not s.get("possible"):
            return s
        changed = True
        counted = s["possible"] if confirmed else {"line": "", "from_work": False}
        return {**s, **counted, "found": confirmed, "confirmed": confirmed}

    result = _totals([update(s) for s in match["must_have"]], [update(s) for s in match["nice_to_have"]])
    return result if changed else None


def keep_confirmed(old: Dict, new: Dict) -> Dict:
    """Carry the recruiter's confirmations over to a new match, where the same line is still suggested."""
    current = {s["skill"]: s.get("possible") for s in new["must_have"] + new["nice_to_have"]}
    for s in old["must_have"] + old["nice_to_have"]:
        if s.get("confirmed") and current.get(s["skill"]) == s["possible"]:
            new = confirm(new, s["skill"], True)
    return new


def match_resume(text: str, skills: List[Dict]) -> Dict:
    """Check a resume against a job's skills: [{"name": "Python", "must_have": True}, ...]."""
    lines = read_lines(text)
    must, nice = [], []
    for skill in skills:
        (must if skill["must_have"] else nice).append(match_skill(lines, skill["name"]))
    _add_suggestions(lines, must + nice)
    return _totals(must, nice)


def rank(applicants: List[Dict]) -> List[Dict]:
    """
    Order applicants and give each a rank. People with equal results share a rank.

    Must-haves met decide first. Then comes how many of those show up in a job or a
    project, so that pasting keywords into a skills list doesn't beat real work.
    Nice-to-haves decide the rest.
    """
    def key(applicant):
        m = applicant["match"]
        return (-m["must_met"], -m["must_from_work"], -m["nice_met"])

    ordered = sorted(applicants, key=lambda a: (key(a), a["name"].lower()))
    for i, applicant in enumerate(ordered):
        same = i > 0 and key(ordered[i - 1]) == key(applicant)
        applicant["rank"] = ordered[i - 1]["rank"] if same else i + 1
    return ordered


# ---------------------------------------------------------------------------
#  Job descriptions
# ---------------------------------------------------------------------------
_NICE_WORDS = re.compile(
    r"\b(?:nice[ -]to[ -]haves?|good[ -]to[ -]have|preferred|preferably|bonus|optional|desirable|advantage"
    r"|(?:is|are|would be|as) an? (?:big |huge |added |definite )?plus|a plus|pluses)\b", re.IGNORECASE)
_MUST_WORDS = re.compile(
    r"\b(?:required|must[ -]haves?|must|essential|requirements?|mandatory|you have|we need"
    r"|qualifications|responsibilities|what you.ll do)\b", re.IGNORECASE)


def suggest_job(description: str, find_skills) -> Dict:
    """
    Suggest a title and a skill list from a job description.

    A heading such as "Nice to have:" covers the lines after it. Inside a sentence,
    as in "AWS is a plus", it only covers that sentence.
    """
    must, nice, section_nice, title = [], [], False, None
    for raw in description.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        if title is None:
            candidate = re.sub(r"^(?:job title|position|role|title|hiring|we are hiring)\s*[:\-–]\s*", "",
                               line, flags=re.IGNORECASE).strip()
            title = candidate if len(candidate) <= 70 and not candidate.endswith((".", ":")) else ""
        head, colon, rest = line.partition(":")
        is_heading = len(head.split()) <= 6 and (bool(colon) or len(line.split()) <= 4)
        if is_heading and _NICE_WORDS.search(head):
            section_nice, line = True, rest
        elif is_heading and _MUST_WORDS.search(head):
            section_nice, line = False, rest
        for sentence in re.split(r"(?<=[.;!?])\s+", line):
            is_nice = section_nice or bool(_NICE_WORDS.search(sentence))
            (nice if is_nice else must).extend(sorted(find_skills(sentence)))
    must = list(dict.fromkeys(must))
    nice = [s for s in dict.fromkeys(nice) if s not in must]
    return {
        "title": title or "",
        "skills": [{"name": s, "must_have": True} for s in must]
        + [{"name": s, "must_have": False} for s in nice],
    }
