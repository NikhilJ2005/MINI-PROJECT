"""Suggestions for skills described in other words, and the learning plan."""

import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import fetch_model  # noqa: E402
from evaluation import run  # noqa: E402
from evaluation.lines import DEV, TEST  # noqa: E402
from modules import meaning  # noqa: E402
from modules.learning import learning_plan  # noqa: E402
from modules.resume_match import confirm, keep_confirmed, match_resume  # noqa: E402

needs_model = pytest.mark.skipif(
    not (fetch_model.MODEL_DIR / "model.onnx").is_file(), reason="run: python fetch_model.py")

SKILLS = [{"name": "REST API", "must_have": True}, {"name": "Python", "must_have": True},
          {"name": "Agile", "must_have": False}]
LINE = "Wrote the backend that sends the menu to a classmate's mobile app over HTTP."
RESUME = f"Asha Verma\nPROJECTS\n{LINE}\nWrote a Python script.\n"


@pytest.fixture
def suggested(monkeypatch):
    """Suggest LINE for REST API, without needing the model."""
    def suggest(lines, skills):
        return {"REST API": lines.index(LINE)} if "REST API" in skills and LINE in lines else {}
    monkeypatch.setattr(meaning, "suggest", suggest)
    return match_resume(RESUME, SKILLS)


# ------------------------------------------------------------- suggestions
def test_a_suggestion_does_not_count(suggested):
    rest = suggested["must_have"][0]
    assert rest["possible"] == {"line": LINE, "from_work": True}
    assert not rest["found"] and suggested["must_met"] == 1 and suggested["missing"] == ["REST API"]


def test_a_person_can_count_it_and_undo_that(suggested):
    counted = confirm(suggested, "REST API", True)
    rest = counted["must_have"][0]
    assert rest["found"] and rest["confirmed"] and rest["from_work"] and rest["line"] == LINE
    assert (counted["must_met"], counted["must_from_work"], counted["missing"]) == (2, 2, [])
    assert confirm(counted, "REST API", False) == suggested
    assert confirm(suggested, "Python", True) is None  # already found, so nothing was suggested
    assert confirm(suggested, "Cooking", True) is None


def test_confirmations_survive_a_new_match_only_for_the_same_line(suggested):
    counted = confirm(suggested, "REST API", True)
    assert keep_confirmed(counted, match_resume(RESUME, SKILLS))["must_met"] == 2
    other = match_resume(RESUME.replace("a classmate's", "my"), SKILLS)
    assert keep_confirmed(counted, other)["must_met"] == 1


def test_lists_wishes_and_short_lines_are_never_suggested(monkeypatch):
    seen = []
    monkeypatch.setattr(meaning, "suggest", lambda lines, skills: seen.extend(lines) or {})
    match_resume("SKILLS\nGit, Jira, Figma\nEager to learn how to build web endpoints\nWeb work\n" + LINE, SKILLS)
    assert seen == [LINE]


def test_works_without_the_model(monkeypatch):
    monkeypatch.setattr(meaning, "_search", None)
    assert meaning.suggest([LINE], ["REST API"]) == {}
    monkeypatch.setattr(meaning, "MODEL_DIR", Path("/nowhere"))
    assert meaning.load() is False


# -------------------------------------------------------------- evaluation
@needs_model
def test_published_scores_are_the_real_ones(capsys):
    """The How it works page shows result.json, so it must be what the model really scores."""
    run.main()
    assert json.loads(capsys.readouterr().out) == json.loads(run.RESULT.read_text())


@needs_model
def test_the_model_finds_a_reworded_skill():
    search = meaning.MeaningSearch()
    lines = ["Played cricket for the college team.", LINE]
    assert search.suggest(lines, ["REST API", "Docker"]) == {"REST API": 1}
    assert search.suggest(lines[:1], ["REST API"]) == {} == search.suggest([], ["REST API"])


def test_examples_are_labelled_correctly():
    skills = set(json.loads((BACKEND_DIR / "data" / "skill_meanings.json").read_text()))
    assert {label for _, labels in DEV + TEST for label in labels} <= skills
    assert not {line for line, _ in DEV} & {line for line, _ in TEST}
    assert skills == {label for _, labels in TEST for label in labels}  # every skill is tested


def test_a_changed_download_is_refused(monkeypatch, tmp_path):
    import io
    monkeypatch.setattr(fetch_model, "MODEL_DIR", tmp_path / "model")
    monkeypatch.setattr(fetch_model.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"changed"))
    with pytest.raises(SystemExit, match="fingerprint"):
        fetch_model.main()
    assert not (tmp_path / "model").exists()


# ----------------------------------------------------------- learning plan
def test_learning_plan_puts_basics_and_must_haves_first():
    plan = learning_plan(["Kubernetes", "Docker"], ["Redis"])
    assert [p["skill"] for p in plan] == ["Docker", "Kubernetes", "Redis"]
    assert all(p["suggested_path"] and p["estimated_time"] for p in plan)
