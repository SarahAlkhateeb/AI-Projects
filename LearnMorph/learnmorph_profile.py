#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy>=2.0",
#   "opencv-python>=4.10",
#   "scenedetect>=0.6.4",
#   "faster-whisper>=1.1",
#   "onnxruntime<1.21",
#   "google-genai>=3.0",
#   "python-dotenv>=1.0",
#   "pillow>=10",
#   "ocrmac>=1.0; sys_platform == 'darwin'",
# ]
# ///
"""learnmorph_profile.py — WS4: measured visual + delivery style profile.

Turns 3+ source videos per teacher into `profiles/<teacher>/style_pack.json`
(contract: PLAN.md section 3) plus `profile_report.md`. Abstract HABITS only:
no face, voice or speaker features are computed or stored, and no teacher
name, brand, character or font is written to the pack (checked in `pack`).

    RUN="uv run --python cpython-3.12-macos-aarch64-none learnmorph_profile.py"   # native arm64, own env
    $RUN measure --teacher lecturer      # code-only numbers, cached
    $RUN gemini  --teacher lecturer      # one native-video pass per source
    $RUN compare --video-id=<id> --models a b
    $RUN pack                            # style packs + reports + comparison.md + checks
    $RUN repro   --video-id=<id>         # re-measure from the video file, diff against cache
    $RUN export-renderer --teacher <id>  # profiles/<id>/renderer_pack.json (renderer schema) + notes

Measure with the native command above. The inline `# /// script` block makes uv build a separate
arm64 environment, which is what produced the packs in profiles/. The same packages are declared in
pyproject.toml, but the shared .venv (x86_64 as of 2026-12-27) cannot run `measure`: PySceneDetect
crashes on a NaN frame time there, and OCR and speech timings come out slightly different.

Stages (each cached in runs/_cache/profile/<video_id>/, reruns resume):
  scan    one decode pass: 5 Hz frame differencing + ink masks; 1 Hz keyframes
          -> Lab ink samples (palette) + OCR (Apple Vision via ocrmac)
  shots   PySceneDetect ContentDetector hard cuts
  words   faster-whisper word timestamps (VAD-split so words cannot span silences); used for pause
          timing. Word rate comes from the corpus TRAIN transcript.
  pointer where the small moving mark (pen tip, pointer) is, 5 Hz
  derive  every number in the pack, from the caches above
  gemini  build mode / accumulation / attention devices / camera / visual moves /
          (spoken phrase, visual event) pairs; times are re-anchored in code

Source videos live in runs/_cache/video/<id>.mp4 (gitignored, local analysis only).
Set LM_ROOT to the main checkout when running from a git worktree.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import itertools
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
from collections import Counter, deque
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(os.environ.get("LM_ROOT") or Path(__file__).resolve().parent)
CACHE = ROOT / "runs" / "_cache"
VIDEO_DIR = CACHE / "video"
WORK = CACHE / "profile"
PROFILES = Path(__file__).resolve().parent / "profiles"
SOURCES = PROFILES / "sources.json"

# ---- measurement constants (identical for every teacher) ----------------------------
AN_H = 270  # analysis height for frame differencing
MOTION_HZ = 5  # frame-differencing sample rate
KEY_EVERY_S = 1.0  # keyframe cadence for OCR + palette
INK_DE = 18.0  # Lab distance from the frame's background colour that counts as ink
DIFF_GRAY = 20  # grey-level change that counts as a changed pixel
ADD_PX = 3  # persistent new-ink pixels (analysis res) for a sample to count as building
MOTION_FRAC = 0.004  # changed-pixel share for a sample to count as motion; a moving pointer alone
# changes at most 0.25 % of the frame in these sources, so it never counts
POINTER_FRAC = (
    0.0015  # additions smaller than this must survive 5 s to count (a parked pointer does not)
)
EPISODE_GAP_S = 0.6  # pen-up / pause gap that still belongs to the same new element
EPISODE_MIN_PX = 15  # smallest element (analysis-res pixels)
DRAW_RATE = 0.0025  # frame share of ink per second; slower sustained growth = drawn by hand
PAUSE_MIN_S = 0.25  # shortest silence between words counted as a pause
# more changed pixels than this (analysis res) and the screen is not frozen. A small pen dot in the
# 15 fps sources changes about 22 px per sample, so the bar has to sit well under that.
SMALL_MARK_PX = 10
NEAR_TEXT = 0.10  # small mark "at" a text box: within this many frame heights
LOST_MIN = 2  # corpus words missing from the ASR at one spot: the gap there is not a silence
OVERLAP_WINDOW_S = 10.0  # on-screen word counts as narrated if spoken within +- this
HEAT_ROWS, HEAT_COLS = 6, 8
WHISPER_MODEL = "small.en"
GEMINI_TIMEOUT_S = 300
SCHEMA = "ws4-style-pack-1"

# USD per 1M tokens, read from Google's pricing page on 2026-12-27 (video in, audio in, out).
# gemini-3.8-flash / 3.6-flash double on 2027-01-01.
PRICES = {
    "gemini-3.1-flash-lite": (0.25, 0.50, 1.50),
    "gemini-3.5-flash-lite": (0.30, 0.30, 2.50),
    "gemini-3.8-flash": (0.75, 0.75, 3.75),
    "gemini-helium": (1.50, 1.50, 7.50),
    "gemini-4-carbon": (4.00, 4.00, 20.00),
}

# Never allowed in a pack: brands, tools, characters and typefaces (lower-case substrings).
# Teacher names are read from teachers/<teacher_id>.json (see banned_terms).
BANNED = [
    "pi creature", "pi-creature", "manim", "smoothdraw", "wacom", "youtube", "computer modern",
    "cmu serif", "latin modern", "helvetica", "arial", "times new roman", "comic sans", "patreon",
    "logo", "mascot", "watermark",
]  # fmt: skip

STOP = set(
    "the a an and or but so of to in on at for with from by as is are was were be been it its this "
    "that these those you we they he she i our your their not no if then than there here what "
    "which who how why when where can will would could should do does did have has had just about "
    "into over out up down one two all some any each more most very also get got let lets going "
    "like well now know think see say said way thing things little bit".split()
)


def log(msg):
    print(f"[profile {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def jload(p):
    return json.loads(Path(p).read_text())


def jdump(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def sources():
    return jload(SOURCES)


def end_s(vid):
    """Where the lesson ends, for a source with someone else's segment appended (sources.json)."""
    return sources().get("_end_s", {}).get(vid)


def train_only(vids):
    """Only corpus TRAIN videos may feed a pack. Reads manifest metadata, never transcripts."""
    from tools.corpus.load import DATA, manifest

    split = {e["video_id"]: e["split"] for e in manifest()}
    bad = {v: split.get(v, "not in corpus") for v in vids if split.get(v) != "train"}
    if bad:
        sys.exit(f"source videos must be corpus train videos: {bad}")
    return hashlib.sha1((DATA / "manifest.json").read_bytes()).hexdigest()


def video_path(vid):
    p = VIDEO_DIR / f"{vid}.mp4"
    if not p.exists():
        sys.exit(f"missing {p}; download it with: yt-dlp -f 'bv*[height<=720]+ba/b[height<=720]' "
                 f"--merge-output-format mp4 -o '{p}' -- {vid}")  # fmt: skip
    return p


def to_lab(bgr):
    """uint8 BGR -> float32 CIE Lab (L 0..100, a/b about +-127)."""
    return cv2.cvtColor(bgr.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)


def lab_to_hex(lab):
    px = np.array([[lab]], dtype=np.float32)
    b, g, r = np.clip(cv2.cvtColor(px, cv2.COLOR_Lab2BGR)[0, 0] * 255.0, 0, 255).round().astype(int)
    return f"#{r:02x}{g:02x}{b:02x}"


def hue_name(lab):
    L, a, b = (float(x) for x in lab)
    c = math.hypot(a, b)
    if c < 12:
        return "white" if L > 80 else "black" if L < 20 else "grey"
    h = math.degrees(math.atan2(b, a)) % 360
    for lim, name in [(20, "pink"), (50, "red"), (75, "orange"), (114, "yellow"), (165, "green"),
                      (215, "teal"), (285, "blue"), (330, "purple"), (360, "pink")]:  # fmt: skip
        if h < lim:
            return "brown" if name in ("orange", "red", "yellow") and L < 45 else name
    return "pink"


def background_colour(small_bgr):
    """Modal colour of a frame (5 bits per channel) = the canvas background."""
    q = (small_bgr >> 3).astype(np.int32)
    key = (q[..., 0] << 10) | (q[..., 1] << 5) | q[..., 2]
    mode = np.bincount(key.ravel(), minlength=1 << 15).argmax()
    return small_bgr[key == mode].mean(axis=0)


# =====================================================================================
# scan: one decode pass
# =====================================================================================
def stage_scan(vid, force=False):
    out = WORK / vid
    do_series = force or not (out / "series.json").exists()
    do_key = force or not ((out / "key.npz").exists() and (out / "ocr.json").exists())
    if not (do_series or do_key):
        return
    from ocrmac import ocrmac
    from PIL import Image

    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path(vid)))
    fps = cap.get(cv2.CAP_PROP_FPS)
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, round(fps / MOTION_HZ))
    key_step = max(1, round(fps * KEY_EVERY_S / step)) * step
    an_w = int(round(W * AN_H / H / 2) * 2)
    npx = an_w * AN_H
    k3 = np.ones((3, 3), np.uint8)
    k5 = np.ones((5, 5), np.uint8)
    rng = np.random.default_rng(0)

    # 5 Hz series; persistence needs 5 s of look-ahead, so samples are finalised late.
    look = 5 * MOTION_HZ  # samples of look-ahead
    buf = deque()  # (t, ink_mask, changed_frac, ink_frac, bg_lab, bg_share, bgL_std)
    series = []
    prev_gray = None
    key_t, key_lab, key_new, key_text, key_idx, key_w, key_core, ocr_rows = (
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    )
    prev_ink_full = pend = None

    def finalise():
        # buf[1] is the sample being finalised; buf[0] is its predecessor.
        _, ink0, *_ = buf[0]
        t, ink, changed, ink_frac, bg, bg_share, bg_std = buf[1]
        last = len(buf) - 1
        add = ink & ~cv2.dilate(ink0, k3).astype(bool)
        rem = ink0 & ~cv2.dilate(ink.astype(np.uint8), k3).astype(bool)
        for j in (3, 1 + MOTION_HZ):  # still there 0.4 s and 1 s later
            add &= buf[min(j, last)][1]
            rem &= ~buf[min(j, last)][1]
        add5 = add.copy()
        for j in (
            1 + 3 * MOTION_HZ,
            1 + 5 * MOTION_HZ,
        ):  # ... and 3 s and 5 s later (a parked pointer is not)
            add5 &= buf[min(j, last)][1]
        series.append([round(t, 3), round(changed, 6), round(ink_frac, 6), int(add.sum()), int(rem.sum()),
                       round(float(bg[0]), 2), round(float(bg[1]), 2), round(float(bg[2]), 2),
                       round(bg_share, 4), round(bg_std, 3), int(add5.sum())])  # fmt: skip

    i = 0
    t0 = time.time()
    while True:
        if not cap.grab():
            break
        if i % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            t = i / fps
            small = cv2.resize(frame, (an_w, AN_H), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            bg_bgr = background_colour(small)
            bg_lab = to_lab(bg_bgr.reshape(1, 1, 3).astype(np.uint8))[0, 0]
            lab = to_lab(small)
            de = np.linalg.norm(lab - bg_lab, axis=2)
            ink = de > INK_DE
            is_bg = de < 8
            changed = (
                0.0
                if prev_gray is None
                else float((cv2.absdiff(gray, prev_gray) > DIFF_GRAY).mean())
            )
            prev_gray = gray
            bg_std = float(lab[..., 0][is_bg].std()) if is_bg.any() else 0.0
            buf.append(
                (
                    t,
                    ink.astype(np.uint8),
                    changed,
                    float(ink.mean()),
                    bg_lab,
                    float(is_bg.mean()),
                    bg_std,
                )
            )
            if len(buf) == 1:  # first sample has no predecessor
                series.append([round(t, 3), 0.0, round(float(ink.mean()), 6), 0, 0,
                               *[round(float(x), 2) for x in bg_lab], round(float(is_bg.mean()), 4), round(bg_std, 3), 0])  # fmt: skip
            if len(buf) >= look + 2:
                finalise()
                buf.popleft()

            if do_key and i % key_step == 0:
                lab_f = to_lab(frame)
                ink_f = (np.linalg.norm(lab_f - bg_lab, axis=2) > INK_DE + 2).astype(np.uint8)
                core = cv2.erode(ink_f, k3).astype(bool)
                new = (
                    core & ~cv2.dilate(prev_ink_full, k5).astype(bool)
                    if prev_ink_full is not None
                    else core & False
                )
                prev_ink_full = ink_f
                if pend is not None:  # last keyframe's new ink only counts if it is still there now
                    key_new[-1] &= ink_f[pend].astype(bool)
                results = ocrmac.OCR(
                    Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)),
                    recognition_level="accurate",
                    language_preference=["en-US"],
                ).recognize()
                boxes = []
                text_mask = np.zeros((H, W), bool)
                for text, conf, (x, y, w, h) in results:
                    y_top = 1.0 - y - h  # Vision's origin is bottom-left
                    boxes.append(
                        [
                            text,
                            round(float(conf), 2),
                            round(x, 4),
                            round(y_top, 4),
                            round(w, 4),
                            round(h, 4),
                        ]
                    )
                    text_mask[
                        int(y_top * H) : int((y_top + h) * H) + 1, int(x * W) : int((x + w) * W) + 1
                    ] = True
                k = len(key_t)
                ocr_rows.append({"t": round(t, 3), "boxes": boxes})
                ys, xs = np.nonzero(core[::2, ::2])
                n_core = len(ys)
                if n_core > 4000:
                    pick = rng.choice(n_core, 4000, replace=False)
                    ys, xs = ys[pick], xs[pick]
                ys, xs = ys * 2, xs * 2
                key_t.append(t)
                key_core.append(n_core * 4 / (W * H))
                key_w.append(n_core / max(1, len(ys)))
                key_lab.append(lab_f[ys, xs].astype(np.float16))
                key_new.append(new[ys, xs])
                pend = (ys, xs)
                key_text.append(text_mask[ys, xs])
                key_idx.append(np.full(len(ys), k, np.int32))
                if k % 120 == 0:
                    log(f"{vid} scan t={t:7.1f}s  ({time.time() - t0:.0f}s elapsed)")
        i += 1
    cap.release()
    while len(buf) >= 2:  # flush the tail with whatever look-ahead is left
        finalise()
        buf.popleft()

    if do_series:
        jdump(out / "series.json", {
            "video_id": vid, "fps": fps, "width": W, "height": H, "duration_s": round(i / fps, 3),
            "analysis_px": npx, "hz": fps / step,
            "columns": ["t", "changed", "ink", "add_px", "rem_px", "bg_L", "bg_a", "bg_b", "bg_share", "bg_L_std", "add5_px"],
            "rows": series,
        })  # fmt: skip
    if do_key:
        jdump(out / "ocr.json", ocr_rows)
        np.savez_compressed(
            out / "key.npz",
            t=np.array(key_t, np.float32),
            core_frac=np.array(key_core, np.float32),
            weight=np.array(key_w, np.float32),
            lab=np.concatenate(key_lab) if key_lab else np.zeros((0, 3), np.float16),
            new=np.concatenate(key_new) if key_new else np.zeros(0, bool),
            in_text=np.concatenate(key_text) if key_text else np.zeros(0, bool),
            idx=np.concatenate(key_idx) if key_idx else np.zeros(0, np.int32),
        )
    log(
        f"{vid} scan done: {len(series)} samples, {len(key_t)} keyframes in {time.time() - t0:.0f}s"
    )


def stage_pointer(vid, force=False):
    """Where the small moving mark (pen tip, pointer) is: centre of the changed pixels in samples
    where something, but only a little, changes."""
    p = WORK / vid / "pointer.json"
    if p.exists() and not force:
        return
    cap = cv2.VideoCapture(str(video_path(vid)))
    fps = cap.get(cv2.CAP_PROP_FPS)
    aspect = cap.get(cv2.CAP_PROP_FRAME_WIDTH) / cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    step = max(1, round(fps / MOTION_HZ))
    an_w = int(round(aspect * AN_H / 2) * 2)
    prev, rows, i = None, [], 0
    while cap.grab():
        if i % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            small = cv2.resize(frame, (an_w, AN_H), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            if prev is not None:
                ys, xs = np.nonzero(cv2.absdiff(gray, prev) > DIFF_GRAY)
                if SMALL_MARK_PX < len(xs) < MOTION_FRAC * an_w * AN_H:
                    rows.append([round(i / fps, 3), round(float(np.median(xs)) / an_w, 4),
                                 round(float(np.median(ys)) / AN_H, 4)])  # fmt: skip
            prev = gray
        i += 1
    cap.release()
    jdump(p, {"aspect": round(aspect, 4), "rows": rows})


def corpus_tokens(vid):
    """The spoken words of a train video, from the corpus transcript (the ASR drops phrases)."""
    from tools.corpus.load import load

    for d in load("train"):
        if d["video_id"] == vid:
            return toks(d["text"])
    sys.exit(f"{vid}: not a corpus train video")


def align_corpus(words, ctoks):
    """Put corpus tokens on the ASR timeline. Returns (time of each corpus token, indices of ASR
    words whose following gap holds speech the ASR dropped, share of corpus tokens it missed)."""
    sp = [(s, k, i) for i, (s, _, w) in enumerate(words) for k in toks(w)]
    sm = difflib.SequenceMatcher(None, [k for _, k, _ in sp], ctoks, autojunk=False)
    at_c, at_t, lost, matched = [], [], set(), 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            matched += i2 - i1
            at_c += range(j1, j2)
            at_t += [sp[i][0] for i in range(i1, i2)]
        elif (j2 - j1) - (i2 - i1) >= LOST_MIN:
            for q in range(max(i1, 1), min(i2, len(sp) - 1) + 1):
                if sp[q - 1][2] != sp[q][2]:
                    lost.add(sp[q - 1][2])
    return np.interp(np.arange(len(ctoks)), at_c, at_t), lost, 1 - matched / len(ctoks)


def mark_near_text(words, ocr, pointer):
    """Does the small mark follow what is being said? For each spoken word that is also written on
    screen: is the mark at that word's text box, compared with the other text boxes on the frame?"""
    asp, rows = pointer["aspect"], np.array(pointer["rows"])
    hits, base, when = [], [], []
    frames = [(fr["t"], [(x, y, w, h, set(toks(txt))) for txt, conf, x, y, w, h in fr["boxes"]
                         if conf >= 0.3 and toks(txt)]) for fr in ocr]  # fmt: skip
    for s, _, word in words:
        for k in filter(content_tok, toks(word)):
            near = rows[np.abs(rows[:, 0] - s) <= 1.0] if len(rows) else rows
            if not len(near):
                continue
            boxes = next(
                (b for t, b in frames if s - 1 <= t <= s + 2 and any(k in x[4] for x in b)), []
            )
            mine, others = [b for b in boxes if k in b[4]], [b for b in boxes if k not in b[4]]
            if not mine or not others:
                continue
            px, py = float(np.median(near[:, 1])) * asp, float(np.median(near[:, 2]))

            def at(b, px=px, py=py):
                dx = max(b[0] * asp - px, 0.0, px - (b[0] + b[2]) * asp)
                dy = max(b[1] - py, 0.0, py - (b[1] + b[3]))
                return math.hypot(dx, dy) <= NEAR_TEXT

            hits.append(any(at(b) for b in mine))
            base.append(float(np.mean([at(b) for b in others])))
            when.append(round(float(s), 1))
    ok = len(hits) >= 20
    return ({"value": round(float(np.mean(hits)), 4) if ok else None, "n": len(hits), "t": when[:3] if ok else []},
            {"value": round(float(np.mean(base)), 4) if ok else None, "n": len(base), "t": when[:3] if ok else []})  # fmt: skip


def stage_shots(vid, force=False):
    p = WORK / vid / "shots.json"
    if p.exists() and not force:
        return
    from scenedetect import ContentDetector, detect

    scenes = detect(str(video_path(vid)), ContentDetector())
    jdump(p, {"cuts_s": [round(s.get_seconds(), 3) for s, _ in scenes[1:]]})
    log(f"{vid} shots: {max(0, len(scenes) - 1)} hard cuts")


def stage_words(vid, force=False):
    p = WORK / vid / "words.json"
    if p.exists() and not force:
        return
    from faster_whisper import WhisperModel

    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    # temperature=0 only (no sampling fallback) so reruns reproduce; VAD splits at silences
    # >= 250 ms so a word's timestamps cannot stretch across a pause.
    # Audio is decoded with ffmpeg (16 kHz mono) so the result does not depend on the PyAV version.
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video_path(vid)), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    segs, _ = model.transcribe(
        audio, language="en", beam_size=5, temperature=0.0, word_timestamps=True,
        condition_on_previous_text=False, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 250, "speech_pad_ms": 100},
    )  # fmt: skip
    words = [
        [round(w.start, 3), round(w.end, 3), w.word.strip()] for s in segs for w in (s.words or [])
    ]
    jdump(p, {"model": WHISPER_MODEL, "words": words})
    log(f"{vid} words: {len(words)}")


# =====================================================================================
# derive: every number, from caches only
# =====================================================================================
def pct(xs, q):
    return float(np.percentile(xs, q)) if len(xs) else None


def runs_of(mask, hz, gap=0):
    """[(start_idx, end_idx_exclusive)] of True runs, merging gaps of <= gap samples."""
    out = []
    idx = np.flatnonzero(mask)
    if not len(idx):
        return out
    s = p = idx[0]
    for j in idx[1:]:
        if j - p > gap + 1:
            out.append((s, p + 1))
            s = j
        p = j
    out.append((s, p + 1))
    return out


def toks(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?", text.lower())


SHORT = set("a i is of to in on we if as at by or an be it so no do up my us he me vs".split())


def is_word(w):
    """A natural-language word, as opposed to a symbol, variable or number."""
    return w.isalpha() and (len(w) >= 3 or w in SHORT)


def content_tok(w):
    return len(w) >= 3 and w not in STOP and not w.isdigit()


def nearest(examples, target, n=3):
    """Timestamps of the n examples whose value is closest to target. examples: [(t, value)]."""
    return [round(t, 1) for t, _ in sorted(examples, key=lambda e: abs(e[1] - target))[:n]]


def same_pen(a, b):
    """Two Lab colours are shades of one pen: same hue if both saturated, similar lightness if both neutral."""
    ca, cb = math.hypot(a[1], a[2]), math.hypot(b[1], b[2])
    if ca >= 20 and cb >= 20:
        d = abs(math.degrees(math.atan2(a[2], a[1]) - math.atan2(b[2], b[1]))) % 360
        return min(d, 360 - d) < 20
    if ca < 20 and cb < 20:  # neutrals: light (white) or dim (grey); blends of white land in grey
        return (a[0] >= 80) == (b[0] >= 80)
    return float(np.linalg.norm(np.asarray(a) - np.asarray(b))) < 12


def palette_of(vid, key, bg_lab, minutes):
    """k-means in Lab on eroded-ink pixels of every keyframe -> pens with usage stats.
    Returns (pens, colour_switch) where colour_switch counts changes of the pen that new ink is in."""
    lab = key["lab"].astype(np.float32)
    if len(lab) < 200:
        return [], {"value": None, "t": []}
    w = key["weight"][key["idx"]]  # each sample stands for this many ink pixels
    rng = np.random.default_rng(0)
    fit = lab[rng.choice(len(lab), min(len(lab), 150_000), replace=False, p=w / w.sum())]
    cv2.setRNGSeed(0)
    _, _, centres = cv2.kmeans(fit, 8, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 0.2),
                               5, cv2.KMEANS_PP_CENTERS)  # fmt: skip
    # Anti-aliasing and compression blend every pen towards the background, so k-means finds
    # several shades per pen. Group shades; the shade farthest from the background is the pen.
    centres = sorted(centres, key=lambda c: -float(np.linalg.norm(c - bg_lab)))
    pens, group = [], np.zeros(len(centres), int)
    for i, c in enumerate(centres):
        for j, p in enumerate(pens):
            if same_pen(p, c):
                group[i] = j
                break
        else:
            group[i] = len(pens)
            pens.append(c)
    C = np.stack(centres)
    assign = np.concatenate([
        group[np.linalg.norm(lab[i : i + 200_000, None, :] - C[None], axis=2).argmin(1)] for i in range(0, len(lab), 200_000)
    ])  # fmt: skip
    n_key = len(key["t"])
    tot = w.sum()
    tot_text = (w * key["in_text"]).sum() or 1.0
    tot_new = (w * key["new"]).sum() or 1.0
    key_tot = np.bincount(key["idx"], weights=w, minlength=n_key)
    out = []
    for c, pen in enumerate(pens):
        m = assign == c
        per_key = np.bincount(key["idx"][m], weights=w[m], minlength=n_key)
        share_in_frame = per_key / np.maximum(key_tot, 1)
        present = (share_in_frame > 0.03) & (per_key > 40)
        ink_share = float(w[m].sum() / tot)
        if ink_share < 0.01:
            continue
        out.append({
            "lab": [round(float(x), 2) for x in pen],
            "hex": lab_to_hex(pen),
            "name": hue_name(pen),
            "chroma": round(float(math.hypot(pen[1], pen[2])), 1),
            "ink_share": round(ink_share, 4),
            "presence": round(float(present.mean()), 4),
            "text_share": round(float((w[m] * key["in_text"][m]).sum() / tot_text), 4),
            "new_share": round(float((w[m] * key["new"][m]).sum() / tot_new), 4),
            "share_when_present": round(float(np.median(share_in_frame[present])) if present.any() else 0.0, 4),
            "example_t": [round(float(t), 1) for t in key["t"][np.argsort(-share_in_frame * present)[:3]]],
        })  # fmt: skip
    # which pen is the new ink in, keyframe by keyframe -> how often the pen changes
    nw = key["new"]
    new_by = np.zeros((n_key, len(pens)))
    np.add.at(new_by, (key["idx"][nw], assign[nw]), w[nw])
    # >= 80 sampled pixels (320 at full size): more than a pointer coming to rest
    seq = [
        (float(key["t"][k]), int(new_by[k].argmax())) for k in range(n_key) if new_by[k].sum() >= 80
    ]
    sw = [t for (_, a), (t, b) in itertools.pairwise(seq) if a != b]
    switch = {
        "value": round(len(sw) / minutes, 2),
        "t": [round(t, 1) for t in sw[:: max(1, len(sw) // 3)][:3]],
    }
    return sorted(out, key=lambda d: -d["ink_share"]), switch


def add_window_examples(M, d):
    """Give rates and shares example timestamps: starts of the 3 one-minute windows whose own
    value is closest to the value for the whole video."""
    w0, w1 = d["win"]
    wins = [(float(a), min(a + 60.0, w1)) for a in np.arange(w0, w1, 60.0) if w1 - a >= 30]
    t, rows, ft = d["t"], d["rows"], d["frames_t"]
    kt, kw, kin = d["in_text"]

    def sel(x, times, a, b):
        x = np.asarray(x, float)[(times >= a) & (times < b)]
        x = x[~np.isnan(x)]
        return float(x.mean()) if len(x) else None

    def silence(a, b):
        return sum(g for s, g in d["pauses"] if a <= s < b)

    def n_words(a, b):
        return int(((d["words_t"] >= a) & (d["words_t"] < b)).sum())

    def shown(a, b):
        hits = [
            k in d["on_words"]
            for s, k in zip(d["words_t"], d["words"], strict=True)
            if a <= s < b and content_tok(k)
        ]
        return float(np.mean(hits)) if hits else None

    def ink_in_text(a, b):
        m = (kt >= a) & (kt < b)
        return float((kw[m] * kin[m]).sum() / kw[m].sum()) if kw[m].sum() > 0 else None

    def pause_change(a, b):
        hits = [x for (s, _), x in zip(d["pauses"], d["in_act"], strict=False) if a <= s < b]
        return float(np.mean(hits)) if hits else None

    fns = {
        "motion_fraction": lambda a, b: sel(d["active"], t, a, b),
        "build_time_fraction": lambda a, b: sel(d["build"], t, a, b),
        "morph_time_fraction": lambda a, b: sel(d["motion_only"], t, a, b),
        "background_share": lambda a, b: sel(rows[:, 8], t, a, b),
        "background_L_std": lambda a, b: sel(rows[:, 9], t, a, b),
        "no_new_content_holds_per_min": lambda a, b: sum(a <= s < b and x >= 2.0 for s, x in d["still"]) * 60 / (b - a),
        "no_new_content_time_fraction_2s": lambda a, b: sum(x for s, x in d["still"] if a <= s < b and x >= 2.0) / (b - a),
        "frozen_time_fraction_2s": lambda a, b: sum(x for s, x in d["frozen"] if a <= s < b and x >= 2.0) / (b - a),
        "small_mark_time_fraction": lambda a, b: sel(d["small"], t, a, b),
        "small_mark_in_no_new_content": lambda a, b: sel(d["small"][d["idle"]], t[d["idle"]], a, b),
        "wpm": lambda a, b: n_words(a, b) * 60 / (b - a),
        "articulation_wpm": lambda a, b: n_words(a, b) * 60 / max(b - a - silence(a, b), 1e-9),
        "pauses_per_min": lambda a, b: sum(a <= s < b for s, _ in d["pauses"]) * 60 / (b - a),
        "silence_fraction": lambda a, b: silence(a, b) / (b - a),
        "pauses_with_visual_change": pause_change,
        "text_present_fraction": lambda a, b: sel(d["tokens"] > 0, ft, a, b),
        "text_height_fraction": lambda a, b: sel(d["text_h"], ft, a, b),
        "ink_in_text_fraction": ink_in_text,
        "narration_shown_fraction": shown,
    }  # fmt: skip
    for key, fn in fns.items():
        if M[key]["value"] is None or M[key]["t"]:
            continue
        vals = [(a, v) for a, b in wins if (v := fn(a, b)) is not None]
        M[key]["t"] = nearest(vals, M[key]["value"])


def derive(vid, force=False):
    out_p = WORK / vid / "measure.json"
    if out_p.exists() and not force:
        return jload(out_p)
    d = WORK / vid
    S = jload(d / "series.json")
    rows = np.array(S["rows"], dtype=np.float64)
    hz = S["hz"]
    npx = S["analysis_px"]
    t, changed, ink, add = rows[:, 0], rows[:, 1], rows[:, 2], rows[:, 3]
    add5 = rows[:, 10]
    cuts = np.array(jload(d / "shots.json")["cuts_s"])
    words = jload(d / "words.json")["words"]
    ocr = jload(d / "ocr.json")
    key = dict(np.load(d / "key.npz"))
    # everything below is windowed by the words; only the keyframe pens need their own cut
    if end := end_s(vid):
        words = [w for w in words if w[1] <= end]
        n_frames = int((key["t"] < end).sum())
        keep = key["idx"] < n_frames
        for k in ("t", "weight", "core_frac"):
            key[k] = key[k][:n_frames]
        for k in ("idx", "lab", "new", "in_text"):
            key[k] = key[k][keep]

    # analysis window = the narrated span
    w0, w1 = words[0][0], words[-1][1]
    win = (t >= w0) & (t <= w1)
    minutes = (w1 - w0) / 60.0
    M = {"video_id": vid, "duration_s": S["duration_s"], "window_s": [round(w0, 2), round(w1, 2)]}

    # ---- shots / transitions --------------------------------------------------------
    cuts_in = cuts[(cuts >= w0) & (cuts <= w1)]
    near_cut = np.zeros(len(t), bool)
    for c in cuts:
        near_cut |= (t >= c - 0.25) & (t <= c + 0.45)
    bounds = np.concatenate([[w0], cuts_in, [w1]])
    shot_len = np.diff(bounds)
    M["cuts_per_min"] = {
        "value": round(len(cuts_in) / minutes, 3),
        "t": [round(float(c), 1) for c in cuts_in[:5]],
    }
    M["shot_len_median_s"] = {"value": round(float(np.median(shot_len)), 2),
                              "t": nearest(list(zip(bounds[:-1], shot_len, strict=True)), float(np.median(shot_len)))}  # fmt: skip

    # ---- new-element episodes ---------------------------------------------------------
    # Persistent new ink grouped across pen-up gaps. A small addition (pointer-sized) must still
    # be there 5 s later, otherwise it was a pointer coming to rest, not content.
    gap = round(EPISODE_GAP_S * hz)
    eps = []
    build = np.zeros(len(t), bool)
    for a, b in runs_of((add >= ADD_PX) & ~near_cut & win, hz, gap=gap):
        px = float(add[a:b].sum())
        if px < EPISODE_MIN_PX or (px < POINTER_FRAC * npx and add5[a:b].sum() < 0.5 * px):
            continue
        build[a:b] = add[a:b] >= ADD_PX
        dur = (b - a) / hz
        ia, ib = max(0, a - 2), min(len(t) - 1, b + int(hz) + 2)
        net = (ink[ib] - ink[ia]) * npx
        peak = float(add[a:b].max()) / px
        rate = px / npx / dur
        if net < 0.3 * px:
            kind = "move"  # ink relocated or replaced, canvas did not gain content
        elif dur >= 1.0 and rate < DRAW_RATE and peak < 0.5:
            kind = "drawn"  # slow sustained growth: a pen
        elif peak >= 0.7 or dur <= 0.4:
            kind = "pop"  # arrives in one step
        else:
            kind = "animated"  # fast sustained growth: an animation writes/fades it in
        eps.append({"t": round(float(t[a]), 2), "dur": round(dur, 2), "px": px, "kind": kind})

    # ---- states: building / motion / still -------------------------------------------
    motion = (changed >= MOTION_FRAC) & ~near_cut
    active = build | motion
    M["motion_fraction"] = {"value": round(float(active[win].mean()), 4), "t": []}
    M["build_time_fraction"] = {"value": round(float(build[win].mean()), 4), "t": []}
    still = [(t[a], (b - a) / hz) for a, b in runs_of(~active & win, hz) if (b - a) / hz >= 0.4]
    sd = [x[1] for x in still]
    M["no_new_content_hold_median_s"] = {
        "value": round(pct(sd, 50), 2),
        "t": nearest(still, pct(sd, 50)),
    }
    M["no_new_content_hold_p95_s"] = {
        "value": round(pct(sd, 95), 2),
        "t": nearest(still, pct(sd, 95)),
    }
    M["no_new_content_hold_max_s"] = {"value": round(max(sd), 2), "t": nearest(still, max(sd), 1)}
    M["no_new_content_holds_per_min"] = {
        "value": round(sum(x >= 2.0 for x in sd) / minutes, 2),
        "t": [],
    }
    M["no_new_content_time_fraction_2s"] = {
        "value": round(sum(x for x in sd if x >= 2.0) / (w1 - w0), 4),
        "t": [],
    }

    # "no new content" is not "frozen": a pen tip or pointer keeps moving during most such holds
    n_changed = changed * npx
    small = (n_changed > SMALL_MARK_PX) & (changed < MOTION_FRAC) & ~near_cut
    moving = build | (n_changed > SMALL_MARK_PX)
    frozen = [(t[a], (b - a) / hz) for a, b in runs_of(~moving & win, hz) if (b - a) / hz >= 0.4]
    fd = [x[1] for x in frozen] or [0.0]
    M["frozen_hold_p95_s"] = {"value": round(pct(fd, 95), 2), "t": nearest(frozen, pct(fd, 95))}
    M["frozen_time_fraction_2s"] = {
        "value": round(sum(x for x in fd if x >= 2.0) / (w1 - w0), 4),
        "t": [],
    }
    M["small_mark_time_fraction"] = {"value": round(float(small[win].mean()), 4), "t": []}
    M["small_mark_in_no_new_content"] = {
        "value": round(float(small[~active & win].mean()), 4),
        "t": [],
    }
    M["small_mark_near_spoken_text"], M["small_mark_near_other_text"] = mark_near_text(
        words, ocr, jload(d / "pointer.json")
    )

    new = [e for e in eps if e["kind"] != "move"]
    per_min = Counter(int((e["t"] - w0) // 60) for e in new)
    counts = [(w0 + 60 * m, per_min.get(m, 0)) for m in range(int(minutes))]
    M["new_elements_per_min"] = {"value": round(len(new) / minutes, 2),
                                 "t": nearest(counts, len(new) / minutes) if counts else []}  # fmt: skip
    tot_px = sum(e["px"] for e in new) or 1.0
    for kind in ("drawn", "animated", "pop"):
        ks = [e for e in new if e["kind"] == kind]
        M[f"ink_share_{kind}"] = {"value": round(sum(e["px"] for e in ks) / tot_px, 4),
                                  "t": [e["t"] for e in sorted(ks, key=lambda e: -e["px"])[:3]]}  # fmt: skip
    M["element_build_s_median"] = {"value": round(pct([e["dur"] for e in new], 50), 2),
                                   "t": nearest([(e["t"], e["dur"]) for e in new], pct([e["dur"] for e in new], 50))}  # fmt: skip
    in_ep = np.zeros(len(t), bool)
    for e in new:
        in_ep |= (t >= e["t"]) & (t <= e["t"] + e["dur"])
    # motion with no content gain = things moving / transforming (or a camera move)
    M["morph_time_fraction"] = {
        "value": round(float((motion & ~in_ep & win).mean() / max(win.mean(), 1e-9)), 4),
        "t": [],
    }
    morphs = [
        (t[a], (b - a) / hz)
        for a, b in runs_of(motion & ~in_ep & win, hz, gap=1)
        if (b - a) / hz >= 1.0
    ]
    M["morphs_per_min"] = {"value": round(len(morphs) / minutes, 2),
                           "t": [round(float(x[0]), 1) for x in sorted(morphs, key=lambda x: -x[1])[:3]]}  # fmt: skip

    # ---- accumulation: how long content piles up before the canvas is wiped ------------
    n2 = int(2 * hz)
    clears = [float(c) for c in cuts_in]
    for i in range(n2, len(t)):
        if win[i] and ink[i - n2 : i].max() >= 0.005 and ink[i] < 0.4 * ink[i - n2 : i].max():
            if not clears or min(abs(t[i] - c) for c in clears) > 3.0:
                clears.append(float(t[i]))
    clears.sort()
    seg = np.diff(np.concatenate([[w0], clears, [w1]]))
    M["seconds_between_clears"] = {"value": round(float(np.median(seg)), 1),
                                   "t": [round(c, 1) for c in clears[:5]]}  # fmt: skip
    M["clears_per_min"] = {
        "value": round(len(clears) / minutes, 3),
        "t": [round(c, 1) for c in clears[:5]],
    }
    M["longest_accumulation_s"] = {"value": round(float(seg.max()), 1),
                                   "t": [round(float(np.concatenate([[w0], clears])[seg.argmax()]), 1)]}  # fmt: skip
    M["ink_fraction_p95"] = {"value": round(pct(ink[win], 95), 4), "t": nearest(list(zip(t[win], ink[win], strict=True)), pct(ink[win], 95))}  # fmt: skip
    M["ink_fraction_median"] = {"value": round(pct(ink[win], 50), 4), "t": nearest(list(zip(t[win], ink[win], strict=True)), pct(ink[win], 50))}  # fmt: skip

    # ---- canvas -----------------------------------------------------------------------
    bg = np.median(rows[win][:, 5:8], axis=0)
    M["background_lab"] = [round(float(x), 2) for x in bg]
    M["background_hex"] = lab_to_hex(bg)
    M["background_share"] = {"value": round(float(np.median(rows[win][:, 8])), 4), "t": []}
    M["background_L_std"] = {"value": round(float(np.median(rows[win][:, 9])), 3), "t": []}
    stable = np.linalg.norm(rows[win][:, 5:8] - bg, axis=1) < 10
    M["background_constancy"] = {"value": round(float(stable.mean()), 4), "t": []}
    M["palette"], M["pen_switches_per_min"] = palette_of(vid, key, bg.astype(np.float32), minutes)
    M["pens_in_use"] = {
        "value": sum(c["ink_share"] >= 0.05 and c["chroma"] >= 20 for c in M["palette"]),
        "t": [
            c["example_t"][0] for c in M["palette"] if c["ink_share"] >= 0.05 and c["chroma"] >= 20
        ][:3],
    }

    # ---- on-screen text (OCR at 1 Hz) -------------------------------------------------
    heat = np.zeros((HEAT_ROWS, HEAT_COLS))
    wc, tc, area, heights, frames, frame_h = [], [], [], [], [], []
    for fr in ocr:
        if not (w0 <= fr["t"] <= w1):
            continue
        cover = np.zeros((90, 160), bool)
        n = n_tok = 0
        lines = []
        for text, conf, x, y, w, h in fr["boxes"]:
            tk = [k for k in toks(text)]
            if conf < 0.3 or not tk:
                continue
            n += sum(is_word(k) for k in tk)
            n_tok += len(tk)
            lines.append(tk)
            heights.append((h, len(tk)))
            cover[
                int(y * 90) : math.ceil((y + h) * 90), int(x * 160) : math.ceil((x + w) * 160)
            ] = True
        wc.append(n)
        tc.append(n_tok)
        hs_fr = [b[5] for b in fr["boxes"] if b[1] >= 0.3 and toks(b[0])]
        frame_h.append(float(np.median(hs_fr)) if hs_fr else np.nan)
        area.append(float(cover.mean()))
        heat += cover.reshape(HEAT_ROWS, 90 // HEAT_ROWS, HEAT_COLS, 160 // HEAT_COLS).mean(
            axis=(1, 3)
        )
        frames.append((fr["t"], lines))
    kt = [f[0] for f in frames]
    M["onscreen_words_median"] = {
        "value": float(np.median(wc)),
        "t": nearest(list(zip(kt, wc, strict=True)), float(np.median(wc))),
    }
    M["onscreen_words_p90"] = {
        "value": pct(wc, 90),
        "t": nearest(list(zip(kt, wc, strict=True)), pct(wc, 90)),
    }
    M["onscreen_tokens_median"] = {
        "value": float(np.median(tc)),
        "t": nearest(list(zip(kt, tc, strict=True)), float(np.median(tc))),
    }
    M["text_present_fraction"] = {"value": round(float(np.mean([n > 0 for n in tc])), 4), "t": []}
    M["text_area_fraction"] = {
        "value": round(float(np.median(area)), 4),
        "t": nearest(list(zip(kt, area, strict=True)), float(np.median(area))),
    }
    hs = np.repeat([h for h, _ in heights], [n for _, n in heights]) if heights else np.array([0.0])
    M["text_height_fraction"] = {"value": round(float(np.median(hs)), 4), "t": []}
    kw_ = key["weight"][key["idx"]]
    M["ink_in_text_fraction"] = {
        "value": round(float((kw_ * key["in_text"]).sum() / max(kw_.sum(), 1e-9)), 4),
        "t": [],
    }
    M["text_layout_heatmap"] = (heat / max(heat.sum(), 1e-9)).round(4).tolist()

    # ---- text <-> narration -----------------------------------------------------------
    spoken = [(s, k) for s, _, w in words for k in toks(w)]
    sp_w = [k for _, k in spoken]
    sp_bi = {}
    for (s, a), (_, b) in itertools.pairwise(spoken):
        sp_bi.setdefault((a, b), []).append(s)
    sp_uni = {}
    for s, a in spoken:
        sp_uni.setdefault(a, []).append(s)

    def said(times, at):
        return [s for s in times if abs(s - at) <= OVERLAP_WINDOW_S]

    seen_u, seen_b = {}, {}
    hit_u = tot_u = hit_b = tot_b = 0
    bigram_t = []
    leads = []
    for j in range(1, len(frames) - 1):
        tj, lines = frames[j]
        now_u = Counter(k for ln in lines for k in ln if content_tok(k))
        now_b = Counter(
            b for ln in lines for b in itertools.pairwise(ln) if b[0].isalpha() and b[1].isalpha()
        )
        prev_u = {k for ln in frames[j - 1][1] for k in ln}
        nxt_u = {k for ln in frames[j + 1][1] for k in ln}
        prev_b = {b for ln in frames[j - 1][1] for b in itertools.pairwise(ln)}
        nxt_b = {b for ln in frames[j + 1][1] for b in itertools.pairwise(ln)}
        for k in now_u:  # first appearance that persists into the next keyframe
            if k in prev_u or k not in nxt_u or tj - seen_u.get(k, -1e9) < 30:
                continue
            seen_u[k] = tj
            tot_u += 1
            onset = tj - KEY_EVERY_S / 2  # appeared somewhere in the last keyframe interval
            s = said(
                sp_uni.get(k, []) + sp_uni.get(k + "s", []) + sp_uni.get(k.removesuffix("s"), []),
                onset,
            )
            if s:
                hit_u += 1
                leads.append((tj, min(s, key=lambda x: abs(x - onset)) - onset))
        for b in now_b:
            if b in prev_b or b not in nxt_b or tj - seen_b.get(b, -1e9) < 30:
                continue
            seen_b[b] = tj
            tot_b += 1
            if said(sp_bi.get(b, []), tj):
                hit_b += 1
                bigram_t.append(tj)
    M["text_narration_overlap"] = {
        "value": round(hit_u / tot_u, 4) if tot_u else None,
        "n": tot_u,
        "t": [round(x[0], 1) for x in leads[:3]],
    }
    M["text_narration_overlap_bigram"] = {
        "value": round(hit_b / tot_b, 4) if tot_b else None,
        "n": tot_b,
        "t": [round(x, 1) for x in bigram_t[:: max(1, len(bigram_t) // 3)][:3]],
    }
    lv = [x[1] for x in leads]
    M["text_lead_s"] = {"value": round(float(np.median(lv)), 2) if len(lv) >= 8 else None, "n": len(lv),
                        "iqr": [round(pct(lv, 25), 2), round(pct(lv, 75), 2)] if len(lv) >= 8 else None,
                        "t": nearest(leads, float(np.median(lv))) if len(lv) >= 8 else []}  # fmt: skip
    on_words = {k for _, lines in frames for ln in lines for k in ln}
    sp_content = [k for k in sp_w if content_tok(k)]
    M["narration_shown_fraction"] = {
        "value": round(sum(k in on_words for k in sp_content) / max(1, len(sp_content)), 4),
        "t": [],
    }

    # ---- delivery ---------------------------------------------------------------------
    # word rate from the corpus transcript; the ASR is used for pause timing only
    ctoks = corpus_tokens(vid)
    ct, lost, missed = align_corpus(words, ctoks)
    gaps = [(words[i][1], words[i + 1][0] - words[i][1], i in lost) for i in range(len(words) - 1)]
    pauses = [g[:2] for g in gaps if g[1] >= PAUSE_MIN_S and not g[2]]
    flagged = [g[:2] for g in gaps if g[1] >= PAUSE_MIN_S and g[2]]
    M["pauses_with_lost_speech"] = {
        "value": round(len(flagged) / max(1, len(flagged) + len(pauses)), 4),
        "t": [round(float(g[0]), 1) for g in flagged[:3]],
    }
    M["asr_missed_word_share"] = {
        "value": round(missed, 4),
        "t": [round(float(g[0]), 1) for g in flagged[:3]],
    }
    pv = [g[1] for g in pauses]
    n_words = len(ctoks)
    M["wpm"] = {"value": round(n_words / minutes, 1), "t": []}
    M["articulation_wpm"] = {"value": round(n_words / ((w1 - w0 - sum(pv)) / 60.0), 1), "t": []}
    win_wpm = []
    for m in range(int(minutes)):
        a = w0 + 60 * m
        win_wpm.append((a, int(((ct >= a) & (ct < a + 60)).sum())))
    M["wpm_minute_p10"] = {
        "value": pct([x[1] for x in win_wpm], 10),
        "t": nearest(win_wpm, pct([x[1] for x in win_wpm], 10) or 0, 1),
    }
    M["wpm_minute_p90"] = {
        "value": pct([x[1] for x in win_wpm], 90),
        "t": nearest(win_wpm, pct([x[1] for x in win_wpm], 90) or 0, 1),
    }
    M["pause_s"] = {"value": round(pct(pv, 50), 2), "t": nearest(pauses, pct(pv, 50))}
    M["pause_p90_s"] = {"value": round(pct(pv, 90), 2), "t": nearest(pauses, pct(pv, 90))}
    M["pause_max_s"] = {"value": round(max(pv), 2), "t": nearest(pauses, max(pv), 1)}
    M["pauses_per_min"] = {"value": round(len(pv) / minutes, 2), "t": []}
    M["long_pauses_per_min"] = {"value": round(sum(x >= 1.0 for x in pv) / minutes, 2),
                                "t": [round(g[0], 1) for g in pauses if g[1] >= 1.0][:5]}  # fmt: skip
    M["silence_fraction"] = {"value": round(sum(pv) / (w1 - w0), 4), "t": []}
    hist_edges = [0.25, 0.5, 1.0, 2.0, 4.0, 1e9]
    M["pause_histogram"] = {f"{a}-{b if b < 1e8 else 'inf'}s": int(sum(a <= x < b for x in pv))
                            for a, b in itertools.pairwise(hist_edges)}  # fmt: skip
    # does speech stop while the canvas changes? (share of pause time with building/motion)
    act_t = t[active]
    in_act = (
        [np.any(np.abs(act_t - (s + g / 2)) <= max(g / 2, 0.2)) for s, g in pauses]
        if len(act_t)
        else []
    )
    M["pauses_with_visual_change"] = {
        "value": round(float(np.mean(in_act)), 4) if in_act else None,
        "t": [],
    }

    add_window_examples(M, {
        "win": (w0, w1), "t": t, "active": active, "build": build, "motion_only": motion & ~in_ep,
        "rows": rows, "still": still, "words_t": ct, "words": ctoks, "on_words": on_words,
        "frozen": frozen, "small": small, "idle": ~active,
        "pauses": pauses, "in_act": in_act, "frames_t": np.array(kt), "tokens": np.array(tc),
        "text_h": np.array(frame_h), "in_text": (key["t"][key["idx"]], kw_, key["in_text"]),
    })  # fmt: skip

    # onsets used later to re-anchor the video model's event times
    onsets = sorted(
        {round(float(t[a]), 2) for a, _ in runs_of(active & win, hz, gap=2)} | {e["t"] for e in eps}
    )
    jdump(d / "onsets.json", onsets)
    jdump(d / "episodes.json", eps)
    jdump(out_p, M)
    return M


# =====================================================================================
# gemini: one native-video pass per source
# =====================================================================================
DEVICES = ["circling", "underline", "arrow", "colour_change", "zoom", "cursor_pointing", "highlight_flash",
           "box_or_bracket", "dimming_others", "motion_draws_eye", "label_callout", "other"]  # fmt: skip
MOVES = ["write_text_or_equation_stepwise", "draw_diagram_live", "annotate_existing", "label_parts",
         "transform_object", "animate_process", "reveal_next_item", "build_graph_or_plot", "zoom_into_detail",
         "side_by_side_comparison", "worked_numeric_example", "insert_picture", "text_card",
         "clear_and_restart", "onscreen_character_aside", "other"]  # fmt: skip
EXCLUDED_MOVES = {"onscreen_character_aside"}  # characters are never copied


def _ts(desc):
    return {"type": "string", "description": desc + " as MM:SS"}


GEMINI_SCHEMA = {
    "type": "object",
    "required": [
        "build_mode",
        "build_mode_shares",
        "build_mode_reason",
        "canvas",
        "attention_devices",
        "camera",
        "visual_moves",
        "speech_visual_pairs",
    ],
    "properties": {
        "build_mode": {
            "type": "string",
            "enum": ["drawn_live", "progressive_reveal", "prebuilt_morph", "static_slides"],
        },
        "build_mode_shares": {
            "type": "object",
            "description": "Share of lesson time in each mode; the four sum to 1.",
            "required": ["drawn_live", "progressive_reveal", "prebuilt_morph", "static_slides"],
            "properties": {
                k: {"type": "number"}
                for k in ["drawn_live", "progressive_reveal", "prebuilt_morph", "static_slides"]
            },
        },
        "build_mode_reason": {"type": "string"},
        "canvas": {
            "type": "object",
            "required": [
                "accumulates",
                "clear_behaviour",
                "background",
                "default_ink_colour",
                "emphasis_colour",
                "colour_usage",
            ],
            "properties": {
                "accumulates": {
                    "type": "boolean",
                    "description": "True if marks stay and pile up on one canvas for minutes.",
                },
                "clear_behaviour": {
                    "type": "string",
                    "enum": [
                        "never_clears",
                        "scrolls_to_fresh_area",
                        "clears_between_ideas",
                        "cuts_between_scenes",
                    ],
                },
                "background": {
                    "type": "string",
                    "description": "Plain colour words, e.g. 'flat black'.",
                },
                "default_ink_colour": {"type": "string", "description": "One plain colour word."},
                "emphasis_colour": {
                    "type": "string",
                    "description": "One plain colour word for the colour that marks the thing to watch, or 'none'.",
                },
                "colour_usage": {
                    "type": "string",
                    "description": "One sentence on what a change of colour means here.",
                },
            },
        },
        "attention_devices": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["device", "frequency", "count_estimate", "examples"],
                "properties": {
                    "device": {"type": "string", "enum": DEVICES},
                    "frequency": {"type": "string", "enum": ["rare", "occasional", "frequent"]},
                    "count_estimate": {"type": "integer"},
                    "examples": {"type": "array", "items": _ts("When it happens")},
                    "note": {"type": "string"},
                },
            },
        },
        "camera": {
            "type": "object",
            "required": ["behaviour", "zoom_used", "pan_or_scroll_used", "notes"],
            "properties": {
                "behaviour": {
                    "type": "string",
                    "enum": [
                        "static",
                        "occasional_pan_or_scroll",
                        "frequent_pan_zoom",
                        "cuts_between_layouts",
                    ],
                },
                "zoom_used": {"type": "boolean"},
                "pan_or_scroll_used": {"type": "boolean"},
                "notes": {"type": "string"},
            },
        },
        "visual_moves": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "start", "end", "description"],
                "properties": {
                    "label": {"type": "string", "enum": MOVES},
                    "start": _ts("Start"),
                    "end": _ts("End"),
                    "description": {
                        "type": "string",
                        "description": "Technique only, subject-neutral, under 20 words.",
                    },
                },
            },
        },
        "speech_visual_pairs": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["spoken_phrase", "spoken_at", "visual_event", "visual_at"],
                "properties": {
                    "spoken_phrase": {
                        "type": "string",
                        "description": "3-8 consecutive words, verbatim, in which the narrator first names the element.",
                    },
                    "spoken_at": _ts("When the first word of the phrase is spoken"),
                    "visual_event": {
                        "type": "string",
                        "description": "What appears or changes, under 12 words.",
                    },
                    "visual_at": _ts("When that element first starts to appear or change"),
                },
            },
        },
    },
}

GEMINI_PROMPT = """You are analysing HOW an educational video is put together visually, not what it teaches.
Watch the whole video (frames and audio) and fill the JSON schema.

Rules
- Describe abstract technique only. Never name or describe the presenter, the channel, any brand, logo,
  recurring character or typeface. Say "the narrator".
- build_mode: drawn_live = marks appear stroke by stroke as if a hand is writing; progressive_reveal =
  finished items appear one after another; prebuilt_morph = prepared objects animate, move and transform into
  each other; static_slides = finished frames that mostly sit still.
- attention_devices: only devices you actually see; give 2-5 example times each.
- visual_moves: 15-30 moves covering the whole lesson in order, each with start and end time.
- speech_visual_pairs: 20-30 pairs spread evenly over the whole lesson. Pick moments where one specific new
  element appears (or one existing element changes) AND the narrator names it. Quote the naming words exactly
  as spoken. Give both times as precisely as you can; they are often 1-3 seconds apart, in either order.
- All times are MM:SS from the start of the file.
"""


def mmss(s):
    try:
        parts = [float(x) for x in str(s).strip().split(":")]
    except ValueError:
        return None
    return sum(p * 60**i for i, p in enumerate(reversed(parts)))


def gemini_client():
    from dotenv import load_dotenv
    from google import genai

    load_dotenv(ROOT / ".env")
    return genai.Client(api_key=os.environ["GOOGLE_API_KEY"])


def stage_gemini(vid, model, force=False, resolution="high", thinking=None):
    out_p = WORK / vid / f"gemini_{model}.json"
    if out_p.exists() and not force:
        return jload(out_p)
    client = gemini_client()
    fcache = WORK / vid / "gemini_file.json"
    f = None
    if fcache.exists():
        try:
            f = client.files.get(name=jload(fcache)["name"])
        except Exception:
            f = None
    if f is None or (f.state and f.state.name == "FAILED"):
        f = client.files.upload(
            file=str(video_path(vid)), config={"mime_type": "video/mp4", "display_name": "source"}
        )
        jdump(fcache, {"name": f.name})
    while not f.state or f.state.name != "ACTIVE":
        if f.state and f.state.name == "FAILED":
            sys.exit(f"{vid}: Files API processing failed")
        time.sleep(5)
        f = client.files.get(name=f.name)
    kw = {}
    if thinking:
        kw["generation_config"] = {"thinking_level": thinking}
    processing = {"type": "static", "fps": 1.0}
    if end := end_s(vid):
        processing["end_offset"] = f"{end:g}s"
    t0 = time.time()
    it = client.interactions.create(
        model=model,
        input=[
            {
                "type": "video",
                "uri": f.uri,
                "mime_type": "video/mp4",
                "resolution": resolution,
                "processing": processing,
            },
            {"type": "text", "text": GEMINI_PROMPT},
        ],
        response_format={"type": "text", "mime_type": "application/json", "schema": GEMINI_SCHEMA},
        store=False,
        # One request, bounded: no silent continuation hops (each hop re-bills the whole video).
        automatic_continuation=False,
        timeout=GEMINI_TIMEOUT_S,
        **kw,
    )
    if it.status != "completed":
        sys.exit(f"{vid}: {model} returned status {it.status}")
    data = json.loads(it.output_text)
    u = it.usage
    by_mod = {m.modality: m.tokens for m in (u.input_tokens_by_modality or [])}
    p_vid, p_aud, p_out = PRICES.get(model, (0, 0, 0))
    audio_in = by_mod.get("audio", 0) or 0
    out_tok = (u.total_output_tokens or 0) + (u.total_thought_tokens or 0)
    usage = {
        "video_id": vid, "model": model, "when": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t0, 1),
        "input_tokens": u.total_input_tokens, "input_by_modality": by_mod, "output_tokens": u.total_output_tokens,
        "thought_tokens": u.total_thought_tokens, "resolution": resolution,
        "usd": round(((u.total_input_tokens or 0) - audio_in) * p_vid / 1e6 + audio_in * p_aud / 1e6 + out_tok * p_out / 1e6, 4),
    }  # fmt: skip
    with open(WORK / "_usage.jsonl", "a") as fh:
        fh.write(json.dumps(usage) + "\n")
    data["_usage"] = usage
    jdump(out_p, data)
    log(f"{vid} gemini {model}: in={usage['input_tokens']} out={usage['output_tokens']} "
        f"thought={usage['thought_tokens']} ${usage['usd']}")  # fmt: skip
    return data


def find_phrase(words, phrase, near):
    """Start time of `phrase` in the word-timestamp list, searched within +-20 s of `near`."""
    target = toks(phrase)
    if not target or (len(target) == 1 and len(target[0]) < 4) or near is None:
        return None
    idx = [i for i, w in enumerate(words) if abs(w[0] - near) <= 20]
    if not idx:
        return None
    cand = [(words[i][0], toks(words[i][2])) for i in idx]
    flat = [(s, k) for s, ks in cand for k in ks]
    best = (0.0, None)
    for i in range(len(flat) - len(target) + 1):
        window = [k for _, k in flat[i : i + len(target)]]
        r = difflib.SequenceMatcher(None, window, target).ratio()
        score = r - abs(flat[i][0] - near) / 2000.0  # tie-break by closeness
        if r >= 0.7 and score > best[0]:
            best = (score, flat[i][0])
    return best[1]


def visual_lead(vid, g):
    """(spoken phrase time from word timestamps) - (visual onset from frame differencing)."""
    words = jload(WORK / vid / "words.json")["words"]
    onsets = np.array(jload(WORK / vid / "onsets.json"))
    out = []
    for p in g.get("speech_visual_pairs", []):
        ts, tv = mmss(p.get("spoken_at")), mmss(p.get("visual_at"))
        if ts is None or tv is None:
            continue
        said = find_phrase(words, p.get("spoken_phrase", ""), ts)
        if said is None or not len(onsets):
            continue
        # the model reports whole seconds; snap to the nearest measured onset within 2.5 s
        j = np.abs(onsets - (tv + 0.5)).argmin()
        if abs(onsets[j] - (tv + 0.5)) > 2.5:
            continue
        out.append(
            {
                "t": round(float(onsets[j]), 2),
                "lead": round(float(said - onsets[j]), 2),
                "model_gap": ts - tv,
            }
        )
    return out


def compare_models(vid, a, b):
    ga, gb = jload(WORK / vid / f"gemini_{a}.json"), jload(WORK / vid / f"gemini_{b}.json")
    da = {d["device"] for d in ga["attention_devices"] if d["device"] != "other"}
    db = {d["device"] for d in gb["attention_devices"] if d["device"] != "other"}
    ma, mb = (
        Counter(m["label"] for m in ga["visual_moves"]),
        Counter(m["label"] for m in gb["visual_moves"]),
    )
    la, lb = [x["lead"] for x in visual_lead(vid, ga)], [x["lead"] for x in visual_lead(vid, gb)]
    top = lambda c: {k for k, _ in c.most_common(4)}  # noqa: E731
    res = {
        "video_id": vid, "models": [a, b],
        "build_mode": [ga["build_mode"], gb["build_mode"]],
        "accumulates": [ga["canvas"]["accumulates"], gb["canvas"]["accumulates"]],
        "clear_behaviour": [ga["canvas"]["clear_behaviour"], gb["canvas"]["clear_behaviour"]],
        "camera": [ga["camera"]["behaviour"], gb["camera"]["behaviour"]],
        "emphasis_colour": [ga["canvas"]["emphasis_colour"], gb["canvas"]["emphasis_colour"]],
        "devices": [sorted(da), sorted(db)],
        "devices_jaccard": round(len(da & db) / max(1, len(da | db)), 2),
        "frequent_devices": [sorted(d["device"] for d in g["attention_devices"] if d["frequency"] == "frequent") for g in (ga, gb)],
        "top_moves": [sorted(top(ma)), sorted(top(mb))],
        "top_moves_jaccard": round(len(top(ma) & top(mb)) / max(1, len(top(ma) | top(mb))), 2),
        "n_moves": [sum(ma.values()), sum(mb.values())],
        "visual_lead_median_s": [round(statistics.median(x), 2) if x else None for x in (la, lb)],
        "visual_lead_n": [len(la), len(lb)],
        "usd": [ga["_usage"]["usd"], gb["_usage"]["usd"]],
    }  # fmt: skip
    res["agree"] = bool(
        res["build_mode"][0] == res["build_mode"][1]
        and res["accumulates"][0] == res["accumulates"][1]
        and res["devices_jaccard"] >= 0.5
        and res["top_moves_jaccard"] >= 0.5
        and (
            None in res["visual_lead_median_s"]
            or abs(res["visual_lead_median_s"][0] - res["visual_lead_median_s"][1]) <= 0.75
        )
    )
    jdump(WORK / f"_compare_{vid}.json", res)
    return res


# =====================================================================================
# pack + report
# =====================================================================================
def stat(per_video, key, digits=2, extra=None):
    vals = {v: m[key]["value"] for v, m in per_video.items() if m[key]["value"] is not None}
    ex = [{"video_id": v, "t": t} for v, m in per_video.items() for t in m[key].get("t", [])[:2]]
    if not vals:
        return {"median": None, "range": None, "per_video": {}, "examples": [], "unreliable": True}
    out = {
        "median": round(statistics.median(vals.values()), digits),
        "range": [round(min(vals.values()), digits), round(max(vals.values()), digits)],
        "per_video": {v: round(x, digits) for v, x in vals.items()},
        "examples": ex[:12],
    }
    if extra:
        out.update(extra)
    return out


def merge_palette(per_video):
    """Merge per-video pens into a teacher palette; keep pens seen in at least half the videos."""
    groups = []
    for vid, m in per_video.items():
        for c in m["palette"]:
            lab = np.array(c["lab"])
            for g in groups:
                if same_pen(g["lab"], lab):
                    w = sum(x["ink_share"] for x in g["members"].values())
                    g["lab"] = (g["lab"] * w + lab * c["ink_share"]) / (w + c["ink_share"])
                    if vid in g["members"]:  # two shades in one video: add shares
                        o = g["members"][vid]
                        for k in ("ink_share", "text_share", "new_share"):
                            o[k] = round(o[k] + c[k], 4)
                        o["presence"] = max(o["presence"], c["presence"])
                    else:
                        g["members"][vid] = dict(c)
                    break
            else:
                groups.append({"lab": lab, "members": {vid: dict(c)}})
    n = len(per_video)
    out = []
    for g in groups:
        if len(g["members"]) < max(2, math.ceil(n / 2)):
            continue

        def st(k, g=g):  # videos without the pen count as 0
            vals = [g["members"].get(v, {}).get(k, 0.0) for v in per_video]
            return {
                "median": round(statistics.median(vals), 4),
                "range": [round(min(vals), 4), round(max(vals), 4)],
            }

        used = [c["share_when_present"] for c in g["members"].values()]
        out.append({
            "hex": lab_to_hex(g["lab"]), "name": hue_name(g["lab"]), "lab": [round(float(x), 1) for x in g["lab"]],
            "chroma": round(float(math.hypot(g["lab"][1], g["lab"][2])), 1),
            "videos": len(g["members"]),
            "ink_share": st("ink_share"), "presence": st("presence"), "text_share": st("text_share"),
            "share_when_present": {"median": round(statistics.median(used), 4), "range": [min(used), max(used)]},
            "top_text_pen_in": sum(c["text_share"] >= max(x["text_share"] for x in m["palette"])
                                   for v, m in per_video.items() if (c := g["members"].get(v))),
            "examples": [{"video_id": v, "t": c["example_t"][0]} for v, c in g["members"].items() if c["example_t"]][:4],
        })  # fmt: skip
    return sorted(out, key=lambda c: -c["ink_share"]["median"])


FAMILY = {"purple": "purple", "magenta": "purple", "pink": "purple", "violet": "purple", "blue": "blue", "cyan": "blue",
          "teal": "blue", "turquoise": "blue", "yellow": "yellow", "gold": "yellow", "orange": "red", "red": "red",
          "green": "green", "lime": "green", "white": "white", "grey": "grey", "gray": "grey", "brown": "red"}  # fmt: skip


def family(text):
    return next((fam for word, fam in FAMILY.items() if word in str(text).lower()), None)


def assign_roles(palette, n_videos, model_default=(), model_emphasis=()):
    """Roles from usage, not from looks.
    default_ink    = the pen most of the on-screen words are written in (text share, then ink share)
    thing_to_watch = the saturated pen that is on screen often but never covers much when it is:
                     chroma x presence / share-of-ink-when-present
    secondary      = every other recurring pen
    Each role carries how stable it is across videos and whether the video model named the same hue.
    """
    if not palette:
        return palette, {}
    for c in palette:
        c["role"] = "secondary"
    default = max(
        palette, key=lambda c: c["text_share"]["median"] + 0.25 * c["ink_share"]["median"]
    )
    default["role"] = "default_ink"

    def score(c):
        return c["chroma"] * c["presence"]["median"] / max(c["share_when_present"]["median"], 0.02)

    chromatic = sorted(
        (c for c in palette if c is not default and c["chroma"] >= 40), key=score, reverse=True
    )
    conf = {
        "default_ink": {
            "top_text_pen_in_videos": f"{default['top_text_pen_in']}/{n_videos}",
            "video_model_named_same_hue_in": f"{sum(family(x) == family(default['name']) for x in model_default)}/{len(model_default)}",
        }
    }
    if chromatic:
        acc = chromatic[0]
        acc["role"] = "thing_to_watch"
        agree = sum(family(x) == family(acc["name"]) for x in model_emphasis)
        runner = score(chromatic[1]) if len(chromatic) > 1 else 0.0
        stable = (
            acc["videos"] == n_videos
            and agree * 2 > len(model_emphasis)
            and score(acc) >= 1.5 * runner
        )
        conf["thing_to_watch"] = {
            "score": round(score(acc), 1), "runner_up_score": round(runner, 1), "in_videos": f"{acc['videos']}/{n_videos}",
            "video_model_named_same_hue_in": f"{agree}/{len(model_emphasis)}",
            "confidence": "high" if stable else "low",
            "note": "one fixed emphasis colour" if stable else
                    "no single fixed emphasis colour across videos: pens rotate, and what marks the thing to watch "
                    "is a switch to a pen not used for the surrounding marks",
        }  # fmt: skip
    return palette, conf


def vote(values):
    c = Counter(values)
    top, n = c.most_common(1)[0]
    return top, n / len(values)


def banned_terms():
    """Regex over BANNED plus every teacher id and display name, names matched as whole words."""
    files = sorted((Path(__file__).resolve().parent / "teachers").glob("*.json"))
    if not files:
        sys.exit("teachers/*.json not found: cannot check packs for teacher names")
    names = [n for f in files for n in jload(f)["display_names_to_mask"]] + [
        f.stem for f in files if f.stem != "lecturer"
    ]
    parts = [r"\b" + r"\s*".join(map(re.escape, n.split())) + r"\b" for n in names]
    return re.compile("|".join(parts + [re.escape(t) for t in BANNED]), re.IGNORECASE)


def scrub(obj, path=""):
    """List every string in the pack that names the teacher, a brand, a character or a font."""
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            hits += scrub(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits += scrub(v, f"{path}[{i}]")
    elif isinstance(obj, str) and not path.endswith(".video_id"):
        hits += [(path, m.group(0)) for m in banned_terms().finditer(obj)]
    return hits


UNUSABLE = {
    "rhythm.visual_lead_s": "pairs picked by the video model at whole seconds; signs disagree",
    "rhythm.text_lead_s": "handwriting is readable only once finished; few matched words",
    "build.seconds_between_clears": "scrolls and spinning plots read as clears, real wipes are missed",
    "build.longest_accumulation_s": "depends on the same clear detection",
    "build.cuts_per_min": "scrolls and rotating plots are detected as cuts",
    "build.shot_len_s": "depends on the same cut detection",
    "build.clear_behaviour": "video model said never_clears where a full wipe exists",
}
UNSTABLE = {
    "canvas.palette": "role assignment changes with the set of videos",
    "canvas.role_confidence": "describes the unstable role assignment",
}
MODEL_JUDGED = {
    "build.mode",
    "build.mode_agreement_across_videos",
    "build.accumulates",
    "build.accumulates_agreement_across_videos",
    "build.accumulates_vote",
    "build.clear_behaviour",
    "attention",
    "visual_moves",
    "rhythm.visual_lead_s",
}  # fmt: skip  (plus camera.*)
NOT_FIELDS = ("schema", "source_videos", "corpus", "evidence", "provenance", "fields")


def field_paths(o, path=""):
    """(path, value) for every field of a pack; a stat block or a list counts as one field."""
    if path in NOT_FIELDS:
        return
    if isinstance(o, dict) and "median" not in o and path != "text.layout_heatmap":
        for k, v in o.items():
            yield from field_paths(v, f"{path}.{k}" if path else k)
    else:
        yield path, o


def field_quality(pack, n_videos):
    """Source and reliability of every field. Stat fields are stable when the per-video spread is
    within half the median (or 0.05) and every video has a value; model labels need every video
    to agree. UNUSABLE and UNSTABLE override."""
    drawn = pack["build"]["mode_evidence_measured"]["ink_share_drawn"]["median"]
    morphs = pack["build"]["mode_evidence_measured"]["morphs_per_min"]["median"]
    mode_ok = {"drawn_live": drawn > 0.5, "prebuilt_morph": drawn < 0.2 and morphs > 1}.get(
        pack["build"]["mode"], False
    )
    agreement = {
        "build.mode": pack["build"]["mode_agreement_across_videos"],
        "build.accumulates": pack["build"]["accumulates_agreement_across_videos"],
        "camera.behaviour": pack["camera"].get("agreement_across_videos"),
    }
    out = {}
    for path, v in field_paths(pack):
        source = (
            "model_judged" if path in MODEL_JUDGED or path.startswith("camera.") else "measured"
        )
        why = None
        if path == "build.mode" and mode_ok:
            source, why = (
                "model_judged_checked",
                "agrees with measured drawn-ink share and morph rate",
            )
        if isinstance(v, dict) and "median" in v:
            r = v.get("range")
            stable = (
                bool(r)
                and len(v["per_video"]) == n_videos
                and r[1] - r[0] <= max(0.5 * abs(v["median"]), 0.05)
            )
        elif path == "visual_moves":
            stable = bool(v) and v[0]["videos"] == n_videos
        elif path == "attention":
            stable = bool(v) and all(a["videos"] >= n_videos - 1 for a in v)
        elif path.startswith("camera.") or path.startswith("build."):
            share = agreement.get(
                path, agreement["camera.behaviour"] if path.startswith("camera.") else 1.0
            )
            stable = share == 1.0
        else:
            stable = True
        reliability = "stable" if stable else "unstable"
        if path in UNSTABLE:
            reliability, why = "unstable", UNSTABLE[path]
        if path in UNUSABLE:
            reliability, why = "unusable", UNUSABLE[path]
        out[path] = {"source": source, "reliability": reliability} | ({"why": why} if why else {})
    out["attention[].per_min_estimate"] = {"source": "model_judged", "reliability": "unusable",
                                           "why": "model counts, not measured"}  # fmt: skip
    return out


def build_pack(teacher, vids, model):
    per = {v: derive(v) for v in vids}
    G = {
        v: jload(WORK / v / f"gemini_{model}.json")
        for v in vids
        if (WORK / v / f"gemini_{model}.json").exists()
    }
    S = lambda k, d=2, **kw: stat(per, k, d, kw or None)  # noqa: E731

    palette, role_conf = assign_roles(
        merge_palette(per), len(vids),
        [g["canvas"]["default_ink_colour"] for g in G.values()], [g["canvas"]["emphasis_colour"] for g in G.values()],
    )  # fmt: skip
    bg_lab = np.median([m["background_lab"] for m in per.values()], axis=0)
    bg_std = S("background_L_std", 3)
    texture = "flat" if bg_std["median"] < 1.5 else "textured"

    # ---- video-model fields: vote across videos, keep per-video answers -----------------
    pack_g = {}
    lead = {}
    if G:
        mode, share = vote([g["build_mode"] for g in G.values()])
        acc, acc_share = vote([g["canvas"]["accumulates"] for g in G.values()])
        cam, cam_share = vote([g["camera"]["behaviour"] for g in G.values()])
        zoom = sum(bool(g["camera"]["zoom_used"]) for g in G.values())
        pan = sum(bool(g["camera"]["pan_or_scroll_used"]) for g in G.values())
        clear, _ = vote([g["canvas"]["clear_behaviour"] for g in G.values()])
        dev = {}
        for v, g in G.items():
            mins = (per[v]["window_s"][1] - per[v]["window_s"][0]) / 60
            for d in g["attention_devices"]:
                if d["device"] == "other":
                    continue
                e = dev.setdefault(d["device"], {"freq": [], "rate": {}, "ex": []})
                e["freq"].append(d["frequency"])
                e["rate"][v] = round(d.get("count_estimate", 0) / mins, 2)
                e["ex"] += [
                    {"video_id": v, "t": mmss(x)}
                    for x in d.get("examples", [])[:2]
                    if mmss(x) is not None
                ]
        attention = []
        for name, e in sorted(dev.items(), key=lambda kv: -len(kv[1]["freq"])):
            if len(e["freq"]) < 2:  # seen once is not a habit; the count says how common it is
                continue
            rates = [e["rate"].get(v, 0.0) for v in G]
            attention.append({
                "device": name, "frequency": vote(e["freq"])[0], "videos": len(e["freq"]), "of_videos": len(G),
                "per_min_estimate": {"median": round(statistics.median(rates), 2), "range": [min(rates), max(rates)],
                                     "source": "video model count / minutes; an estimate, not a measurement"},
                "examples": e["ex"][:6],
            })  # fmt: skip
        moves = Counter()
        move_ex = {}
        total_s = 0.0
        for v, g in G.items():
            for m in g["visual_moves"]:
                a, b = mmss(m["start"]), mmss(m["end"])
                if a is None or b is None or m["label"] in EXCLUDED_MOVES or m["label"] == "other":
                    continue
                if not (per[v]["window_s"][0] <= a <= per[v]["window_s"][1]) or scrub(
                    m["description"]
                ):
                    continue  # outside the narrated lesson, or a brand item (intro card, credits)
                moves[m["label"]] += max(1.0, b - a)
                total_s += max(1.0, b - a)
                move_ex.setdefault(m["label"], []).append({"video_id": v, "t": a})
        visual_moves = [
            {"label": k, "time_share": round(s / total_s, 3), "videos": len({e["video_id"] for e in move_ex[k]}),
             "examples": move_ex[k][:: max(1, len(move_ex[k]) // 3)][:3]}
            for k, s in moves.most_common() if s / total_s >= 0.03
        ]  # fmt: skip
        for v, g in G.items():
            ls = visual_lead(v, g)
            vals = [x["lead"] for x in ls]
            med = round(statistics.median(vals), 2) if len(vals) >= 6 else None
            lead[v] = {"visual_lead_s": {"value": med, "t": nearest([(x["t"], x["lead"]) for x in ls], med) if med is not None else [],
                                         "n": len(vals), "iqr": [round(pct(vals, 25), 2), round(pct(vals, 75), 2)] if vals else None}}  # fmt: skip
        pack_g = {"mode": mode, "mode_agreement": round(share, 2), "accumulates": acc, "acc_agreement": round(acc_share, 2),
                  "acc_vote": f"{sum(g['canvas']['accumulates'] == acc for g in G.values())}/{len(G)}",
                  "camera": {"behaviour": cam, "agreement_across_videos": round(cam_share, 2),
                             "zoom_used_in_videos": f"{zoom}/{len(G)}", "pan_or_scroll_used_in_videos": f"{pan}/{len(G)}"},
                  "clear": clear, "attention": attention, "visual_moves": visual_moves}  # fmt: skip

    vl = (
        stat(lead, "visual_lead_s", 2)
        if lead
        else {"median": None, "range": None, "per_video": {}, "examples": [], "unreliable": True}
    )
    if lead:
        vl["pairs_per_video"] = {v: x["visual_lead_s"]["n"] for v, x in lead.items()}
        vl["iqr_per_video"] = {v: x["visual_lead_s"]["iqr"] for v, x in lead.items()}
        vl["note"] = "positive = the visual starts before the narrator names it"
        iqrs = [x["visual_lead_s"]["iqr"] for x in lead.values()]
        vl["reliable"] = bool(
            len(vl["per_video"]) == len(vids)
            and all(iqrs)
            and (all(q[0] > 0 for q in iqrs) or all(q[1] < 0 for q in iqrs))
        )
        vl["reliable_rule"] = (
            "true only if the middle half of pairs is on the same side of 0 in every video"
        )
    text_lead = S("text_lead_s")
    text_lead["videos_measured"] = f"{len(text_lead['per_video'])}/{len(vids)}"
    text_lead["note"] = (
        "positive = a word is on screen before it is spoken; needs >= 8 matched words per video"
    )

    heat = np.mean([m["text_layout_heatmap"] for m in per.values()], axis=0)
    pack = {
        "schema": SCHEMA,
        "source_videos": len(vids),
        "corpus": {
            "manifest_sha1": train_only(vids),
            "split": "train",
            "video_ids": vids,
            "cut_at_s": {v: end_s(v) for v in vids if end_s(v)},
            "note": "every number is measured from these videos' frames and audio, not from corpus text",
        },
        "canvas": {
            "background": lab_to_hex(bg_lab),
            "background_share": S("background_share", 3),
            "texture": texture,
            "texture_L_std": bg_std,
            "palette": [{"hex": lab_to_hex(bg_lab), "role": "background", "name": hue_name(bg_lab)}]
            + [
                {
                    "hex": c["hex"],
                    "role": c["role"],
                    "name": c["name"],
                    "ink_share": c["ink_share"],
                    "presence": c["presence"],
                    "text_share": c["text_share"],
                    "share_of_ink_when_present": c["share_when_present"],
                    "videos": c["videos"],
                    "examples": c["examples"],
                }
                for c in palette
            ],
            "role_confidence": role_conf,
            "pens_in_use": S("pens_in_use", 0),
            "pen_switches_per_min": S("pen_switches_per_min"),
            "ink_coverage": S("ink_fraction_median", 4),
            "ink_coverage_p95": S("ink_fraction_p95", 4),
        },
        "build": {
            "mode": pack_g.get("mode"),
            "mode_agreement_across_videos": pack_g.get("mode_agreement"),
            "mode_evidence_measured": {
                "ink_share_drawn": S("ink_share_drawn", 3),
                "ink_share_animated": S("ink_share_animated", 3),
                "ink_share_pop": S("ink_share_pop", 3),
                "morph_time_fraction": S("morph_time_fraction", 3),
                "morphs_per_min": S("morphs_per_min"),
                "build_time_fraction": S("build_time_fraction", 3),
            },
            "new_elements_per_min": S("new_elements_per_min"),
            "element_build_s": S("element_build_s_median"),
            "accumulates": pack_g.get("accumulates"),
            "accumulates_agreement_across_videos": pack_g.get("acc_agreement"),
            "accumulates_vote": pack_g.get("acc_vote"),
            "clear_behaviour": pack_g.get("clear"),
            "seconds_between_clears": S("seconds_between_clears", 1),
            "longest_accumulation_s": S("longest_accumulation_s", 1),
            "cuts_per_min": S("cuts_per_min"),
            "shot_len_s": S("shot_len_median_s"),
        },
        "attention": pack_g.get("attention", []),
        "camera": pack_g.get("camera", {"behaviour": None}),
        "rhythm": {
            "wpm": S("wpm", 1),
            "articulation_wpm": S("articulation_wpm", 1),
            "wpm_slow_minute": S("wpm_minute_p10", 0),
            "wpm_fast_minute": S("wpm_minute_p90", 0),
            "pause_s": S("pause_s"),
            "pause_p90_s": S("pause_p90_s"),
            "pauses_per_min": S("pauses_per_min"),
            "long_pauses_per_min": S("long_pauses_per_min"),
            "silence_fraction": S("silence_fraction", 3),
            "pauses_with_visual_change": S("pauses_with_visual_change", 3),
            "visual_lead_s": vl,
            "text_lead_s": text_lead,
            "no_new_content_hold_p95_s": S("no_new_content_hold_p95_s"),
            "no_new_content_hold_median_s": S("no_new_content_hold_median_s"),
            "no_new_content_holds_per_min": S("no_new_content_holds_per_min"),
            "no_new_content_time_fraction": S("no_new_content_time_fraction_2s", 3),
            "frozen_hold_p95_s": S("frozen_hold_p95_s"),
            "frozen_time_fraction": S("frozen_time_fraction_2s", 3),
            "pauses_with_lost_speech": S("pauses_with_lost_speech", 3),
            "asr_missed_word_share": S("asr_missed_word_share", 3),
            "motion_fraction": S("motion_fraction", 3),
        },
        "text": {
            "onscreen_words_median": S("onscreen_words_median", 1),
            "onscreen_words_p90": S("onscreen_words_p90", 1),
            "onscreen_tokens_median": S("onscreen_tokens_median", 1),
            "text_present_fraction": S("text_present_fraction", 3),
            "text_area_fraction": S("text_area_fraction", 4),
            "text_height_fraction": S("text_height_fraction", 4),
            "ink_in_text_fraction": S("ink_in_text_fraction", 3),
            "text_narration_overlap": S("text_narration_overlap", 3),
            "text_narration_overlap_bigram": S("text_narration_overlap_bigram", 3),
            "narration_shown_fraction": S("narration_shown_fraction", 3),
            "layout_heatmap": {
                "rows": HEAT_ROWS,
                "cols": HEAT_COLS,
                "share": heat.round(3).tolist(),
            },
        },
        "pointer": {
            "small_mark_time_fraction": S("small_mark_time_fraction", 3),
            "small_mark_in_no_new_content": S("small_mark_in_no_new_content", 3),
            "near_spoken_text": S("small_mark_near_spoken_text", 3),
            "near_other_text": S("small_mark_near_other_text", 3),
        },
        "visual_moves": pack_g.get("visual_moves", []),
        "evidence": [],
        "provenance": {
            "per_field": "see `fields`: source (measured | model_judged | model_judged_checked) and reliability",
            "video_model": model if G else None,
            "videos_with_video_model": len(G),
        },
    }
    for path, key in [("build.new_elements_per_min", "new_elements_per_min"), ("rhythm.no_new_content_hold_p95_s", "no_new_content_hold_p95_s"),
                      ("rhythm.pause_s", "pause_s"), ("text.onscreen_words_median", "onscreen_words_median"),
                      ("build.mode drawn", "ink_share_drawn"), ("build.mode animated", "ink_share_animated")]:  # fmt: skip
        for v, m in per.items():
            for t in m[key]["t"][:1]:
                pack["evidence"].append({"video_id": v, "t": t, "shows": path})
    frozen = pack["rhythm"]["frozen_time_fraction"]["median"]
    pack["pointer"]["freeze_frame_ok"] = bool(frozen >= 0.1)
    pack["pointer"]["renderer_note"] = (
        "The screen is often completely still between builds; holding a frame is in style."
        if frozen >= 0.1 else
        "Do NOT freeze the frame: keep a pen tip or pointer moving between strokes, at what is being said. "
        "'No new content' here does not mean a still screen."
    )  # fmt: skip
    pack["fields"] = field_quality(pack, len(vids))
    hits = scrub(pack)
    if hits:
        sys.exit(f"pack for {teacher} names something it must not: {hits}")
    return pack, per, G, lead


# =====================================================================================
# export-renderer: the pack in the exact shape of remotion/src/v3/schema.ts
# =====================================================================================
ROLE_ORDER = ["ink", "accent", "cool", "warm", "support", "muted"]
HUE_ROLES = {
    "cool": ["blue", "purple"],
    "warm": ["red", "yellow"],
    "support": ["green"],
    "muted": ["grey", "white"],
}
RENDER_MODE = {"prebuilt_morph": "morphed", "drawn_live": "drawn_live",
               "progressive_reveal": "revealed", "static_slides": "revealed"}  # fmt: skip


def renderer_palette(pack):
    """Six roles from the measured pens. A role no pen fits repeats a measured colour."""
    pens = [c for c in pack["canvas"]["palette"] if c["role"] != "background"]
    got, notes = {}, {}
    for pen_role, role in (("default_ink", "ink"), ("thing_to_watch", "accent")):
        for c in pens:
            if c["role"] == pen_role:
                got[role] = c
                notes[role] = f"measured {pen_role} ({c['name']})"
    free = [c for c in pens if c not in got.values()]
    for role, hues in HUE_ROLES.items():
        c = next((c for h in hues for c in free if family(c["name"]) == h), None)
        if c:
            free.remove(c)
            got[role], notes[role] = c, f"measured {c['name']} pen, assigned by hue"
    spare = got.get("cool") or got["ink"]
    for role in ROLE_ORDER:
        if role not in got:
            got[role] = free.pop(0) if free else spare
            notes[role] = (
                f"DESIGN CHOICE: no pen of a fitting hue, uses the measured {got[role]['name']}"
            )
    return [{"hex": got[r]["hex"], "role": r} for r in ROLE_ORDER], notes


def behaviours(pack):
    b, r, t, c, ptr = pack["build"], pack["rhythm"], pack["text"], pack["canvas"], pack["pointer"]
    ev = b["mode_evidence_measured"]
    pal = {x["role"]: x["hex"] for x in reversed(c["palette"])}
    med = lambda x: x["median"]  # noqa: E731
    rng = lambda x: f"{x['range'][0]:g} to {x['range'][1]:g}"  # noqa: E731
    cam = pack["camera"]
    speech = (f"Speech: about {med(r['wpm']):.0f} words a minute, median pause {med(r['pause_s'])} s, "
              f"about {med(r['pauses_per_min']):.0f} pauses a minute.")  # fmt: skip
    if b["mode"] == "drawn_live":
        return [
            f"Draw every element stroke by stroke ({med(ev['ink_share_drawn']):.0%} of new ink is drawn), about {med(b['element_build_s'])} s per element.",
            f"Add about {med(b['new_elements_per_min']):.0f} new elements a minute (videos range {rng(b['new_elements_per_min'])}).",
            f"Almost no moves or morphs ({med(ev['morphs_per_min'])} a minute) and no transitions.",
            f"One board that accumulates; scroll to new space (scrolling reported in {cam['pan_or_scroll_used_in_videos']} videos) and wipe only when it is full. How often it clears was not measured reliably.",
            f"NEVER freeze the frame: keep a pen tip or pointer moving between strokes. It moves in {med(ptr['small_mark_in_no_new_content']):.0%} of the time when nothing new appears, and the screen is frozen for 2 s+ only {med(r['frozen_time_fraction']):.1%} of the time.",
            f"Point at what is being said: the mark is at the spoken word's text {med(ptr['near_spoken_text']):.0%} of the time, against {med(ptr['near_other_text']):.0%} for other words on screen.",
            f"Stretches with no new content can be long (p95 {med(r['no_new_content_hold_p95_s']):.0f} s): talk over the board.",
            f"Palette: {pal.get('default_ink')} as the everyday pen, switch pen colour about {med(c['pen_switches_per_min']):.0f} time a minute; no reliable fixed emphasis colour.",
            f"Text is handwritten and stays up (text height about {med(t['text_height_fraction']):.0%} of the frame); the amount follows the subject ({rng(t['onscreen_words_median'])} words).",
            speech,
        ]
    return [
        f"Prepare objects, then animate them in ({med(ev['ink_share_animated']):.0%} of new ink) or fade/pop them ({med(ev['ink_share_pop']):.0%}); no hand drawing.",
        f"Transform and move existing objects about {med(ev['morphs_per_min']):.0f} times a minute.",
        f"Add about {med(b['new_elements_per_min']):.0f} new elements a minute, each built in about {med(b['element_build_s'])} s.",
        f"Something is building or moving {med(r['motion_fraction']):.0%} of the time; stretches with no new content reach about {med(r['no_new_content_hold_p95_s']):.0f} s (p95).",
        f"A completely still frame is in style: frozen for 2 s+ {med(r['frozen_time_fraction']):.0%} of the time, p95 {med(r['frozen_hold_p95_s']):.0f} s.",
        f"One idea at a time: clear the canvas between ideas (vote {b['accumulates_vote']}; timing not measured reliably).",
        f"Keep {pal.get('thing_to_watch')} for the thing to watch and {pal.get('default_ink')} for text.",
        f"Short typeset labels: about {med(t['onscreen_words_median']):.0f} words on screen, {med(t['text_area_fraction']):.0%} of the frame.",
        "Direct attention with "
        + ", ".join(a["device"].replace("_", " ") for a in pack["attention"])
        + ". Static camera; no on-screen characters.",
        speech,
    ]


def export_renderer(teacher):
    pack = jload(PROFILES / teacher / "style_pack.json")
    b, r, t, q = pack["build"], pack["rhythm"], pack["text"], pack["fields"]
    palette, palette_notes = renderer_palette(pack)
    n = pack["source_videos"]
    drawn = b["mode"] == "drawn_live"
    lead = 0.0 if drawn else 0.2
    devices = [a["device"] for a in pack["attention"] if a["videos"] >= n - 1]
    out = {
        "canvas": {"background": pack["canvas"]["background"],
                   "texture": "none" if pack["canvas"]["texture"] == "flat" else "board", "palette": palette},
        "build": {"mode": RENDER_MODE[b["mode"]], "new_elements_per_min": b["new_elements_per_min"]["median"],
                  "accumulates": b["accumulates"]},
        "attention": devices,
        "rhythm": {"wpm": r["wpm"]["median"], "pause_s": r["pause_s"]["median"], "visual_lead_s": lead,
                   "still_hold_p95_s": r["no_new_content_hold_p95_s"]["median"]},
        "text": {"onscreen_words_median": t["onscreen_words_median"]["median"],
                 "text_narration_overlap": t["text_narration_overlap"]["median"]},
        "evidence": [{"video_id": e["video_id"], "t": e["t"]} for e in pack["evidence"]],
    }  # fmt: skip
    jdump(PROFILES / teacher / "renderer_pack.json", out)
    source_of = {
        "canvas.background": "canvas.background", "canvas.texture": "canvas.texture", "canvas.palette": "canvas.palette",
        "build.mode": "build.mode", "build.new_elements_per_min": "build.new_elements_per_min",
        "build.accumulates": "build.accumulates", "attention": "attention", "rhythm.wpm": "rhythm.wpm",
        "rhythm.pause_s": "rhythm.pause_s", "rhythm.still_hold_p95_s": "rhythm.no_new_content_hold_p95_s",
        "text.onscreen_words_median": "text.onscreen_words_median",
        "text.text_narration_overlap": "text.text_narration_overlap",
    }  # fmt: skip
    rows = []
    for key, src in source_of.items():
        section, _, name = key.partition(".")
        value = out[section][name] if name else out[section]
        shown = "see palette table" if key == "canvas.palette" else json.dumps(value)
        note = q[src].get("why", "")
        if q[src]["reliability"] != "stable":
            note = (
                "required by the schema, so the median is used: treat as indicative. " + note
            ).strip()
        if key == "attention":
            note = "only devices seen in all but at most one video; rarer ones are in style_pack.json with their counts"
        if key == "rhythm.still_hold_p95_s":
            note += " Means NO NEW CONTENT for this long, not a frozen screen."
        rows.append(
            f"| `{key}` | {shown} | {q[src]['source']} | {q[src]['reliability']} | {note} |"
        )
    rows.append(
        f"| `rhythm.visual_lead_s` | {lead} | DESIGN CHOICE | not measured | the measured value is unusable |"
    )
    unusable = [
        f"- `{k}`: {v.get('why', '')}" for k, v in q.items() if v["reliability"] == "unusable"
    ]
    lines = [f"# Renderer notes: `{teacher}`", "",
             "Goes with `renderer_pack.json`. Every key there is required by `remotion/src/v3/schema.ts`, so an unstable value",
             "cannot be left out: it is included and marked here. Unusable measurements are not in the file.", "",
             "## What the renderer should do", "",
             *(f"{i}. {x}" for i, x in enumerate(behaviours(pack), 1)), "",
             "The schema has no field for the pointer, pen switches or scrolling: those need renderer behaviour.", "",
             "## Where each value comes from", "",
             "| key | value | source | reliability | note |", "|---|---|---|---|---|", *rows, "",
             "## Palette", "", "| role | hex | basis |", "|---|---|---|",
             *(f"| {x['role']} | `{x['hex']}` | {palette_notes[x['role']]} |" for x in palette), "",
             "## Left out as unusable", "", *unusable]  # fmt: skip
    (PROFILES / teacher / "renderer_pack.notes.md").write_text("\n".join(lines) + "\n")
    hits = scrub({"notes": lines[1:], "pack": out})
    if hits:
        sys.exit(f"renderer pack for {teacher} names something it must not: {hits}")
    log(f"{teacher}: wrote renderer_pack.json + renderer_pack.notes.md")


def grab(vid, t):
    cap = cv2.VideoCapture(str(video_path(vid)))
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    cap.release()
    return frame if ok else None


def sheet(frames, labels, path, cols, cell_w=480):
    """Contact sheet with a caption under every frame."""
    cells = []
    for f, lab in zip(frames, labels, strict=True):
        if f is None:
            continue
        h = int(f.shape[0] * cell_w / f.shape[1])
        c = cv2.resize(f, (cell_w, h), interpolation=cv2.INTER_AREA)
        c = cv2.copyMakeBorder(c, 0, 26, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        cv2.putText(c, lab, (6, h + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
        cells.append(cv2.resize(c, (cell_w, int(cell_w * 9 / 16) + 26)))
    if not cells:
        return
    while len(cells) % cols:
        cells.append(np.full_like(cells[0], 255))
    rows = [np.hstack(cells[i : i + cols]) for i in range(0, len(cells), cols)]
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 82])


def evidence_sheets(teacher, per):
    """Frames stay in runs/_cache (gitignored): the committed profile holds no source imagery."""
    out = WORK / "_report" / teacher
    frames, labels = [], []
    for v in per:  # build strip: a typical new element, 0 / 1.5 / 3 / 6 s after it starts
        eps = [e for e in jload(WORK / v / "episodes.json") if e["kind"] != "move"]
        med = statistics.median(e["px"] for e in eps)
        e = min((e for e in eps if e["t"] > 60), key=lambda e: abs(e["px"] - 2 * med))
        for dt in (0, 1.5, 3, 6):
            frames.append(grab(v, e["t"] + dt))
            labels.append(f"{v}  t={e['t'] + dt:.1f}s  ({e['kind']}, +{dt}s)")
    sheet(frames, labels, out / "build.jpg", 4)
    frames, labels = [], []
    for v, m in per.items():  # text density: a median frame and a p90 frame with OCR boxes
        ocr = {round(fr["t"], 1): fr for fr in jload(WORK / v / "ocr.json")}
        for key in ("onscreen_words_median", "onscreen_words_p90"):
            t = m[key]["t"][0]
            f = grab(v, t)
            fr = min(ocr.values(), key=lambda fr: abs(fr["t"] - t))
            if f is not None:
                H, W = f.shape[:2]
                for text, conf, x, y, w, h in fr["boxes"]:
                    if conf >= 0.3 and toks(text):
                        cv2.rectangle(
                            f,
                            (int(x * W), int(y * H)),
                            (int((x + w) * W), int((y + h) * H)),
                            (0, 255, 0),
                            2,
                        )
            frames.append(f)
            labels.append(f"{v}  t={t:.0f}s  {key.split('_')[-1]} = {m[key]['value']:.0f} words")
    sheet(frames, labels, out / "text.jpg", 2)
    frames, labels = [], []
    for v, m in per.items():  # rhythm: the frame held at the p95 still hold
        t = m["frozen_hold_p95_s"]["t"][0]
        frames.append(grab(v, t + 0.5))
        labels.append(f"{v}  t={t:.0f}s  frozen {m['frozen_hold_p95_s']['value']:.1f}s (p95)")
    sheet(frames, labels, out / "rhythm.jpg", 3)
    return out


def fmt(x, unit=""):
    if x is None or x.get("median") is None:
        return "not measured"
    return f"{x['median']}{unit} ({x['range'][0]}-{x['range'][1]})"


METHODS = [
    ("canvas.background / texture", "modal colour of each 5 Hz frame (5-bit bins), median over the narrated span; texture = L* std inside background pixels"),
    ("canvas.palette", "k-means (k=8, seeded) in CIE Lab on eroded ink pixels of 1 Hz keyframes, merged at shades grouped into pens by hue (< 20 deg) per video and across videos; kept if in at least half the videos"),
    ("palette roles", "default_ink = pen with the largest share of ink inside OCR text boxes; thing_to_watch = saturated pen (chroma >= 40) maximising chroma x presence / share-of-ink-when-present; else secondary; confidence = stability across videos + agreement with the video model's colour word"),
    ("canvas.pen_switches_per_min", "per 1 Hz keyframe, the pen holding most of the newly added ink; count of changes of that pen per minute"),
    ("build.new_elements_per_min", "frame differencing at 5 Hz: persistent new ink (still there 0.4 s and 1 s later) grouped into episodes (gap <= 0.6 s, >= 15 px), excluding episodes with no net ink gain"),
    ("build.mode_evidence_measured", "each episode classed by tempo: drawn (>= 1 s, < 0.25 % of frame per s), pop (one step), animated (fast sustained); morph = motion with no net ink gain"),
    ("build.mode / accumulates / clear_behaviour", "video model, majority vote; only build.mode is checked in code (against drawn-ink share and morph rate)"),
    ("build.seconds_between_clears", "hard cuts (PySceneDetect ContentDetector) plus wipes (ink falls below 40 % of its 2 s maximum)"),
    ("rhythm.wpm", "words of the corpus TRAIN transcript over the speech window (the ASR drops phrases)"),
    ("rhythm.pause_s / pauses_per_min", "faster-whisper word timestamps (small.en, temperature 0, VAD split at 250 ms); pause = gap >= 0.25 s, leaving out gaps where the corpus has 2+ words the ASR lost"),
    ("rhythm.no_new_content_*", "runs of 5 Hz samples with no persistent new ink and < 0.4 % changed pixels. NOT a still screen: a moving pen tip or pointer stays under that"),
    ("rhythm.frozen_*", "runs with no new ink and at most 10 changed pixels (270-line analysis frame): the screen really is still"),
    ("pointer.*", "small mark = 10 px to 0.4 % of pixels changing; near_spoken_text = share of spoken on-screen words whose text box the mark is at; near_other_text = same for the other boxes on that frame"),
    ("example timestamps", "rates and shares: starts of the 3 one-minute windows closest to the video's value; durations: occurrences closest to the value"),
    ("rhythm.visual_lead_s", "video model pairs (phrase, event); phrase time re-read from word timestamps, event time snapped to the nearest frame-differencing onset within 2.5 s; lead = phrase - onset"),
    ("rhythm.text_lead_s", "code only: first OCR appearance of a content word vs nearest time it is spoken within +-10 s (1 s OCR cadence)"),
    ("text.*", "Apple Vision OCR (accurate) on 1 Hz keyframes: word tokens, union box area, line height, 6x8 coverage heatmap"),
    ("text.ink_in_text_fraction", "share of ink pixels that lie inside OCR text boxes (how much of what is drawn is writing)"),
    ("text.text_narration_overlap", "share of first-appearing on-screen content words (and bigrams) spoken within +-10 s"),
    ("attention / camera / visual_moves", "video model, closed vocabularies; devices kept if seen in 2+ videos (count given), moves if >= 3 % of move time; counts are estimates"),
]  # fmt: skip


def write_report(teacher, pack, per, G, lead, sheets, model):
    rel = os.path.relpath(sheets, PROFILES / teacher)
    L = [f"# Style profile evidence — `{teacher}`", "",
         f"{len(per)} source videos, analysed over the narrated span. Numbers are `median (min-max across videos)`.",
         "Evidence frames are local only (`runs/_cache`, gitignored); the pack itself stores no imagery.",
         f"All sources are corpus train videos (manifest sha1 `{pack['corpus']['manifest_sha1'][:8]}`). "
         "Numbers come from the videos' frames and audio, not from corpus transcripts."
         + "".join(f" `{v}` is cut at {t:g} s." for v, t in pack["corpus"]["cut_at_s"].items()), ""]  # fmt: skip
    L += ["## Per-video measurements", "", "| video | min | cuts/min | new elem/min | drawn ink | animated ink | pop ink | morph time | s between clears | frozen p95 s | wpm | pause s | pauses/min | words on screen | text↔speech | build mode (model) | visual lead s (n) |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for v, m in per.items():
        g = G.get(v, {})
        ld = lead.get(v, {}).get("visual_lead_s", {})
        L.append("| " + " | ".join(str(x) for x in [
            f"`{v}`", round((m["window_s"][1] - m["window_s"][0]) / 60, 1), m["cuts_per_min"]["value"], m["new_elements_per_min"]["value"],
            m["ink_share_drawn"]["value"], m["ink_share_animated"]["value"], m["ink_share_pop"]["value"], m["morph_time_fraction"]["value"],
            m["seconds_between_clears"]["value"], m["frozen_hold_p95_s"]["value"], m["wpm"]["value"], m["pause_s"]["value"],
            m["pauses_per_min"]["value"], m["onscreen_words_median"]["value"], m["text_narration_overlap"]["value"],
            g.get("build_mode", "—"), f"{ld.get('value')} ({ld.get('n', 0)})",
        ]) + " |")  # fmt: skip
    b, r, tx = pack["build"], pack["rhythm"], pack["text"]
    L += ["", "## Pack summary", "",
          f"- **Canvas**: background `{pack['canvas']['background']}` ({pack['canvas']['texture']}), covering {fmt(pack['canvas']['background_share'])} of the frame.",
          "- **Palette roles**: " + "; ".join(f"`{c['hex']}` {c['name']} = {c['role']}" for c in pack["canvas"]["palette"]),
          f"- **Build**: mode `{b['mode']}` (videos agreeing: {b['mode_agreement_across_videos']}); accumulates = `{b['accumulates']}` ({b['clear_behaviour']}); "
          f"{fmt(b['new_elements_per_min'])} new elements/min; an element takes {fmt(b['element_build_s'], ' s')} to build; {fmt(b['seconds_between_clears'], ' s')} between clears.",
          f"- **Measured build evidence**: drawn {fmt(b['mode_evidence_measured']['ink_share_drawn'])}, animated {fmt(b['mode_evidence_measured']['ink_share_animated'])}, "
          f"pop {fmt(b['mode_evidence_measured']['ink_share_pop'])} of new ink; morph/move time {fmt(b['mode_evidence_measured']['morph_time_fraction'])}.",
          f"- **Rhythm**: {fmt(r['wpm'])} wpm; pause {fmt(r['pause_s'], ' s')}, {fmt(r['pauses_per_min'])} pauses/min; no-new-content hold p95 {fmt(r['no_new_content_hold_p95_s'], ' s')}, frozen hold p95 {fmt(r['frozen_hold_p95_s'], ' s')}; "
          f"motion {fmt(r['motion_fraction'])} of the time; visual lead {fmt(r['visual_lead_s'], ' s')}; text lead {fmt(r['text_lead_s'], ' s')}.",
          f"- **Text**: {fmt(tx['onscreen_words_median'])} words on screen (p90 {fmt(tx['onscreen_words_p90'])}); text area {fmt(tx['text_area_fraction'])}; "
          f"line height {fmt(tx['text_height_fraction'])} of frame height; text↔narration overlap {fmt(tx['text_narration_overlap'])}.",
          "- **Attention devices**: " + (", ".join(f"{a['device']} ({a['frequency']}, {a['videos']}/{len(G)} videos)" for a in pack["attention"]) or "none recorded"),
          f"- **Camera**: {pack['camera']['behaviour']}",
          "- **Visual moves** (share of lesson time): " + ", ".join(f"{m['label']} {m['time_share']:.0%}" for m in pack["visual_moves"]),
          ]  # fmt: skip
    L += [
        "",
        "## Palette usage (why each role)",
        "",
        "| hex | name | role | ink share | presence | share of text ink | share of ink when present | videos |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in pack["canvas"]["palette"][1:]:
        L.append(
            f"| `{c['hex']}` | {c['name']} | {c['role']} | {fmt(c['ink_share'])} | {fmt(c['presence'])} | {fmt(c['text_share'])} | {fmt(c['share_of_ink_when_present'])} | {c['videos']} |"
        )
    L += ["", "Role confidence: `" + json.dumps(pack["canvas"]["role_confidence"]) + "`"]
    L += ["", "## Evidence frames", "",
          f"Build (one typical new element per video at +0, +1.5, +3, +6 s): ![build]({rel}/build.jpg)", "",
          f"Text density (median and p90 keyframe per video, OCR boxes in green): ![text]({rel}/text.jpg)", "",
          f"Rhythm (frame held during a p95 frozen hold): ![rhythm]({rel}/rhythm.jpg)", ""]  # fmt: skip
    L += ["## Text layout heatmap (share of text coverage, rows top→bottom)", "", "```"]
    L += ["  ".join(f"{x:5.3f}" for x in row) for row in tx["layout_heatmap"]["share"]]
    L += [
        "```",
        "",
        "## Video-model answers per video",
        "",
        "| video | build mode | shares d/r/m/s | accumulates | clear | camera | default ink | emphasis | devices |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v, g in G.items():
        s = g["build_mode_shares"]
        L.append(f"| `{v}` | {g['build_mode']} | {s['drawn_live']:.2f}/{s['progressive_reveal']:.2f}/{s['prebuilt_morph']:.2f}/{s['static_slides']:.2f} | {g['canvas']['accumulates']} | "
                 f"{g['canvas']['clear_behaviour']} | {g['camera']['behaviour']} | {g['canvas']['default_ink_colour']} | {g['canvas']['emphasis_colour']} | "
                 + ", ".join(f"{d['device']}:{d['frequency']}" for d in g["attention_devices"]) + " |")  # fmt: skip
    L += [
        "",
        f"Video model: `{model}`.",
        "",
        "## Method per field",
        "",
        "| field | how it is measured |",
        "|---|---|",
    ]
    L += [f"| {k} | {v} |" for k, v in METHODS]
    (PROFILES / teacher / "profile_report.md").write_text("\n".join(L) + "\n")


SIDE_BY_SIDE = [
    ("build", "new_elements_per_min", "new elements / min"), ("build", "element_build_s", "seconds to build one element"),
    ("build.mode_evidence_measured", "ink_share_drawn", "new ink drawn slowly (pen)"),
    ("build.mode_evidence_measured", "ink_share_animated", "new ink animated in"),
    ("build.mode_evidence_measured", "ink_share_pop", "new ink appearing in one step"),
    ("build.mode_evidence_measured", "morphs_per_min", "moves / morphs per min"),
    ("build", "seconds_between_clears", "seconds between canvas clears"), ("build", "cuts_per_min", "hard cuts / min"),
    ("rhythm", "wpm", "words per minute"), ("rhythm", "articulation_wpm", "wpm excluding pauses"),
    ("rhythm", "pause_s", "median pause (s)"), ("rhythm", "pause_p90_s", "p90 pause (s)"),
    ("rhythm", "pauses_per_min", "pauses / min"), ("rhythm", "long_pauses_per_min", "pauses >= 1 s / min"),
    ("rhythm", "pauses_with_visual_change", "pauses during which the canvas changes"),
    ("rhythm", "no_new_content_hold_p95_s", "no-new-content hold p95 (s)"),
    ("rhythm", "no_new_content_time_fraction", "time with no new content for 2 s+"),
    ("rhythm", "frozen_hold_p95_s", "frozen-screen hold p95 (s)"), ("rhythm", "frozen_time_fraction", "time frozen for 2 s+"),
    ("pointer", "small_mark_in_no_new_content", "pen/pointer moving while nothing new appears"),
    ("pointer", "near_spoken_text", "mark at the word being said"), ("pointer", "near_other_text", "mark at another word"),
    ("rhythm", "motion_fraction", "time with building or motion"), ("rhythm", "visual_lead_s", "visual lead (s)"),
    ("rhythm", "text_lead_s", "text lead (s)"),
    ("text", "onscreen_words_median", "words on screen (median)"), ("text", "onscreen_words_p90", "words on screen (p90)"),
    ("text", "onscreen_tokens_median", "tokens on screen incl. symbols"), ("text", "text_area_fraction", "text area share of frame"),
    ("text", "text_height_fraction", "text line height / frame height"), ("text", "ink_in_text_fraction", "share of ink that is writing"),
    ("text", "text_narration_overlap", "on-screen words also spoken"),
    ("canvas", "pens_in_use", "saturated pens in use"), ("canvas", "pen_switches_per_min", "pen switches / min"),
    ("canvas", "ink_coverage", "ink share of frame (median)"),
]  # fmt: skip


LIMITS = [
    "Each pack's `fields` block gives every field's source (measured / model_judged / model_judged_checked) and reliability (stable / unstable / unusable).",
    "Unusable: visual lead, text lead, seconds between clears, longest accumulation, cuts, shot length, clear behaviour, attention device rates.",
    "Attention devices, camera, visual moves, build-mode label: video-model judgements, one run per video, repeatability not tested.",
    "Palette roles change with the set of videos; `lecturer` has no fixed emphasis colour.",
    "Palette, ink share, motion and new-element counts include on-screen characters, inserted pictures, photos and intro/end cards inside the narrated span.",
    "On-screen words: OCR of handwriting and equations is noisy; text density depends on subject as much as teacher.",
    "The small moving mark is any small change: a pen tip or pointer in drawn lessons, small animations in pre-built ones.",
    "Word rate counts the corpus captions (fillers included) over the ASR speech window.",
    "Source vintage and frame rate differ (10 to 60 fps, 2007 to 2018).",
]  # fmt: skip


def write_comparison(packs):
    """profiles/comparison.md: the packs side by side, sanity checks, model comparison and API usage."""
    names = list(packs)

    def get(pack, sec, key):
        d = pack
        for part in sec.split("."):
            d = d[part]
        return d[key]

    L = ["# Style packs side by side", "", "`median (min-max across source videos)`. *Ranges apart* = the two per-video ranges do not overlap. "
         "With 3 and 5 videos that is a description of these videos, not a statistical test.", "",
         "| field | " + " | ".join(names) + " | ranges apart |", "|---|" + "---|" * (len(names) + 1)]  # fmt: skip
    sep = {}
    for sec, key, label in SIDE_BY_SIDE:
        xs = [get(packs[n], sec, key) for n in names]
        ok = all(x.get("range") for x in xs)
        apart = (
            ok
            and len(xs) == 2
            and (xs[0]["range"][1] < xs[1]["range"][0] or xs[1]["range"][1] < xs[0]["range"][0])
        )
        sep[key] = bool(apart)
        L.append(
            f"| {label} (`{sec.split('.')[0]}.{key}`) | "
            + " | ".join(fmt(x) for x in xs)
            + f" | {'yes' if apart else 'no' if ok else 'n/a'}"
            + (
                " (unusable)"
                if any(
                    packs[n]["fields"].get(f"{sec}.{key}", {}).get("reliability") == "unusable"
                    for n in names
                )
                else ""
            )
            + " |"
        )
    for label, f in [
        ("build mode", lambda p: f"{p['build']['mode']} ({p['build']['mode_agreement_across_videos']:.0%} of videos)"),
        ("canvas accumulates", lambda p: f"{p['build']['accumulates']} / {p['build']['clear_behaviour']}"),
        ("background", lambda p: f"`{p['canvas']['background']}` {p['canvas']['texture']}"),
        ("palette roles", lambda p: ", ".join(f"`{c['hex']}` {c['role']}" for c in p["canvas"]["palette"][1:])),
        ("emphasis colour confidence", lambda p: p["canvas"]["role_confidence"].get("thing_to_watch", {}).get("confidence", "n/a")),
        ("attention devices", lambda p: ", ".join(f"{a['device']} ({a['frequency']})" for a in p["attention"])),
        ("camera", lambda p: f"{p['camera']['behaviour']}; zoom in {p['camera']['zoom_used_in_videos']}, pan/scroll in {p['camera']['pan_or_scroll_used_in_videos']}"),
        ("visual moves", lambda p: ", ".join(f"{m['label']} {m['time_share']:.0%}" for m in p["visual_moves"][:5])),
        ("visual lead reliable", lambda p: str(p["rhythm"]["visual_lead_s"].get("reliable"))),
    ]:  # fmt: skip
        L.append(f"| {label} | " + " | ".join(f(packs[n]) for n in names) + " | |")

    a, b = (packs[n] for n in names[:2])
    apart_word = "DIFFERS (descriptive)"
    text_apart = (
        sep["onscreen_words_median"] or sep["text_area_fraction"] or sep["ink_in_text_fraction"]
    )
    areas = [a["text"]["text_area_fraction"]["median"], b["text"]["text_area_fraction"]["median"]]
    checks = [
        ("build mode differs",
         apart_word if a["build"]["mode"] != b["build"]["mode"] and sep["ink_share_drawn"] and sep["morphs_per_min"] else "NOT SHOWN",
         "mode label differs; drawn-ink share and morphs/min ranges are apart"),
        ("rhythm differs",
         apart_word if sep["motion_fraction"] and sep["no_new_content_hold_p95_s"] else "NOT SHOWN",
         "motion fraction and no-new-content hold p95 ranges are apart (word rate overlaps and is not used)"),
        ("text density differs",
         apart_word if text_apart else "PARTIAL" if max(areas) >= 2 * min(areas) else "NOT SHOWN",
         "words on screen, text area or share of ink that is writing apart; PARTIAL = medians differ 2x, ranges overlap"),
        ("no teacher name, brand, character or font in a pack", not any(scrub(p) for p in packs.values()), "banned-term scan of every string"),
    ]  # fmt: skip
    rp = sorted(WORK.glob("_repro_*.json"))
    for r in rp:
        d = jload(r)
        checks.append((f"re-run reproduces `{r.stem.removeprefix('_repro_')}`", not d["differences"],
                       f"{d['fields']} numbers re-measured from the video file, {len(d['differences'])} differ"))  # fmt: skip
    L += ["", "## Sanity checks", "", "| check | result | basis |", "|---|---|---|"]
    verdict = lambda ok: ok if isinstance(ok, str) else "PASS" if ok else "FAIL"  # noqa: E731
    checks = [(c, verdict(ok), why) for c, ok, why in checks]
    L += [f"| {c} | {ok} | {why} |" for c, ok, why in checks]
    for c in sorted(WORK.glob("_compare_*.json")):
        d = jload(c)
        L += [
            "",
            f"## Video-model comparison on `{d['video_id']}`",
            "",
            f"| field | {d['models'][0]} | {d['models'][1]} |",
            "|---|---|---|",
        ]
        for k in ("build_mode", "accumulates", "clear_behaviour", "camera", "emphasis_colour", "devices", "top_moves", "n_moves",
                  "visual_lead_median_s", "visual_lead_n", "usd"):  # fmt: skip
            L.append(f"| {k} | {d[k][0]} | {d[k][1]} |")
        L += ["", f"Device overlap (Jaccard) {d['devices_jaccard']}, top-move overlap {d['top_moves_jaccard']}; agree = **{d['agree']}** "
                  "(same build mode and accumulation, both overlaps >= 0.5, lead medians within 0.75 s)."]  # fmt: skip
    L += ["", "## Not measured reliably", ""] + [f"- {x}" for x in LIMITS]
    use = (
        [json.loads(x) for x in (WORK / "_usage.jsonl").read_text().splitlines()]
        if (WORK / "_usage.jsonl").exists()
        else []
    )
    L += [
        "",
        "## Re-running",
        "",
        "Measure with the native arm64 command: `uv run --python cpython-3.12-macos-aarch64-none "
        "learnmorph_profile.py`. `measure` crashes in the shared x86_64 `.venv`.",
        "",
        "## API usage",
        "",
        "| video | model | input tokens | output tokens | thought tokens | USD | note |",
        "|---|---|---|---|---|---|---|",
    ]
    L += [f"| `{u['video_id']}` | {u['model']} | {u.get('input_tokens')} | {u.get('output_tokens')} | {u.get('thought_tokens')} | "
          f"{u.get('usd')} | {u.get('note', '')} |" for u in use]  # fmt: skip
    L += ["", f"Reported total: **${sum(u.get('usd') or 0 for u in use):.2f}** "
              f"(+ at most ${sum(u.get('usd_upper_bound') or 0 for u in use):.2f} if the calls that returned no usage were billed)."]  # fmt: skip
    (PROFILES / "comparison.md").write_text("\n".join(L) + "\n")
    return checks


# =====================================================================================
# CLI
# =====================================================================================
def measure_one(vid, force=False):
    stage_scan(vid, force)
    stage_shots(vid, force)
    stage_words(vid, force)
    stage_pointer(vid, force)
    return derive(vid, True)


def flat(m):
    """Every number in a measure.json as {path: value} for the reproducibility diff."""
    out = {}
    for k, v in m.items():
        if isinstance(v, dict) and "value" in v:
            out[k] = v["value"]
        elif isinstance(v, int | float):
            out[k] = v
    for i, c in enumerate(m.get("palette", [])):
        out[f"palette[{i}].hex"] = c["hex"]
        out[f"palette[{i}].ink_share"] = c["ink_share"]
    out["background_hex"] = m["background_hex"]
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        epilog="Run with: uv run --python cpython-3.12-macos-aarch64-none learnmorph_profile.py "
        "(native arm64; `measure` crashes in the shared x86_64 .venv).",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("measure", "gemini", "compare", "pack", "repro", "export-renderer"):
        p = sub.add_parser(name)
        p.add_argument("--teacher")
        p.add_argument("--video-id")
        p.add_argument("--force", action="store_true")
        p.add_argument("--model", default=None)
        p.add_argument("--models", nargs=2)
        p.add_argument("--thinking", default=None)
        p.add_argument("--resolution", default="high")
    a = ap.parse_args()
    src = sources()
    model = a.model or src.get("_video_model")
    teachers = [a.teacher] if a.teacher else [k for k in src if not k.startswith("_")]
    vids = [a.video_id] if a.video_id else [v for t in teachers for v in src[t]]

    if a.cmd == "measure":
        for v in vids:
            measure_one(v, a.force)
    elif a.cmd == "gemini":
        for v in vids:
            stage_gemini(v, model, a.force, a.resolution, a.thinking)
    elif a.cmd == "compare":
        print(json.dumps(compare_models(a.video_id, *a.models), indent=1))
    elif a.cmd == "repro":
        before = flat(jload(WORK / a.video_id / "measure.json"))
        after = flat(measure_one(a.video_id, force=True))
        diff = {
            k: [before.get(k), after.get(k)]
            for k in sorted(set(before) | set(after))
            if before.get(k) != after.get(k)
        }
        jdump(WORK / f"_repro_{a.video_id}.json", {"fields": len(after), "differences": diff})
        print(f"{a.video_id}: {len(after)} numbers re-measured, {len(diff)} differ", diff or "")
    elif a.cmd == "export-renderer":
        for t in teachers:
            export_renderer(t)
    elif a.cmd == "pack":
        packs = {}
        for t in teachers:
            pack, per, G, lead = build_pack(t, src[t], model)
            packs[t] = pack
            jdump(PROFILES / t / "style_pack.json", pack)
            write_report(t, pack, per, G, lead, evidence_sheets(t, per), model)
            log(
                f"{t}: wrote style_pack.json + profile_report.md ({len(per)} videos, {len(G)} with video model)"
            )

        if len(packs) >= 2:
            for c, ok, why in write_comparison(packs):
                log(f"check {ok}: {c} ({why})")


if __name__ == "__main__":
    main()
