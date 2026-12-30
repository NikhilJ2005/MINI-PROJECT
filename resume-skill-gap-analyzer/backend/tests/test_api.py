"""API tests: access rules, analysis flow, exports and custom roles."""

import json
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from modules import code_quality_analyzer, groq_llm  # noqa: E402

RESUME = (
    "Priya Sharma\npriya@example.com\n+1 555 123 4567\nlinkedin.com/in/priya\n"
    "Skills: Python, SQL, Pandas, NumPy, Machine Learning, Statistics\n"
)
PASSWORD = "correct horse"
ROLE = "Data Scientist"


@pytest.fixture
def github(monkeypatch):
    """Stand in for GitHub. Tests change `github.result`."""
    class Fake:
        result = {"status": "ok", "demonstrated_skills": ["Python"], "repos_analyzed": 3, "error": ""}

        async def analyze(self, *args, **kwargs):
            return dict(self.result)
    return Fake()


@pytest.fixture
def client(tmp_path, monkeypatch, github, new_database):
    new_database(monkeypatch, tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(main, "RECRUITER_PASSWORD", PASSWORD)
    monkeypatch.setattr(main.limiter, "enabled", False)
    with TestClient(main.app) as c:
        monkeypatch.setattr(main.state.github_analyzer, "analyze_github_profile", github.analyze)
        yield c


@pytest.fixture
def recruiter(client):
    token = client.post("/login", json={"password": PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def analyze(client, headers=None, username="priya", role=ROLE, text=RESUME, **data):
    return client.post(
        "/analyze", headers=headers or {},
        files={"resume_file": ("priya.txt", text.encode())},
        data={"target_role": role, "github_username": username, **data},
    )


# ---------------------------------------------------------------- access
RECRUITER_ENDPOINTS = [
    ("GET", "/candidates"), ("GET", "/candidates/1"), ("DELETE", "/candidates/1"),
    ("GET", "/dashboard"), ("GET", "/analysis-history"), ("GET", f"/rankings/{ROLE}"),
    ("GET", "/batch/1"), ("GET", "/export/batch-csv/1"), ("GET", "/export/candidates-csv"),
    ("POST", "/compare"), ("POST", "/analyze-batch"), ("POST", "/analyze-code-files"),
    ("POST", "/code-challenge/submit"), ("POST", "/model-retrain"), ("GET", "/session"),
    ("GET", "/model-metrics"), ("GET", "/dataset-status"), ("POST", "/parse-job-description"),
]
PUBLIC_ENDPOINTS = {
    "/health", "/api/health", "/api/info", "/config", "/login", "/job-roles", "/skills-master",
    "/analyze", "/analyze-text", "/how-it-works", "/code-challenge",
    "/challenge/problems", "/challenge/problem/{problem_id}", "/challenge/submit",
    "/demo/recruiter", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/{full_path:path}",
}


@pytest.mark.parametrize("method,path", RECRUITER_ENDPOINTS)
@pytest.mark.parametrize("auth", [None, "Bearer nonsense", "Bearer a.b"])
def test_recruiter_endpoints_need_sign_in(client, method, path, auth):
    headers = {"Authorization": auth} if auth else {}
    assert client.request(method, path, headers=headers).status_code == 401


def test_every_endpoint_is_public_on_purpose_or_protected(client):
    """A new endpoint must be added to one of the lists above."""
    protected = {"/analysis/{analysis_id}", "/export/pdf/{analysis_id}"}
    recruiter_paths = {
        "/candidates/{candidate_id}", "/rankings/{target_role}", "/batch/{batch_id}",
        "/export/batch-csv/{batch_id}",
    } | {p for _, p in RECRUITER_ENDPOINTS}
    paths = {r.path for r in main.app.routes if hasattr(r, "methods")}
    workspace_paths = {p for p in paths if p == "/workspace" or p.startswith("/jobs")}  # see test_jobs.py
    assert paths - PUBLIC_ENDPOINTS - protected - recruiter_paths - workspace_paths == set()
    for path in workspace_paths:
        method = next(iter(next(r for r in main.app.routes if r.path == path).methods))
        url = path.format(job_id=1, applicant_id=1)
        assert client.request(method, url).status_code == 401, path


def test_login(client):
    assert client.post("/login", json={"password": "wrong"}).status_code == 401
    token = client.post("/login", json={"password": PASSWORD}).json()["token"]
    assert client.get("/session", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_locked_when_no_password_is_set(client, recruiter, monkeypatch):
    monkeypatch.setattr(main.state, "auth", main.AuthService("secret", ""))
    assert client.get("/config").json()["recruiter_login_enabled"] is False
    assert client.post("/login", json={"password": ""}).status_code == 503
    assert client.get("/candidates", headers=recruiter).status_code == 401


def test_tokens_expire_and_stop_working_after_a_password_change():
    auth = main.AuthService("secret", "one")
    assert auth.is_recruiter(auth.issue_recruiter_token())
    assert not auth.is_recruiter(auth.issue_recruiter_token(now=time.time() - 13 * 3600))
    assert not main.AuthService("secret", "two").is_recruiter(auth.issue_recruiter_token())


def test_candidate_can_only_open_their_own_analysis(client):
    first, second = analyze(client).json(), analyze(client).json()
    own = {"X-Analysis-Token": first["access_token"]}
    for path in ("/analysis/{}", "/export/pdf/{}"):
        assert client.get(path.format(first["analysis_id"]), headers=own).status_code == 200
        assert client.get(path.format(second["analysis_id"]), headers=own).status_code == 404
        assert client.get(path.format(first["analysis_id"])).status_code == 404


def test_hiring_notes_are_never_sent_to_candidates(client, recruiter):
    result = analyze(client).json()
    with main.state.db._connect() as conn:
        report = {**result, "ai_candidate_summary": {"hiring_recommendation": "Pass"}}
        conn.execute("UPDATE analyses SET report_json = ?", (json.dumps(report),))
    url = f"/analysis/{result['analysis_id']}"
    own = {"X-Analysis-Token": result["access_token"]}
    assert "ai_candidate_summary" not in client.get(url, headers=own).json()
    assert "ai_candidate_summary" in client.get(url, headers=recruiter).json()


def test_code_runner_is_off_by_default(client):
    body = {"problem_id": "valid_parentheses", "language": "python", "code": "x = 1"}
    assert client.post("/challenge/submit", json=body).status_code == 403


# ---------------------------------------------------------------- analysis
def test_a_github_outage_does_not_change_the_score_and_is_reported(client, github):
    verified = analyze(client).json()
    github.result = {"status": "unavailable", "demonstrated_skills": [], "error": "rate limit"}
    outage = analyze(client).json()
    summary = outage["executive_summary"]
    assert summary["score_basis"] == "resume_only"
    assert summary["match_score"] == verified["executive_summary"]["match_score"] == 85.7  # Scikit-learn is missing
    assert "GitHub could not be checked" in outage["warnings"][0]
    assert verified["warnings"] == []


def test_leaving_out_github_does_not_lower_the_score(client, github):
    github.result = {"status": "not_provided", "demonstrated_skills": [], "error": ""}
    result = analyze(client, username="").json()
    assert result["executive_summary"]["match_score"] == 85.7
    assert result["executive_summary"]["score_basis"] == "resume_only"
    assert result["warnings"] == []


def test_unreadable_resume_gives_a_clear_message(client):
    res = client.post("/analyze", files={"resume_file": ("x.pdf", b"not a pdf")},
                      data={"target_role": ROLE})
    assert res.status_code == 422
    assert "could not find any text" in res.json()["detail"]


def test_slow_analysis_does_not_block_other_requests(client, monkeypatch):
    parse = main.state.resume_parser.parse
    monkeypatch.setattr(main.state.resume_parser, "parse",
                        lambda *a: time.sleep(1.5) or parse(*a))
    slow = threading.Thread(target=lambda: analyze(client))
    slow.start()
    time.sleep(0.3)
    start = time.time()
    client.get("/health")
    assert time.time() - start < 0.7
    slow.join()


def test_same_person_is_ranked_once_using_the_latest_analysis(client, recruiter):
    analyze(client)
    latest = analyze(client).json()
    analyze(client, text=RESUME.replace("priya@example.com", "other@example.com"))
    rows = client.get(f"/rankings/{ROLE}", headers=recruiter).json()["rankings"]
    assert sorted(r["email"] for r in rows) == ["other@example.com", "priya@example.com"]
    priya = next(r for r in rows if r["email"].startswith("priya"))
    assert priya["analysis_id"] == latest["analysis_id"]


def test_candidate_list_leaves_out_resume_text(client, recruiter):
    analyze(client)
    assert "resume_text" not in client.get("/candidates", headers=recruiter).json()["candidates"][0]


def test_resume_only_scores_are_labelled_for_recruiters(client, recruiter, github):
    import pymupdf
    github.result = {"status": "unavailable", "demonstrated_skills": [], "error": "rate limit"}
    batch = client.post("/analyze-batch", headers=recruiter, data={"target_role": ROLE},
                        files=[("resume_files", ("a.txt", (RESUME + "github.com/priya\n").encode()))]).json()
    row = batch["rankings"][0]
    ranked = client.get(f"/rankings/{ROLE}", headers=recruiter).json()["rankings"][0]
    assert row["score_basis"] == ranked["score_basis"] == "resume_only"
    csv = client.get(f"/export/batch-csv/{batch['batch_id']}", headers=recruiter).text
    assert csv.strip().endswith("Resume only")
    pdf = client.get(f"/export/pdf/{row['analysis_id']}", headers=recruiter).content
    assert "GitHub could not be checked" in pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()


# ---------------------------------------------------------------- exports
def test_exports_contain_real_values(client, recruiter):
    batch = client.post(
        "/analyze-batch", headers=recruiter, data={"target_role": ROLE},
        files=[("resume_files", ("a.txt", RESUME.encode())), ("resume_files", ("bad.exe", b"x"))],
    ).json()
    row = batch["rankings"][0]
    header, line = client.get(
        f"/export/batch-csv/{batch['batch_id']}", headers=recruiter
    ).text.strip().splitlines()
    values = dict(zip(header.split(","), line.split(",")))
    assert float(values["Composite Score"]) == row["composite_score"] > 0
    assert float(values["Gap Score (%)"]) == row["gap_score"]
    assert int(values["Resume Skills Count"]) == row["resume_skills_count"] > 0
    assert values["Filename"] == "a.txt"
    csv = client.get("/export/candidates-csv", params={"target_role": ROLE}, headers=recruiter).text
    assert "555 123 4567" in csv and "linkedin.com/in/priya" in csv


def test_pdf_wraps_long_text_and_survives_unusual_names(client):
    import pymupdf
    result = analyze(client, text=RESUME.replace("Priya Sharma", "Łukasz Żółć")).json()
    res = client.get(f"/export/pdf/{result['analysis_id']}",
                     headers={"X-Analysis-Token": result["access_token"]})
    assert res.status_code == 200
    for page in pymupdf.open(stream=res.content, filetype="pdf"):
        for block in page.get_text("blocks"):
            assert block[2] <= page.rect.width - 20


# ---------------------------------------------------------------- custom roles
JD = "Required: JS, k8s and Python\nNice to have: Docker"


def test_roles_from_a_job_description_are_for_password_users_only(client, recruiter):
    def names():
        return [r["name"] for r in client.get("/job-roles").json()["job_roles"]]
    body = {"description": JD, "role_name": "My Role"}
    assert client.post("/parse-job-description", json=body).status_code == 401
    result = client.post("/parse-job-description", json=body, headers=recruiter).json()
    assert result["required_skills"] == ["JavaScript", "Kubernetes", "Python"]
    assert result["nice_to_have"] == ["Docker"]
    assert "My Role" in names() and "My Role" in main.state.db.get_custom_roles()
    clash = client.post("/parse-job-description", headers=recruiter,
                        json={"description": JD, "role_name": ROLE})
    assert clash.status_code == 400


def test_candidate_can_check_against_a_pasted_job_description(client):
    text = "Asha Verma\nasha@example.com\nPROJECTS\nBuilt a shop with Django.\nSKILLS\nDocker\nEager to learn Kubernetes"
    result = analyze(client, role="", text=text, description=f"Web Developer\n{JD}\nTally is a plus").json()
    assert result["target_role"] == "Web Developer"
    must = {s["skill"]: (s["found"], s["from_work"], s["via"]) for s in result["match"]["must_have"]}
    assert must == {"JavaScript": (False, False, ""), "Kubernetes": (False, False, ""), "Python": (True, True, "Django")}
    assert result["match"]["nice_to_have"][0]["found"]
    # The older fields agree with it, though the words "Kubernetes" and "learn" are in the resume.
    assert result["executive_summary"]["match_score"] == 33.3
    assert result["skill_breakdown"]["missing_required"] == ["JavaScript", "Kubernetes"]


@pytest.mark.parametrize("fields,status", [
    ({}, 400), ({"role": "Astronaut"}, 400), ({"role": "", "description": "Be nice and work hard."}, 422),
])
def test_a_check_needs_a_job(client, fields, status):
    assert analyze(client, **{"role": "", **fields}).status_code == status


def test_a_job_with_only_optional_skills_still_works(client):
    result = analyze(client, role="", description="Nice to have:\nPython\nSQL").json()
    assert result["match"]["must_total"] == 2 and result["target_role"]


def test_pdf_shows_the_proof(client):
    import pymupdf

    def pdf(result):
        res = client.get(f"/export/pdf/{result['analysis_id']}", headers={"X-Analysis-Token": result["access_token"]})
        return "".join(p.get_text() for p in pymupdf.open(stream=res.content, filetype="pdf"))
    result = analyze(client, text=RESUME + "PROJECTS\nWrote \u201cfast\u201d reports in SQL\n").json()
    text = pdf(result)
    assert "SQL: Used in a job or project" in text and 'Wrote "fast" reports in SQL' in text
    assert "Accuracy" not in text and "Confidence" not in text
    # Reports saved before version 2 still open.
    with main.state.db._connect() as conn:
        old = {k: v for k, v in result.items() if k != "match"}
        conn.execute("UPDATE analyses SET report_json = ?", (json.dumps(old),))
    assert "SQL: Only mentioned" in pdf(result)


def test_how_it_works_is_honest_about_the_models(client):
    info = client.get("/how-it-works").json()
    assert "simulated" in info["training_explanation"] and info["lr_accuracy"] > 90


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


def test_code_review_works_with_ai_enabled(fake_groq):
    dims = ("speed", "complexity", "flexibility", "code_quality", "best_practices")
    fake_groq(json.dumps({d: {"score": 8, "notes": ""} for d in dims}))
    assert code_quality_analyzer.analyze_code_quality("print(1)", "Python")["overall_score"] == 8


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
    assert result["executive_summary"]["match_score"] == 85.7


def test_made_up_numbers_are_dropped_from_suggested_lines():
    lines = ["Cut costs by 30%", "Served 1,200 users in 2024", "Served [X] users", None, "Kept the books"]
    assert groq_llm.keep_known_facts(lines, "Served 1200 users, 2024") == lines[1:3] + lines[4:]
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
    assert "AI sections could not be generated" in analyze(client).json()["warnings"][0]
