"""The recruiter flow: private workspaces, matching with proof, decisions and Excel export."""

import io
import json
import sys
import time
import zipfile
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import jobs_api  # noqa: E402
import main  # noqa: E402
from modules import interview, job_store  # noqa: E402
from modules.resume_match import match_resume, rank, read_lines, suggest_job  # noqa: E402
from modules.resume_parser import ResumeParser, find_skills  # noqa: E402

RESUME = """Asha Verma
asha@example.com | 98765 43210 | github.com/asha

EXPERIENCE
Developer, Acme (2023 - 2026)
• Built payment APIs in Python and
Django used by 40 shops.

SKILLS
Python, Docker, SQL
"""
SKILLS = [{"name": "Python", "must_have": True}, {"name": "Docker", "must_have": True},
          {"name": "AWS", "must_have": False}]


@pytest.fixture(scope="module")
def app(tmp_path_factory, new_database):
    patch = pytest.MonkeyPatch()
    new_database(patch, tmp_path_factory.mktemp("data"))
    patch.delenv("GROQ_API_KEY", raising=False)
    patch.setattr(main.limiter, "enabled", False)
    patch.setattr("modules.meaning.load", lambda: False)  # see test_meaning.py
    patch.setattr("modules.meaning._search", None)
    with TestClient(main.app) as c:
        yield c
    patch.undo()


class Visitor:
    """One browser with its own demo sign-in."""
    def __init__(self, app):
        self.app = app
        self.session = app.post("/demo/recruiter").json()
        self.headers = {"X-Workspace-Token": self.session["token"]}

    def call(self, method, path, **kwargs):
        return self.app.request(method, path, headers=self.headers, **kwargs)

    def new_job(self, skills=SKILLS):
        return self.call("POST", "/jobs", json={"title": "Dev", "skills": skills}).json()["id"]

    def upload(self, job, text=RESUME, name="asha.txt"):
        data = text if isinstance(text, bytes) else text.encode()
        return self.call("POST", f"/jobs/{job}/applicants", files={"resume": (name, data)})

    def applicants(self, job):
        return self.call("GET", f"/jobs/{job}").json()["applicants"]


@pytest.fixture
def visitor(app):
    return Visitor(app)


# ------------------------------------------------------------ demo sign-in
def test_sign_in_needs_no_details_and_opens_a_ranked_sample_job(visitor):
    jobs = visitor.call("GET", "/jobs").json()["jobs"]
    assert len(jobs) == 1 and jobs[0]["is_sample"] and jobs[0]["applicant_count"] == 8
    people = visitor.applicants(jobs[0]["id"])
    assert [p["name"] for p in people[:3]] == ["Ananya Rao", "Karan Mehta", "Rohit Kulkarni"]
    assert all(p["email"].endswith("@example.com") for p in people)
    assert "resume_text" not in people[0]


JOB_PATHS = [
    ("GET", ""), ("PUT", ""), ("DELETE", ""), ("GET", "/export"), ("POST", "/applicants"),
    ("POST", "/applicants/{a}/questions"), ("POST", "/applicants/{a}/confirm"), ("PATCH", "/applicants/{a}"), ("DELETE", "/applicants/{a}"), ("GET", "/applicants/{a}/resume"),
]


def body_for(method, path):
    if method == "PUT":
        return {"json": {"title": "Stolen", "skills": SKILLS}}
    if method == "PATCH":
        return {"json": {"status": "reject"}}
    if path.endswith("/confirm"):
        return {"json": {"skill": "Python", "confirmed": True}}
    return {"files": {"resume": ("a.txt", b"text")}} if method == "POST" else {}


@pytest.mark.parametrize("method,path", JOB_PATHS)
def test_visitors_cannot_reach_each_others_jobs(app, method, path):
    owner, other = Visitor(app), Visitor(app)
    job = owner.new_job()
    applicant = owner.upload(job).json()["id"]
    before = owner.call("GET", f"/jobs/{job}").json()
    url = f"/jobs/{job}" + path.format(a=applicant)
    assert other.call(method, url, **body_for(method, path)).status_code == 404
    for headers in ({}, {"X-Workspace-Token": "guess"}):
        assert app.request(method, url, headers=headers, **body_for(method, path)).status_code == 401
    # Nor through a job of their own.
    if "{a}" in path:
        mine = f"/jobs/{other.new_job()}" + path.format(a=applicant)
        assert other.call(method, mine, **body_for(method, path)).status_code == 404
    assert owner.call("GET", f"/jobs/{job}").json() == before


def test_workspaces_end_after_a_week_and_their_data_is_deleted(visitor, monkeypatch):
    store = main.state.jobs
    job = visitor.new_job()
    visitor.upload(job)
    later = time.time() + 7 * 86400 + 1
    monkeypatch.setattr(job_store.time, "time", lambda: later)
    assert visitor.call("GET", "/jobs").status_code == 401
    main.delete_old_data()
    with store._connect() as conn:
        assert [conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
                for t in ("workspaces", "jobs", "applicants")] == [0, 0, 0]


def test_delete_everything_only_deletes_your_own(app, visitor):
    other = Visitor(app)
    assert visitor.call("DELETE", "/workspace").status_code == 200
    assert visitor.call("GET", "/jobs").status_code == 401
    assert len(other.call("GET", "/jobs").json()["jobs"]) == 1


def test_candidate_uploads_are_deleted_after_a_week(app):
    db = main.state.db
    old, new = db.insert_candidate({"name": "Old"}), db.insert_candidate({"name": "New"})
    with db._connect() as conn:
        conn.execute("UPDATE candidates SET created_at = ? WHERE id = ?", (time.time() - 8 * 86400, old))
    main.delete_old_data()
    with db._connect() as conn:
        assert [r["id"] for r in conn.execute("SELECT id FROM candidates").fetchall()] == [new]


def test_limits(visitor, monkeypatch):
    job = visitor.new_job()
    monkeypatch.setattr(job_store, "MAX_APPLICANTS", 1)
    monkeypatch.setattr(job_store, "MAX_JOBS", 2)
    assert visitor.upload(job).status_code == 200
    assert visitor.upload(job, "Someone Else\nother@example.com").status_code == 409
    assert visitor.upload(job).json()["updated"] is True  # a replacement is not one more
    res = visitor.call("POST", "/jobs", json={"title": "Third", "skills": SKILLS})
    assert res.status_code == 409 and "2 jobs" in res.json()["detail"]
    monkeypatch.setattr(job_store, "MAX_STORAGE_BYTES", 0)
    assert visitor.app.post("/demo/recruiter").status_code == 503


# ------------------------------------------------------------------- jobs
def test_job_skills_are_cleaned_up(visitor):
    skills = [{"name": " golang ", "must_have": False}, {"name": "Go"}, {"name": "tally erp"}]
    job = visitor.new_job(skills)
    assert visitor.call("GET", f"/jobs/{job}").json()["job"]["skills"] == [
        {"name": "Go", "must_have": True}, {"name": "tally erp", "must_have": True}]
    for bad in ([], [{"name": "Go", "must_have": False}], [{"name": "  "}]):
        assert visitor.call("POST", "/jobs", json={"title": "X", "skills": bad}).status_code == 400


def test_changing_the_skills_checks_everyone_again(visitor):
    job = visitor.new_job([{"name": "Kubernetes"}])
    applicant = visitor.upload(job).json()["id"]
    visitor.call("PATCH", f"/jobs/{job}/applicants/{applicant}", json={"notes": "Call Monday"})
    assert visitor.applicants(job)[0]["match"]["must_met"] == 0
    changed = visitor.call("PUT", f"/jobs/{job}", json={"title": "New", "skills": SKILLS}).json()
    assert changed["job"]["title"] == "New"
    assert changed["applicants"][0]["match"]["must_met"] == 2
    assert changed["applicants"][0]["notes"] == "Call Monday"


JD = """Job Title: Data Engineer
We build shipping tools. Kafka is a big plus.
Requirements:
- Python and SQL
- Tally ERP knowledge. Airflow preferred.
Nice to have:
- Docker
- Python for scripting
"""


def test_skill_suggestions_from_a_job_description(visitor):
    result = visitor.call("POST", "/jobs/suggest-skills", json={"description": JD}).json()
    assert result["title"] == "Data Engineer"
    assert {s["name"] for s in result["skills"] if s["must_have"]} == {"Python", "SQL"}
    assert {s["name"] for s in result["skills"] if not s["must_have"]} == {"Kafka", "Airflow", "Docker"}


def test_ai_only_adds_skills_the_description_names(visitor, monkeypatch):
    monkeypatch.setattr(jobs_api, "generate_jd_skills_extraction", lambda d: {
        "required_skills": ["Tally ERP", "Mind reading", "Kafka", None], "nice_to_have": "junk"})
    skills = visitor.call("POST", "/jobs/suggest-skills", json={"description": JD}).json()["skills"]
    assert {"name": "Tally ERP", "must_have": True} in skills
    assert {"name": "Kafka", "must_have": False} in skills
    assert "Mind reading" not in {s["name"] for s in skills}


# ---------------------------------------------------------------- resumes
def test_a_resume_is_read_and_matched_with_proof(visitor):
    job = visitor.new_job()
    assert visitor.upload(job).json() == {"id": visitor.applicants(job)[0]["id"], "name": "Asha Verma", "updated": False}
    person = visitor.applicants(job)[0]
    assert (person["email"], person["phone"], person["status"]) == ("asha@example.com", "98765 43210", "new")
    python, docker = person["match"]["must_have"]
    assert python["from_work"] and python["line"] == "Built payment APIs in Python and Django used by 40 shops."
    assert docker["found"] and not docker["from_work"]
    text = visitor.call("GET", f"/jobs/{job}/applicants/{person['id']}/resume").json()["text"]
    assert text.startswith("Asha Verma")


def test_a_job_title_is_not_an_education(app):
    text = "Asha Verma\nEXPERIENCE\nSoftware Engineering Intern, Acme\nEDUCATION\nB.Tech in IT, Example College"
    assert main.state.resume_parser.extract_personal_info(text)["education"] == "B.Tech in IT, Example College"


def test_many_uploads_at_once_respect_the_limit_and_do_not_duplicate(visitor, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    monkeypatch.setattr(job_store, "MAX_APPLICANTS", 3)
    store, together = main.state.jobs, Barrier(8)

    def add(job, i):
        info = {"name": f"Person {i % 4}", "email": f"p{i % 4}@example.com"}
        together.wait()
        try:
            store.save_applicant(job, info, "a.txt", f"resume {i}", match_resume("", SKILLS))
        except job_store.LimitReached:
            pass

    with ThreadPoolExecutor(8) as pool:
        for job in [visitor.new_job() for _ in range(8)]:
            list(pool.map(add, [job] * 8, range(8)))
            names = [a["name"] for a in store.list_applicants(job)]
            assert len(names) == len(set(names)) == 3


def test_hidden_null_characters_are_dropped(visitor):
    job = visitor.new_job()
    assert visitor.upload(job, RESUME.replace("Asha", "Asha\x00")).status_code == 200
    assert visitor.applicants(job)[0]["name"] == "Asha Verma"


def test_applicants_read_from_a_scan_are_marked(visitor, monkeypatch):
    job = visitor.new_job()
    monkeypatch.setattr("modules.resume_parser.read_scan", lambda data, kind: RESUME)
    assert visitor.upload(job, b"picture", "photo.jpg").status_code == 200
    assert visitor.applicants(job)[0]["scanned"] is True
    visitor.upload(job)  # the same person sends the real file
    assert [p["scanned"] for p in visitor.applicants(job)] == [False]


def test_decisions_survive_a_newer_resume(visitor):
    job = visitor.new_job()
    first = visitor.upload(job).json()["id"]
    url = f"/jobs/{job}/applicants/{first}"
    assert visitor.call("PATCH", url, json={"status": "shortlist"}).json() == {"status": "shortlist"}
    assert visitor.call("PATCH", url, json={"status": "hired"}).status_code == 422
    assert visitor.call("PATCH", url, json={}).status_code == 400
    again = visitor.upload(job, RESUME.replace("Docker", "Docker, AWS"), "asha-v2.txt").json()
    assert again["id"] == first and again["updated"]
    person, = visitor.applicants(job)
    assert person["status"] == "shortlist" and person["match"]["nice_met"] == 1
    # A shared email address alone does not merge two people.
    visitor.upload(job, RESUME.replace("Asha Verma", "Bina Verma"))
    assert len(visitor.applicants(job)) == 2
    assert visitor.call("DELETE", url).status_code == 200
    assert [p["name"] for p in visitor.applicants(job)] == ["Bina Verma"]


@pytest.mark.parametrize("name,data", [
    ("scan.pdf", b"%PDF-1.4 broken"), ("photo.png", b"\x89PNG"), ("empty.txt", b""), ("fake.docx", b"zip?"),
    ("tool.exe", b"MZ"),
])
def test_unreadable_files_get_a_clear_message(visitor, name, data):
    job = visitor.new_job()
    res = visitor.upload(job, data, name)
    assert res.status_code == 422
    assert ("could not find any text" in res.json()["detail"]) == (name != "tool.exe")
    assert visitor.applicants(job) == []


def test_word_files_with_tables(monkeypatch):
    from docx import Document
    doc = Document()
    doc.add_paragraph("Asha Verma")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Skills", "Python, Docker"
    doc.add_paragraph("Last line")
    buffer = io.BytesIO()
    doc.save(buffer)
    parser = ResumeParser()
    assert parser.read_text(buffer.getvalue(), "a.docx").split("\n") == [
        "Asha Verma", "Skills", "Python, Docker", "Last line"]
    # A small file that unpacks to something huge is refused.
    monkeypatch.setattr("modules.resume_parser.MAX_UNPACKED_DOCX", 10)
    assert zipfile.is_zipfile(buffer)
    with pytest.raises(ValueError):
        parser.read_text(buffer.getvalue(), "a.docx")


# --------------------------------------------------------------- matching
def found(text, *skills):
    result = match_resume(text, [{"name": s, "must_have": True} for s in skills])["must_have"]
    return {s["skill"]: (s["found"], s["from_work"], s["via"]) for s in result}


def test_related_skills_count_and_say_so(app):
    text = "PROJECTS\nBuilt a shop with Django and MySQL.\nSKILLS\nSQL"
    assert found(text, "Python", "SQL", "Java") == {
        "Python": (True, True, "Django"), "SQL": (True, True, "MySQL"), "Java": (False, False, "")}


def test_things_that_are_not_proof(app):
    text = "github.com/asha\nasha@python.org\nSUMMARY\nEager to learn Docker.\nNo experience with AWS."
    assert not any(f for f, _, _ in found(text, "Git", "Python", "Docker", "AWS").values())


def test_skills_we_do_not_know_can_be_matched(app):
    assert found("EXPERIENCE\nKept the books in Tally ERP for two years.", "tally erp")["tally erp"][:2] == (True, True)


def test_lines_from_work_and_from_lists(app):
    text = ("Work Experience (2020 - 2024)\nTools: Git, Jira, Figma\nLed a team that shipped with Kafka\n"
            "Technical Skills:\nKafka, Redis\n")
    assert read_lines(text) == [
        ("Tools: Git, Jira, Figma", False), ("Led a team that shipped with Kafka", True), ("Kafka, Redis", False)]


def test_long_lines_are_shortened_around_the_skill(app):
    line = match_resume("word " * 200 + "Python " + "word " * 200, SKILLS)["must_have"][0]["line"]
    assert "Python" in line and len(line) < 230 and line.startswith("…") and line.endswith("…")


def test_ranking_prefers_real_work_over_keyword_lists_and_shares_ties():
    def person(name, *numbers):
        return {"name": name, "match": dict(zip(("must_met", "must_from_work", "nice_met"), numbers))}
    ordered = rank([person("Lists", 5, 0, 4), person("Works", 5, 3, 1), person("B", 4, 4, 4), person("A", 4, 4, 4)])
    assert [(p["name"], p["rank"]) for p in ordered] == [("Works", 1), ("Lists", 2), ("A", 3), ("B", 3)]


def test_suggest_job_without_a_title(app):
    assert suggest_job("We need someone who knows Python really well.", find_skills) == {
        "title": "", "skills": [{"name": "Python", "must_have": True}]}


# ----------------------------------------------------- reworded skills
def test_confirming_a_suggestion_moves_a_person_up(visitor, monkeypatch):
    line = "Moved our programs onto machines in the cloud."
    monkeypatch.setattr("modules.meaning.suggest", lambda lines, skills: {
        "Docker": lines.index(line)} if "Docker" in skills and line in lines else {})
    job = visitor.new_job()
    visitor.upload(job, "First Person\nf@example.com\nPROJECTS\nWrote Python and AWS tools.")
    second = f"Second Person\ns@example.com\nPROJECTS\nWrote Python tools.\n{line}"
    person = visitor.upload(job, second).json()["id"]
    names = [p["name"] for p in visitor.applicants(job)]
    assert names == ["First Person", "Second Person"]
    url = f"/jobs/{job}/applicants/{person}"
    visitor.call("PATCH", url, json={"status": "shortlist"})
    asked = visitor.call("POST", f"{url}/questions").json()["items"]
    assert any(line in q["question"] and "Docker" in q["question"] for q in asked)

    result = visitor.call("POST", f"{url}/confirm", json={"skill": "Docker", "confirmed": True}).json()
    assert [(p["name"], p["match"]["must_met"]) for p in result["applicants"]] == [("Second Person", 2), ("First Person", 1)]
    # It stays after the skills change, or a newer resume with the same line arrives.
    visitor.call("PUT", f"/jobs/{job}", json={"title": "Dev", "skills": SKILLS + [{"name": "Go"}]})
    visitor.upload(job, second + "\nMore text.")
    assert visitor.applicants(job)[0]["name"] == "Second Person"
    sheet = openpyxl.load_workbook(io.BytesIO(visitor.call("GET", f"/jobs/{job}/export").content))["Proof"]
    assert "Confirmed by you, worded differently" in {r[3].value for r in sheet.iter_rows()}
    visitor.call("POST", f"{url}/confirm", json={"skill": "Docker", "confirmed": False})
    assert visitor.applicants(job)[0]["name"] == "First Person"
    assert visitor.call("POST", f"{url}/confirm", json={"skill": "AWS", "confirmed": True}).status_code == 404


# ---------------------------------------------------- interview questions
def shortlisted(visitor, job):
    person = visitor.upload(job).json()["id"]
    url = f"/jobs/{job}/applicants/{person}"
    visitor.call("PATCH", url, json={"status": "shortlist"})
    return url


def test_questions_come_from_the_resume_when_there_is_no_ai(visitor):
    job = visitor.new_job()
    url = shortlisted(visitor, job)
    result = visitor.call("POST", f"{url}/questions").json()
    assert result["source"] == "resume"
    assert [q["skill"] for q in result["items"]] == ["Python", "Docker"]
    assert "Built payment APIs in Python and Django" in result["items"][0]["question"]
    assert visitor.applicants(job)[0]["questions"] == result
    # A new resume or a new skill list makes them out of date.
    visitor.upload(job, RESUME.replace("Docker", "Docker, AWS"))
    assert visitor.applicants(job)[0]["questions"] is None
    visitor.call("POST", f"{url}/questions")
    visitor.call("PUT", f"/jobs/{job}", json={"title": "Dev", "skills": SKILLS})
    assert visitor.applicants(job)[0]["questions"] is None


def test_questions_are_only_for_the_shortlist(visitor):
    job = visitor.new_job()
    person = visitor.upload(job).json()["id"]
    res = visitor.call("POST", f"/jobs/{job}/applicants/{person}/questions")
    assert res.status_code == 409 and "Shortlist" in res.json()["detail"]


def test_missing_skills_are_asked_about(app):
    skills = [{"name": "Kubernetes", "must_have": True}, {"name": "Python", "must_have": True}]
    questions = interview.questions_from_proof(match_resume(RESUME, skills))
    assert [q["skill"] for q in questions] == ["Python", "Kubernetes"]
    assert "not on your resume" in questions[1]["question"]


def test_ai_questions_are_checked_and_contact_details_removed(visitor, monkeypatch):
    seen = {}

    def ai(title, match):
        seen.update(title=title, text=json.dumps(match))
        return [{"skill": "Python", "question": f"Q{i}", "listen_for": 5} for i in range(12)] + ["junk", {"question": ""}]
    monkeypatch.setattr(interview, "generate_recruiter_questions", ai)
    job = visitor.new_job()
    text = RESUME.replace("used by 40 shops", "for 40 shops, call 98765 43210 or boss@example.com")
    person = visitor.upload(job, text).json()["id"]
    url = f"/jobs/{job}/applicants/{person}"
    visitor.call("PATCH", url, json={"status": "shortlist"})
    result = visitor.call("POST", f"{url}/questions").json()
    assert result["source"] == "ai" and len(result["items"]) == interview.MAX_QUESTIONS
    assert result["items"][0] == {"skill": "Python", "question": "Q0", "listen_for": ""}
    assert "40 shops" in seen["text"]
    assert not any(secret in seen["text"] for secret in ("98765", "boss@", "Asha"))
    assert "Python, Docker, SQL" not in seen["text"]  # a bare list leads to vague questions
    # Too few usable questions: fall back to the resume.
    monkeypatch.setattr(interview, "generate_recruiter_questions", lambda *a: [{"question": "Only one"}])
    assert visitor.call("POST", f"{url}/questions").json()["source"] == "resume"


def test_databases_from_version_1_get_the_new_column(tmp_path):
    from modules.database import Database
    db = Database(str(tmp_path / "v1.db"))
    job_store.JobStore(db)
    with db._connect() as conn:
        conn.execute("ALTER TABLE applicants DROP COLUMN questions")
    job_store.JobStore(db)
    with db._connect() as conn:
        assert "questions" in {c["name"] for c in conn.execute("PRAGMA table_info(applicants)").fetchall()}


# ----------------------------------------------------------------- export
def test_excel_export(visitor):
    job = visitor.new_job()
    person = visitor.upload(job).json()["id"]
    visitor.upload(job, "Zed Other\nzed@example.com\nSKILLS\nExcel")
    visitor.call("PATCH", f"/jobs/{job}/applicants/{person}",
                 json={"status": "shortlist", "notes": '=HYPERLINK("http://x")\x07'})

    def rows(only):
        res = visitor.call("GET", f"/jobs/{job}/export?only={only}")
        assert res.status_code == 200 and f"Dev-{only}.xlsx" in res.headers["content-disposition"]
        return openpyxl.load_workbook(io.BytesIO(res.content))
    book = rows("shortlist")
    header, row = book["Applicants"].iter_rows()
    values = dict(zip((c.value for c in header), row))
    assert values["Name"].value == "Asha Verma" and values["Decision"].value == "Shortlist"
    assert values["Must-haves met"].value == "2 of 2"
    # Notes and names are text, never formulas.
    assert values["Notes"].data_type == "s" and values["Notes"].value == '=HYPERLINK("http://x")'
    assert any("Built payment APIs" in str(r[4].value) for r in book["Proof"].iter_rows())
    assert rows("all")["Applicants"].max_row == 3
    assert "Interview questions" not in book.sheetnames
    visitor.call("POST", f"/jobs/{job}/applicants/{person}/questions")
    assert rows("shortlist")["Interview questions"].max_row == 3


def test_sample_people_are_made_up():
    sample = json.loads((BACKEND_DIR / "data" / "sample_job.json").read_text(encoding="utf-8"))
    assert all("@example.com" in r["text"] for r in sample["resumes"])
