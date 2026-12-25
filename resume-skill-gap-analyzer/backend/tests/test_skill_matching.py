"""Skill detection in text and dependency files."""

import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from modules import resume_parser as rp  # noqa: E402
from modules.github_analyzer import GitHubAnalyzer  # noqa: E402

MASTER = json.loads((BACKEND_DIR / "data" / "skills_master.json").read_text())
ALIASES = json.loads((BACKEND_DIR / "data" / "skill_aliases.json").read_text())


@pytest.fixture(autouse=True)
def patterns(monkeypatch):
    monkeypatch.setattr(rp, "_skill_aliases", ALIASES)
    monkeypatch.setattr(rp, "_compiled_skill_patterns", rp.compile_skill_patterns(MASTER, ALIASES))


@pytest.mark.parametrize("text", [
    "I go to work daily", "Go to market strategy", "a real Go-getter", "my cv is attached",
    "the rest of the team", "next steps", "three years, less than five", "I excel at spreadsheets",
    "R&D department", "John R. Smith", "express interest in spring", "move to production",
    "compose emails",
])
def test_everyday_words_are_not_skills(text):
    assert rp.find_skills(text) == set()


@pytest.mark.parametrize("text,skill", [
    ("Go, Python", "Go"), ("Built services in Go.", "Go"), ("golang", "Go"), ("R, SQL", "R"),
    ("F# developer", "F#"), ("C++17 and Qt", "C++"), ("C#", "C#"), (".NET Core", "C#"),
    ("ASP.NET", "C#"), ("REST APIs", "REST API"), ("node.js", "Node.js"), ("PYTHON", "Python"),
    ("k8s", "Kubernetes"), ("Excel", "Excel"), ("Spring Boot", "Spring Boot"),
])
def test_real_skills_are_found(text, skill):
    assert skill in rp.find_skills(text)


def test_aliases_all_point_to_real_skills():
    known = {s for skills in MASTER.values() for s in skills}
    assert set(ALIASES.values()) <= known


def deps(content, filename):
    return GitHubAnalyzer()._extract_skills_from_deps(content, filename)


def test_package_json_uses_package_names_only():
    package = {"engines": {"node": ">=18"}, "exports": "./i.js", "description": "array express",
               "dependencies": {"react-dom": "19", "@azure/storage-blob": "1"},
               "devDependencies": {"vite": "7"}}
    assert deps(json.dumps(package), "package.json") == {"React", "Azure", "Vite"}
    assert deps("not json", "package.json") == set()


def test_requirements_txt():
    text = "# flask is great\nopencv-python==4\nscikit_learn>=1\n-r other.txt\n"
    assert deps(text, "requirements.txt") == {"Computer Vision", "Scikit-learn"}


def test_dockerfile_commands_are_not_frameworks():
    assert deps("FROM nginx\nRUN echo hi && expo", "Dockerfile") == {"Docker", "Linux", "Nginx"}


def test_go_mod():
    assert deps("require github.com/gin-gonic/gin v1.9.0", "go.mod") == {"Gin"}
