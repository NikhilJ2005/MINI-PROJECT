"""
Finds skills that a resume describes in other words.

Plain matching needs the word: "Automated our builds and releases" never says CI/CD.
Here a small language model turns each resume line, and a few short descriptions of
each skill, into numbers that are close together when the meaning is close.

It is right about four times out of five (see evaluation/), which is good enough to
suggest and not good enough to decide. So a match found here is only a suggestion: it
never counts until a person confirms it.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
from loguru import logger

from fetch_model import MODEL_DIR

# Chosen on the DEV lines in evaluation/lines.py: of the settings where at least 80% of
# suggestions were right, the one that found the most.
THRESHOLD = 0.40  # how close a line must be to a skill
MARGIN = 0.05  # and how close to being the line's best skill

_MEANINGS_PATH = Path(__file__).resolve().parent.parent / "data" / "skill_meanings.json"
MAX_LINES = 80


class MeaningSearch:
    def __init__(self) -> None:
        import onnxruntime
        from tokenizers import Padding, Tokenizer

        tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        tokenizer.padding = Padding()  # pad to the longest line, not always to 128
        self._tokenizer = tokenizer.compile()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        options.enable_cpu_mem_arena = False  # give memory back after use
        self._session = onnxruntime.InferenceSession(
            str(MODEL_DIR / "model.onnx"), options, providers=["CPUExecutionProvider"])

        meanings = json.loads(_MEANINGS_PATH.read_text(encoding="utf-8"))
        self.skills = list(meanings)
        self._index = {name.lower(): i for i, name in enumerate(self.skills)}
        self._descriptions = self._encode([text for texts in meanings.values() for text in texts])
        self._owner = np.array([i for i, texts in enumerate(meanings.values()) for _ in texts])

    def _encode(self, texts: List[str]) -> np.ndarray:
        """One row of numbers for each text, scaled so that a dot product measures closeness."""
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        words = self._session.run(None, {
            "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0]
        rows = (words * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)

    def scores(self, lines: List[str]) -> np.ndarray:
        """How close each line (row) is to each skill (column), using its best description."""
        closeness = self._encode(lines) @ self._descriptions.T
        return np.stack(
            [closeness[:, self._owner == i].max(axis=1) for i in range(len(self.skills))], axis=1)

    def matches(self, lines: List[str]) -> np.ndarray:
        """True where a line seems to describe a skill."""
        scores = self.scores(lines)
        return (scores >= THRESHOLD) & (scores >= scores.max(axis=1, keepdims=True) - MARGIN)

    def suggest(self, lines: List[str], skills: List[str]) -> Dict[str, int]:
        """The best line for each of these skills, as {skill: line number}. Skills without one are left out."""
        wanted = [(skill, self._index[skill.lower()]) for skill in skills if skill.lower() in self._index]
        lines = lines[:MAX_LINES]
        if not wanted or not lines:
            return {}
        scores = self.scores(lines)
        close = (scores >= THRESHOLD) & (scores >= scores.max(axis=1, keepdims=True) - MARGIN)
        return {
            skill: int(np.where(close[:, i], scores[:, i], -1).argmax())
            for skill, i in wanted if close[:, i].any()
        }


_search: Optional[MeaningSearch] = None


def load() -> bool:
    """Load the model once at startup. The app works without it, only with no suggestions."""
    global _search
    if _search is None and (MODEL_DIR / "model.onnx").is_file():
        _search = MeaningSearch()
        logger.info(f"[Meaning] Ready to suggest {len(_search.skills)} skills")
    elif _search is None:
        logger.warning("[Meaning] No model, so no suggestions. Run: python fetch_model.py")
    return _search is not None


def is_available() -> bool:
    return _search is not None


def suggest(lines: List[str], skills: List[str]) -> Dict[str, int]:
    return _search.suggest(lines, skills) if _search and skills else {}
