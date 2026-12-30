"""GitHub API handling, and where and how data is stored."""

import asyncio
import base64
import json
import os
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from modules import resume_parser as rp  # noqa: E402
from modules import sql  # noqa: E402
from modules.database import Database, resolve_db_path  # noqa: E402
from modules.github_analyzer import GitHubAnalyzer  # noqa: E402

MASTER = {"all": ["Python", "React", "Docker", "Machine Learning", "Go"]}


def analyze(responses, monkeypatch):
    """Run a profile analysis against canned responses. Returns (result, requested paths)."""
    monkeypatch.setattr(rp, "_skill_aliases", {})
    monkeypatch.setattr(rp, "_compiled_skill_patterns", rp.compile_skill_patterns(MASTER))
    paths = []

    def handler(request):
        paths.append(request.url.path)
        status, body = responses.get(request.url.path, (404, {}))
        return httpx.Response(status, json=body)

    async def run():
        analyzer = GitHubAnalyzer()
        analyzer._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return await analyzer.analyze_github_profile("ana", MASTER)

    return asyncio.run(run()), paths


def file(text):
    return 200, {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def repo(name, **kwargs):
    return {"name": name, "fork": False, "language": None, "topics": [], **kwargs}


def test_skills_come_from_languages_topics_dependencies_and_readme(monkeypatch):
    result, paths = analyze({
        "/users/ana/repos": (200, [
            repo("app", language="Python", topics=["machine-learning"]), repo("copied", fork=True),
        ]),
        "/repos/ana/app/languages": (200, {"Python": 5000}),
        "/repos/ana/app/contents/": (200, [
            {"name": "package.json", "type": "file"}, {"name": "Readme.md", "type": "file"},
            {"name": "src", "type": "dir"},
        ]),
        "/repos/ana/app/contents/package.json": file(json.dumps({"dependencies": {"react": "19"}})),
        "/repos/ana/app/contents/Readme.md": file("Ship it with Docker"),
        "/users/ana/events/public": (200, []),
    }, monkeypatch)
    assert result["status"] == "ok" and result["partial"] is False
    assert result["demonstrated_skills"] == ["Docker", "Machine Learning", "Python", "React"]
    # Only files that exist are requested, and AI code review is off by default.
    assert len(paths) == 6
    assert not any("copied" in p for p in paths)


@pytest.mark.parametrize("status,expected", [(404, "not_found"), (403, "unavailable"), (500, "unavailable")])
def test_profile_errors(monkeypatch, status, expected):
    result, _ = analyze({"/users/ana/repos": (status, {})}, monkeypatch)
    assert result["status"] == expected and result["error"]


def test_running_out_of_requests_part_way_is_reported(monkeypatch):
    result, _ = analyze({
        "/users/ana/repos": (200, [repo("app", language="Python")]),
        "/repos/ana/app/languages": (403, {}),
    }, monkeypatch)
    assert result["status"] == "ok" and result["partial"] is True
    assert result["demonstrated_skills"] == ["Python"]


def test_storage_location(monkeypatch, tmp_path):
    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.delenv("RAILWAY_VOLUME_MOUNT_PATH", raising=False)
    local = resolve_db_path()
    assert local == str(BACKEND_DIR / "data" / "recruiting.db")
    monkeypatch.setenv("RAILWAY_VOLUME_MOUNT_PATH", str(tmp_path / "volume"))
    assert resolve_db_path() == str(tmp_path / "volume" / "recruiting.db")
    # An unwritable volume must not stop the site from starting.
    monkeypatch.setattr(os, "access", lambda *a: False)
    assert resolve_db_path() == local


def test_bad_postgres_settings_stop_the_app_instead_of_losing_data(monkeypatch):
    monkeypatch.setattr(sql, "STARTUP_WAIT_SECONDS", 0)
    monkeypatch.setenv("DATABASE_URL", "mysql://user:secret@localhost/x")
    with pytest.raises(RuntimeError, match="must start with postgresql"):
        Database()
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@127.0.0.1:1/x")
    with pytest.raises(RuntimeError, match="Could not connect") as error:
        Database()
    assert "secret" not in str(error.value)


def test_storage_is_reported(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert Database().storage == "file"


def test_opens_a_database_from_the_first_release(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, phone TEXT,
                education TEXT, github_username TEXT, github_url TEXT, linkedin_url TEXT, resume_text TEXT,
                resume_filename TEXT, extracted_skills TEXT, created_at REAL NOT NULL);
            CREATE TABLE analyses (id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id INTEGER NOT NULL,
                target_role TEXT NOT NULL, match_score REAL, gap_score REAL, confidence REAL, report_json TEXT,
                github_skills TEXT, missing_skills TEXT, analyzed_at REAL NOT NULL);
        """)
    db = Database(path)
    candidate = db.insert_candidate({"name": "Old"})
    analysis = db.insert_analysis({"candidate_id": candidate, "target_role": "Dev", "report": {"a": 1}})
    assert db.get_analysis(analysis)["report_json"] == {"a": 1}
    assert db.get_or_create_setting("k", "first") == "first"
    assert db.get_or_create_setting("k", "second") == "first"
