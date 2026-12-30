"""
Measures how well the meaning search finds skills described in other words.

    python -m evaluation.run            print the scores
    python -m evaluation.run --save     also save them for the site's "How it works" page

Every line is checked against every skill in skill_meanings.json, so false alarms count.
The settings in modules/meaning.py were chosen on DEV. TEST is only for the final score.
"""

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

import numpy as np

from evaluation.lines import DEV, TEST
from modules import resume_parser as parser
from modules.meaning import MARGIN, THRESHOLD, MeaningSearch
from modules.resume_match import match_skill

DATA = Path(__file__).resolve().parent.parent / "data"
RESULT = Path(__file__).resolve().parent / "result.json"


def score(predicted: np.ndarray, truth: np.ndarray) -> Dict:
    right, wrong = int((predicted & truth).sum()), int((predicted & ~truth).sum())
    total = int(truth.sum())
    return {
        "found": right, "to_find": total, "false_alarms": wrong,
        "precision": round(right / max(right + wrong, 1), 2), "recall": round(right / total, 2),
    }


def plain_matching(lines: List[str], skills: List[str]) -> np.ndarray:
    """What the app does without the model."""
    master = json.loads((DATA / "skills_master.json").read_text(encoding="utf-8"))
    aliases = json.loads((DATA / "skill_aliases.json").read_text(encoding="utf-8"))
    parser.set_skill_aliases(aliases)
    parser.set_compiled_patterns(parser.compile_skill_patterns(master, aliases))
    return np.array([[match_skill([(line, True)], s)["found"] for s in skills] for line in lines])


def word_overlap(lines: List[str], skills: List[str], threshold: float) -> np.ndarray:
    """A classic comparison: rare words shared with the skill's descriptions (TF-IDF)."""
    meanings = json.loads((DATA / "skill_meanings.json").read_text(encoding="utf-8"))
    texts = [text for skill in skills for text in meanings[skill]]
    owner = np.array([i for i, skill in enumerate(skills) for _ in meanings[skill]])

    def words(text):
        return Counter(re.findall(r"[a-z]{4,}", text.lower()))
    documents = [words(t) for t in texts]
    seen = Counter(w for d in documents for w in d)
    index = {w: i for i, w in enumerate(seen)}

    def vectors(items):
        rows = np.zeros((len(items), len(index)))
        for r, item in enumerate(items):
            for word, count in words(item).items():
                if word in index:
                    rows[r, index[word]] = count * (math.log(len(texts) / seen[word]) + 1)
        return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-9)
    closeness = vectors(lines) @ vectors(texts).T
    return np.stack([closeness[:, owner == i].max(axis=1) for i in range(len(skills))], axis=1) >= threshold


def main() -> None:
    search = MeaningSearch()

    def truth(rows):
        return np.array([[skill in labels for skill in search.skills] for _, labels in rows])
    dev, test = [line for line, _ in DEV], [line for line, _ in TEST]

    def balance(result):  # F1: one number for finding a lot and being right
        return 2 * result["found"] / (result["found"] + result["false_alarms"] + result["to_find"])
    overlap_threshold = max(
        np.arange(0.05, 0.9, 0.05),
        key=lambda t: balance(score(word_overlap(dev, search.skills, t), truth(DEV))))

    result = {
        "model": "all-MiniLM-L6-v2", "threshold": THRESHOLD, "margin": MARGIN,
        "skills": len(search.skills), "test_lines": len(TEST),
        "practice": score(search.matches(dev), truth(DEV)),
        "test": score(search.matches(test), truth(TEST)),
        "test_word_overlap": score(word_overlap(test, search.skills, overlap_threshold), truth(TEST)),
        "test_plain_matching": score(plain_matching(test, search.skills), truth(TEST)),
    }
    print(json.dumps(result, indent=2))
    if "--save" in sys.argv:
        RESULT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
