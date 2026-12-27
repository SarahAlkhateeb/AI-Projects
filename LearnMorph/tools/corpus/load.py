"""The only sanctioned way to read the corpus (PLAN.md section 3).

    from tools.corpus.load import load
    docs = load("train", "3b1b")          # [{teacher, video_id, title, topic, words, source, split, text}, ...]
    docs = load("dev", "lecturer")
    docs = load("distractor")             # every distractor educator; or load("distractor", "vsauce")
    docs = load(("train", "dev"), "3b1b")

Frozen videos are the final exam. load("frozen", ...) raises unless the process was
started with LM_ALLOW_FROZEN=1, which only the evaluation harness should set:

    LM_ALLOW_FROZEN=1 uv run python eval/v2/run.py ...

Do not glob data/ directly: data/<teacher>/ holds TRAIN text only. Dev is in data/_dev/ and frozen in
data/_frozen/, so that globs written before the splits existed cannot reach either.
From a git worktree set LM_ROOT to the main checkout (data/ exists only there).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(os.environ.get("LM_ROOT", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
SPLITS = ("train", "dev", "frozen", "distractor")


class FrozenAccessError(PermissionError):
    pass


def manifest() -> list[dict]:
    """Manifest entries (no text). Safe for any stage: titles and word counts only."""
    return json.loads((DATA / "manifest.json").read_text())


def load(split: str | tuple[str, ...] | list[str], teacher: str | None = None) -> list[dict]:
    """Return manifest entries plus `text` for one split (or several) and, optionally, one teacher."""
    splits = (split,) if isinstance(split, str) else tuple(split)
    bad = [s for s in splits if s not in SPLITS]
    if bad or not splits:
        raise ValueError(f"unknown split {bad or split!r}; use one of {SPLITS}")
    if "frozen" in splits and os.environ.get("LM_ALLOW_FROZEN") != "1":
        raise FrozenAccessError(
            "frozen videos are held out from every prompt, profile and training step. "
            "Only the evaluation harness may read them: set LM_ALLOW_FROZEN=1 for that process.")
    out = []
    for e in manifest():
        if e["split"] in splits and (teacher is None or e["teacher"] == teacher):
            out.append({**e, "text": (DATA / e["path"]).read_text().strip()})
    if teacher is not None and not out:
        known = sorted({e["teacher"] for e in manifest()})
        raise ValueError(f"no {'/'.join(splits)} videos for teacher {teacher!r}; known: {known}")
    return out


if __name__ == "__main__":  # quick look: uv run python tools/corpus/load.py
    rows: dict[tuple[str, str], list[int]] = {}
    for e in manifest():
        rows.setdefault(("distractors" if e["split"] == "distractor" else e["teacher"], e["split"]), []).append(e["words"])
    for (t, s), w in sorted(rows.items()):
        print(f"{t:12s} {s:10s} {len(w):3d} videos {sum(w):7d} words")
