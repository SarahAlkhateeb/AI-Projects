# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy>=2.0", "opencv-python>=4.10", "scenedetect>=0.6.4", "faster-whisper>=1.1", "onnxruntime<1.21",
#   "google-genai>=3.0", "python-dotenv>=1.0", "pillow>=10", "ocrmac>=1.0; sys_platform == 'darwin'",
# ]
# ///
"""Measure a rendered lesson with the code that measured the source teachers, and put the numbers side by side.

    uv run --no-sync --python cpython-3.12-macos-aarch64-none remotion/scripts/measure_look.py --run proto1 --pack measured-lecturer --teacher lecturer

Reads runs/<run>/<pack>/lesson.mp4 and profiles/<teacher>/style_pack.json; writes runs/<run>/<pack>/measured.json.
Nothing under runs/_cache is written: the profiler's work folder is a temporary one. No LLM calls.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import learnmorph_profile as prof  # noqa: E402

# measure.json key -> where the same number sits in a style pack
ROWS = [
    ("new_elements_per_min", ("build", "new_elements_per_min")),
    ("morphs_per_min", ("build", "mode_evidence_measured", "morphs_per_min")),
    ("morph_time_fraction", ("build", "mode_evidence_measured", "morph_time_fraction")),
    ("element_build_s_median", ("build", "element_build_s")),
    ("build_time_fraction", ("build", "mode_evidence_measured", "build_time_fraction")),
    ("ink_share_drawn", ("build", "mode_evidence_measured", "ink_share_drawn")),
    ("ink_share_animated", ("build", "mode_evidence_measured", "ink_share_animated")),
    ("ink_share_pop", ("build", "mode_evidence_measured", "ink_share_pop")),
    ("seconds_between_clears", ("build", "seconds_between_clears")),
    ("frozen_time_fraction_2s", ("rhythm", "frozen_time_fraction")),
    ("frozen_hold_p95_s", ("rhythm", "frozen_hold_p95_s")),
    ("no_new_content_hold_p95_s", ("rhythm", "no_new_content_hold_p95_s")),
    ("small_mark_in_no_new_content", ("pointer", "small_mark_in_no_new_content")),
    ("small_mark_near_spoken_text", ("pointer", "near_spoken_text")),
    ("small_mark_near_other_text", ("pointer", "near_other_text")),
    ("pen_switches_per_min", ("canvas", "pen_switches_per_min")),
    ("onscreen_words_median", ("text", "onscreen_words_median")),
    ("wpm", ("rhythm", "wpm")),
    ("pause_s", ("rhythm", "pause_s")),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", default="proto1")
    ap.add_argument("--pack", required=True)
    ap.add_argument("--teacher", required=True)
    a = ap.parse_args()
    out = ROOT / "runs" / a.run / a.pack
    narration = " ".join(
        s["narration"] for s in json.loads((out / "scene_spec.json").read_text())["scenes"]
    )
    with tempfile.TemporaryDirectory() as tmp:
        prof.WORK = Path(tmp)
        prof.video_path = lambda vid: out / "lesson.mp4"
        prof.corpus_tokens = lambda vid: prof.toks(narration)
        prof.end_s = lambda vid: None
        m = prof.measure_one("render", force=True)
    target = json.loads((prof.PROFILES / a.teacher / "style_pack.json").read_text())
    rows = {}
    for key, path in ROWS:
        node = target
        for p in path:
            node = node[p]
        rows[key] = {
            "rendered": m[key]["value"],
            "teacher_median": node["median"],
            "teacher_range": node["range"],
        }
        lo, hi = node["range"]
        v = m[key]["value"]
        rows[key]["in_range"] = None if v is None else bool(lo <= v <= hi)
        print(
            f"{key:32} rendered {v!s:>8}   teacher {node['median']!s:>7}  ({lo}-{hi})  {'' if v is None else 'in range' if lo <= v <= hi else 'OUTSIDE'}"
        )
    (out / "measured.json").write_text(
        json.dumps(
            {"teacher": a.teacher, "video": "lesson.mp4", "rows": rows}, indent=1, default=float
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
