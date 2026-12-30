"""The candidate side, access rules, security headers and AI safety."""

import json
import sys
import threading
import time
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from modules import groq_llm  # noqa: E402

RESUME = (
    "Priya Sharma\npriya@example.com\n+1 555 123 4567\nlinkedin.com/in/priya\n"
    "Skills: Python, SQL, Pandas, NumPy, Machine Learning, Statistics\n"
)
ROLE = "Data Scientist"
JD = "Required: JS, k8s and Python\nNice to have: Docker"


@pytest.fixture
def github(monkeypatch):
    """Stand in for GitHub. Tests change `github.result`."""
    class Fake:
        result = {"status": "ok", "demonstrated_skills": ["Python"], "repos_analyzed": 3}

        async def analyze(self, *args, **kwargs):
            return {"raw_languages": {}, "raw_topics": [], **self.result}
    return Fake()


@pytest.fixture
def client(tmp_path, monkeypatch, github, new_database):
    new_database(monkeypatch, tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(main.limiter, "enabled", False)
    monkeypatch.setattr("modules.meaning.load", lambda: False)  # see test_meaning.py
    monkeypatch.setattr("modules.meaning._search", None)
    with TestClient(main.app) as c:
        monkeypatch.setattr(main.state.github_analyzer, "analyze_github_profile", github.analyze)
        yield c


def analyze(client, username="priya", role=ROLE, text=RESUME, name="priya.txt", **data):
    return client.post(
        "/analyze", files={"resume_file": (name, text if isinstance(text, bytes) else text.encode())},
        data={"target_role": role, "github_username": username, **data},
    )


def own(result):
    return {"X-Analysis-Token": result["access_token"]}


# ---------------------------------------------------------------- access
PUBLIC = {"/health", "/config", "/job-roles", "/how-it-works", "/analyze", "/demo/recruiter"}


def test_every_other_endpoint_needs_a_token(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert PUBLIC < set(paths) and len(paths) > 15
    for path, methods in paths.items():
        if path in PUBLIC:
            continue
        url = path.format(job_id=1, applicant_id=1, analysis_id=1)
        for method in methods:
            for headers in ({}, {"X-Workspace-Token": "guess", "X-Analysis-Token": "guess"}):
                assert client.request(method, url, headers=headers).status_code in (401, 404), (method, url)


def test_a_token_opens_one_check_and_nothing_else(client):
    first, second = analyze(client).json(), analyze(client).json()
    for method, path in (("GET", "/analysis/{}"), ("GET", "/export/pdf/{}"), ("DELETE", "/analysis/{}")):
        assert client.request(method, path.format(second["analysis_id"]), headers=own(first)).status_code == 404
        assert client.request(method, path.format(second["analysis_id"])).status_code == 404
    saved = client.get(f"/analysis/{first['analysis_id']}", headers=own(first)).json()
    assert saved["match"] == first["match"]


def test_a_candidate_can_delete_their_check(client):
    keep, gone = analyze(client).json(), analyze(client).json()
    assert client.delete(f"/analysis/{gone['analysis_id']}", headers=own(gone)).status_code == 200
    assert client.get(f"/analysis/{gone['analysis_id']}", headers=own(gone)).status_code == 404
    assert client.get(f"/analysis/{keep['analysis_id']}", headers=own(keep)).status_code == 200
    with main.state.db._connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM candidates").fetchone()["n"] == 1


def test_security_headers(client):
    headers = client.get("/health").headers
    assert "unsafe-inline" not in headers["content-security-policy"].split("style-src")[0]
    assert headers["x-frame-options"] == "DENY" and headers["x-content-type-options"] == "nosniff"
    assert "cdn.jsdelivr.net" in client.get("/docs").headers["content-security-policy"]


def test_other_sites_cannot_call_the_api(client):
    ask = {"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"}
    assert "access-control-allow-origin" not in client.options("/jobs", headers=ask).headers


def test_config_shows_no_secrets(client, monkeypatch):
    assert set(client.get("/config").json()) == {"version", "ai_enabled", "meaning_search", "storage"}


# ----------------------------------------------------------------- checks
def test_a_github_outage_does_not_change_the_result_and_is_reported(client, github):
    verified = analyze(client).json()
    github.result = {"status": "unavailable", "demonstrated_skills": [], "repos_analyzed": 0}
    outage = analyze(client).json()
    assert outage["match"] == verified["match"] and outage["match"]["must_met"] == 6
    assert "GitHub could not be checked" in outage["warnings"][0]
    assert verified["warnings"] == []


@pytest.mark.parametrize("username,warnings", [("", 0), ("-bad-", 1)])
def test_no_github_is_fine(client, username, warnings):
    result = analyze(client, username=username).json()
    assert result["match"]["must_met"] == 6 and len(result["warnings"]) == warnings


@pytest.mark.parametrize("name,data,message", [
    ("x.pdf", b"not a pdf", "could not find any text"), ("x.exe", b"MZ", "is not a PDF"),
])
def test_unreadable_resume_gives_a_clear_message(client, name, data, message):
    res = analyze(client, text=data, name=name)
    assert res.status_code == 422 and message in res.json()["detail"]


def test_large_files_are_refused(client, monkeypatch):
    monkeypatch.setattr("candidate_api.MAX_FILE_BYTES", 10)
    assert analyze(client).status_code == 413


def test_a_slow_check_does_not_block_other_requests(client, monkeypatch):
    read = main.state.resume_parser.read_file
    monkeypatch.setattr(main.state.resume_parser, "read_file", lambda *a: time.sleep(1.5) or read(*a))
    slow = threading.Thread(target=lambda: analyze(client))
    slow.start()
    time.sleep(0.3)
    start = time.time()
    client.get("/health")
    assert time.time() - start < 0.7
    slow.join()


def test_check_against_a_pasted_job_description(client):
    text = "Asha Verma\nasha@example.com\nPROJECTS\nBuilt a shop with Django.\nSKILLS\nDocker\nEager to learn Kubernetes"
    result = analyze(client, role="", text=text, description=f"Web Developer\n{JD}").json()
    assert result["target_role"] == "Web Developer"
    must = {s["skill"]: (s["found"], s["from_work"], s["via"]) for s in result["match"]["must_have"]}
    assert must == {"JavaScript": (False, False, ""), "Kubernetes": (False, False, ""), "Python": (True, True, "Django")}
    assert result["match"]["nice_to_have"][0]["found"]
    # "Eager to learn Kubernetes" does not put it on the resume.
    assert "Kubernetes" not in result["resume_skills"] and "Python" in result["resume_skills"]


@pytest.mark.parametrize("fields,status", [
    ({}, 400), ({"role": "Astronaut"}, 400), ({"description": "Be nice and work hard."}, 422),
])
def test_a_check_needs_a_job(client, fields, status):
    assert analyze(client, **{"role": "", **fields}).status_code == status


def test_a_job_with_only_optional_skills_still_works(client):
    result = analyze(client, role="", description="Nice to have:\nPython\nSQL").json()
    assert result["match"]["must_total"] == 2 and result["target_role"]


def test_what_to_fix_first(client, github, monkeypatch):
    github.result = {"status": "ok", "demonstrated_skills": ["JavaScript"], "repos_analyzed": 1}
    text = "Asha Verma\nSKILLS\nPython"
    fixes = [f["title"] for f in analyze(client, role="", text=text, description=JD).json()["fixes"]]
    assert fixes == ["Add JavaScript", "Missing: Kubernetes", "Show where you used Python", "Add your email address"]
    monkeypatch.setattr("modules.resume_parser.read_scan", lambda *a: RESUME)
    assert "not a scan" in analyze(client, text=b"picture", name="me.png").json()["fixes"][0]["title"]
    monkeypatch.setattr("modules.meaning.suggest", lambda lines, skills: {"Kubernetes": 0})
    worded = "Asha Verma\nasha@example.com\nPROJECTS\nRan our programs across many machines.\nBuilt a JS site in Python."
    fix = analyze(client, role="", text=worded, description=JD).json()["fixes"][0]
    assert fix["title"] == "If this is Kubernetes, say so"
    monkeypatch.setattr("modules.meaning.suggest", lambda lines, skills: {})
    perfect = "Asha Verma\nasha@example.com\nPROJECTS\nBuilt a JS site on Kubernetes in Python.\n"
    assert analyze(client, role="", text=perfect, description=JD).json()["fixes"] == []


def test_job_roles_and_how_it_works(client):
    assert ROLE in client.get("/job-roles").json()["job_roles"]
    score = client.get("/how-it-works").json()["meaning_search"]["test"]
    assert 0 < score["found"] < score["to_find"] and score["false_alarms"] > 0


# -------------------------------------------------------------------- PDF
def pdf_text(client, result):
    res = client.get(f"/export/pdf/{result['analysis_id']}", headers=own(result))
    assert res.status_code == 200 and "Resume-check-" in res.headers["content-disposition"]
    return pymupdf.open(stream=res.content, filetype="pdf")


def test_pdf_shows_the_result_and_proof(client):
    result = analyze(client, text=RESUME + "PROJECTS\nWrote <b>\u201cfast\u201d</b> & cheap reports in SQL\n").json()
    text = "".join(p.get_text() for p in pdf_text(client, result))
    assert "Your resume shows 6 of 7 must-haves" in text and "Missing: Scikit-learn" in text
    assert "Used in a job or project" in text and "<b>\u201cfast\u201d</b> & cheap reports" in text


def test_pdf_handles_unusual_names_and_long_text(client):
    long = "".join(f"\nBuilt tool number {i} with Python and SQL for a team of people in many places." for i in range(80))
    name = "Łukasz Żółć"
    result = analyze(client, text=RESUME.replace("Priya Sharma", name) + "PROJECTS" + long).json()
    document = pdf_text(client, result)
    assert name in document[0].get_text()
    for page in document:
        for block in page.get_text("blocks"):
            assert block[0] >= 40 and block[2] <= page.rect.width - 40 and block[3] <= page.rect.height


# ---------------------------------------------------------------- AI
class FakeGroq:
    """Records calls. Raises for models in `missing`, otherwise returns `reply`."""
    def __init__(self, reply, missing=()):
        self.calls, self.reply, self.missing = [], reply, missing
        self.chat = self.completions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["model"] in self.missing:
            raise RuntimeError("Error code: 404 - model_not_found")
        message = type("M", (), {"content": self.reply})
        return type("R", (), {"choices": [type("C", (), {"message": message})]})


@pytest.fixture
def fake_groq(monkeypatch):
    def install(*args, **kwargs):
        fake = FakeGroq(*args, **kwargs)
        monkeypatch.setattr(groq_llm, "_client", fake)
        monkeypatch.setattr(groq_llm, "_available", True)
        return fake
    groq_llm._cache.clear()
    groq_llm._missing_models.clear()
    yield install
    groq_llm._cache.clear()
    groq_llm._missing_models.clear()


def test_missing_model_falls_back_and_is_not_asked_again(fake_groq):
    fake = fake_groq("hello", missing=[groq_llm.MODELS[0]])
    assert groq_llm._llm_call("system", "one") == groq_llm._llm_call("system", "two") == "hello"
    assert [c["model"] for c in fake.calls] == [
        groq_llm.MODELS[0], groq_llm.MODELS[1], groq_llm.MODELS[1]]


def test_ai_never_adds_skills_to_a_resume(client, fake_groq):
    without = analyze(client).json()
    fake_groq(json.dumps({"skills": ["Scikit-learn"], "resume_tips": ["Tip"], "overall_advice": "Good"}))
    result = analyze(client).json()
    assert result["ai_feedback"]["resume_tips"] == ["Tip"]
    assert result["resume_skills"] == without["resume_skills"]
    assert result["match"] == without["match"]


def test_made_up_facts_are_dropped_from_suggested_lines(client):
    resume = "Built REST APIs in Python for 1200 users in 2024. Reduced costs."
    good = ["Designed REST APIs in Python for 1,200 users", "Reduced hosting costs", "Built [number] endpoints"]
    bad = ["Cut costs by 30%", "Built microservices in Python", "Built APIs, improving speed by [X]%",
           "Built APIs, ensuring reliability", None]
    assert groq_llm.keep_known_facts(bad + good, resume) == good
    assert groq_llm.keep_known_facts("junk", "") == []


def test_contact_details_are_not_sent_to_the_ai(client, fake_groq):
    fake = fake_groq(json.dumps({"resume_tips": ["Tip"], "overall_advice": "Good"}))
    analyze(client, text=RESUME + "+91 98765 43210\nExperience 2023 - 2026 at Acme\n")
    sent = json.dumps([c["messages"] for c in fake.calls])
    assert len(fake.calls) == 3 and "2023 - 2026" in sent
    for secret in ("priya@example.com", "555 123 4567", "98765", "linkedin.com"):
        assert secret not in sent


def test_report_says_when_ai_is_down(client, fake_groq):
    fake_groq("", missing=groq_llm.MODELS)
    assert "AI tips could not be written" in analyze(client).json()["warnings"][0]
