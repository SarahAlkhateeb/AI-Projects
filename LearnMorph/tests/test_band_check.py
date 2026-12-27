"""Known bug (PLAN.md section 1): the sentence-length gate rejects the real teacher.

style_traits.sentence_band is built from whole-transcript means, but band_check is applied to single
~150-word beats, whose means vary far more. A style gate must pass most (more than half) of the teacher's
own speech; on 27 Dec 2026 it passed only 24/57 real 3b1b windows and 6/12 lecturer windows.

Measured on the six original transcripts only (data/_orig_v2). data/ keeps growing, and on the larger
corpus the pass rates differ, which would flip this strict xfail with no code change."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import style_traits as st

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "_orig_v2"


def windows(text, n=150):
    out, cur = [], []
    for s in st.sentences(text):
        cur.append(s)
        if sum(len(x.split()) for x in cur) >= n:
            out.append(" ".join(cur))
            cur = []
    return out


def pass_rates():
    rates = {}
    for tdir in sorted(p for p in DATA.iterdir() if p.is_dir() and not p.name.startswith("_")):
        docs = [d for d in st.load_texts(tdir.glob("*.txt")) if st.is_punctuated(d["text"])]
        if len(docs) < 2:
            continue
        band = st.sentence_band(docs)
        ws = [w for d in docs for w in windows(d["text"])]
        rates[tdir.name] = (sum(st.band_check(w, band)[0] for w in ws), len(ws))
    return rates


@pytest.mark.xfail(strict=True, raises=AssertionError,  # a crash or a missing band_check must still fail
                   reason="band_check rejects at least half of the real teachers' own 150-word windows; "
                          "WS6 reworks style_traits. When this starts passing, remove the xfail.")
def test_band_check_passes_most_real_windows():
    if not DATA.is_dir():
        pytest.skip("data/_orig_v2 (third-party transcripts, not in git) is absent")
    low = {t: f"{ok}/{n}" for t, (ok, n) in pass_rates().items() if ok * 2 <= n}
    assert not low, f"band_check passes too few real windows: {low}"


def test_measures_only_the_original_transcripts():
    """data/ keeps growing; the documented bug must not flip because of new files."""
    if not DATA.is_dir():
        pytest.skip("data/_orig_v2 is absent")
    assert {t: n for t, (_, n) in pass_rates().items()} == {"3b1b": 57, "lecturer": 12}


def test_xfail_does_not_swallow_crashes(tmp_path):
    """If band_check is deleted or raises, the run must fail rather than report "xfailed"."""
    if not DATA.is_dir():
        pytest.skip("data/_orig_v2 is absent")
    (tmp_path / "break_band_check.py").write_text(
        "import style_traits\n\ndef boom(*a, **k):\n    raise TypeError('broken')\n\nstyle_traits.band_check = boom\n")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)])}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "break_band_check", "-p", "no:cacheprovider",
                        f"{__file__}::test_band_check_passes_most_real_windows"],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "TypeError: broken" in r.stdout, r.stdout[-2000:]
