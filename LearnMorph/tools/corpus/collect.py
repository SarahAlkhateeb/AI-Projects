"""Build the LearnMorph corpus (PLAN.md section 3). Re-runnable and idempotent.

    uv run python tools/corpus/collect.py                 # fetch + normalise + split + manifest
    uv run python tools/corpus/collect.py --only 3b1b     # one teacher / distractor name
    uv run python tools/corpus/collect.py --manifest-only # rebuild manifest from files on disk
    uv run python tools/corpus/collect.py --punctuate     # + one punctuation pass (Claude API, needs ANTHROPIC_API_KEY)

Layout written (all under data/, which must never be committed or uploaded):
    data/<teacher>/<video_id>.txt            TRAIN text only (normalised, verbatim, punctuated)
    data/<teacher>/<video_id>.json           raw copy: metadata, untouched segments, word start times, the
                                             human caption track (reference only) when one exists, and
                                             `punct` (the punctuated text + model + token usage)
    data/_dev/<teacher>/<video_id>.txt       dev text     } not under data/<teacher>/ on purpose: config.json
    data/_frozen/<teacher>/<video_id>.txt    frozen text  } and the older scripts glob data/<teacher>/*.txt
    data/_distractors/<name>/<video_id>.txt  other educators
    data/manifest.json                       [{teacher, video_id, title, topic, words, source, split, path, ...}]
    data/manifest.meta.json                  seed, text source decision, tool versions, dropped rows
    tools/corpus/splits.json                 the split of every video (ids only). TRACKED and authoritative
    runs/_cache/audio/<video_id>.<ext>       audio for ASR (cache, outside data/)

Which videos: tools/corpus/sources.json. Text source (manifest `source`):
    auto    YouTube's own ASR track (`en-orig`). DEFAULT for every teacher and distractor: the
            caption-vs-ASR check (verbatim_check.py) showed it is the only source that keeps
            fillers and restarts; human captions and Whisper both clean them up.
    manual  human caption track (used only if a video has no ASR track; avoid)
    asr     faster-whisper with the setup below (kept for the check and as a fallback)

Punctuation: YouTube ASR tracks come punctuated or not depending on their age, so `--punctuate`
strips every track to its bare words and re-punctuates all of them with one model
(punctuate.py; the word sequence is locked in code). The .txt uses that text when present.

Splits are by whole video, seeded, and immutable once written: a video listed in splits.json
keeps that split for ever, so frozen never leaks into train. A row that cannot be built is
reported on stderr and the run exits 1.

Per video in sources.json: `trim` = [{start_s, end_s|null, why}] removes caption segments that start
in that range from the .txt (guest speech; the raw record keeps everything); `credit` / `uploaded`
is the recorded evidence that Sal Khan narrates.
No voice or speaker features are computed or stored: text and word timings only.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("LM_ROOT", HERE.parents[1]))  # main checkout (set LM_ROOT from a worktree)
DATA = ROOT / "data"
AUDIO = ROOT / "runs" / "_cache" / "audio"
SOURCES = HERE / "sources.json"
SPLITS = HERE / "splits.json"
NORMALISE_VERSION = 2

ASR = {  # one ASR setup for everything, so texts are comparable
    "model": "large-v3-turbo",
    "device": "cpu",
    "compute_type": "int8",
    "beam_size": 5,
    "language": "en",
    "vad_filter": True,
    "word_timestamps": True,
    "condition_on_previous_text": True,
    # Whisper drops fillers and restarts unless shown that the transcript keeps them.
    "initial_prompt": "Um, so, uh, let me-- let me think. I mean, you know, it's, it's like-- well, okay.",
}

# --------------------------------------------------------------------------- normalisation
_SOUND = (r"music|applause|laughter|laughs|laughing|inaudible|silence|noise|cheering|cheers|sighs|"
          r"coughs|clears throat|crosstalk|foreign|beep|bell|chuckles|gasps|sound|sounds|typing|clicking")
_TAG_SQUARE = re.compile(r"\[[^\]\d]{1,40}\]")              # [Music], [Instructor], [Voiceover] ... (no digits: keep [0, 1])
_TAG_ROUND = re.compile(rf"\((?:[a-z ]*\b(?:{_SOUND})\b[a-z ]*)\)", re.I)  # (laughter), (upbeat music)
_NOTES = re.compile(r"[♪♫]+[^♪♫]*[♪♫]+|[♪♫]")
_UNK = re.compile(r"<unk>[.,;:?!]*", re.I)  # recogniser's unknown-word placeholder
_SPEAKER = re.compile(r"(?:(?<=^)|(?<=\s))>>+|^- ")  # caption speaker-change marks (never a maths minus mid-text)
_TRANS = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2014": "--",
                        "\u2013": "-", "\u2026": "...", "\u00a0": " ", "\u200b": "", "\ufeff": ""})


def normalise(text: str) -> str:
    """Same treatment for every source: unicode, sound tags out, whitespace. Words are never changed."""
    t = unicodedata.normalize("NFC", text).translate(_TRANS)
    t = t.replace("\n", " ")
    t = _NOTES.sub(" ", t)
    t = _UNK.sub(" ", t)
    t = _TAG_SQUARE.sub(" ", t)
    t = _TAG_ROUND.sub(" ", t)
    t = _SPEAKER.sub("", re.sub(r"\s+", " ", t).strip())
    t = re.sub(r"\s+([,.;:?!])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def n_words(text: str) -> int:
    return len(text.split())


# --------------------------------------------------------------------------- youtube captions
def _ydl(extra: dict | None = None):
    import yt_dlp
    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, **(extra or {})})


def _json3_segments(raw: bytes) -> tuple[list[dict], list[list]]:
    """Caption events -> segments, plus [start_s, word] for ASR tracks (which time every word)."""
    segs, words = [], []
    for ev in json.loads(raw).get("events", []):
        text = "".join(s.get("utf8", "") for s in ev.get("segs") or [])
        if not text.strip():
            continue
        t0 = ev.get("tStartMs", 0)
        segs.append({"start": t0 / 1000, "dur": ev.get("dDurationMs", 0) / 1000, "text": text})
        if any("tOffsetMs" in s for s in ev["segs"]):
            words += [[round((t0 + s.get("tOffsetMs", 0)) / 1000, 2), s["utf8"].strip()] for s in ev["segs"] if s.get("utf8", "").strip()]
    return segs, words


def _pick_track(tracks: dict, auto: bool) -> tuple[str, str] | None:
    """Return (lang, json3 url). Manual: en, en-US, en-GB, then any en-*.
    Auto: `en-orig` only, the real speech recognition track. A bare auto `en` is a machine
    re-rendering of the human captions, not ASR, so it does not count."""
    keys = [k for k in tracks if k == "en" or k.startswith("en-")]
    order = ["en-orig"] if auto else ["en", "en-US", "en-GB", *sorted(k for k in keys if k not in ("en", "en-US", "en-GB"))]
    for k in order:
        for f in tracks.get(k) or []:
            if f.get("ext") == "json3":
                return k, f["url"]
    return None


def fetch_video(video_id: str, want: tuple[str, ...] = ("auto", "manual")) -> dict:
    """Metadata plus caption tracks (`manual` and/or `auto`), without downloading video."""
    with _ydl() as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        out = {"id": video_id, "title": info.get("title"), "channel": info.get("channel"),
               "url": f"https://www.youtube.com/watch?v={video_id}", "duration": info.get("duration"),
               "upload_date": info.get("upload_date"), "description": info.get("description") or "", "tracks": {}}
        for kind in want:
            pick = _pick_track(info.get("automatic_captions" if kind == "auto" else "subtitles") or {}, kind == "auto")
            if pick:
                lang, url = pick
                segs, words = _json3_segments(ydl.urlopen(url).read())
                out["tracks"][kind] = {"lang": lang, "segments": segs, "words": words}
    return out


def segments_text(segments: list[dict]) -> str:
    return " ".join(s["text"].strip() for s in segments if s["text"].strip())


# --------------------------------------------------------------------------- ASR
def fetch_audio(video_id: str) -> Path:
    AUDIO.mkdir(parents=True, exist_ok=True)
    have = [p for p in AUDIO.glob(f"{video_id}.*") if p.suffix not in (".part", ".ytdl")]
    if have:
        return have[0]
    opts = {"skip_download": False, "format": "bestaudio[ext=m4a]/bestaudio", "outtmpl": str(AUDIO / "%(id)s.%(ext)s")}
    with _ydl(opts) as ydl:
        ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
    return next(p for p in AUDIO.glob(f"{video_id}.*") if p.suffix not in (".part", ".ytdl"))


_MODEL = None


def transcribe(audio: Path, threads: int = 0, **override) -> dict:
    """faster-whisper with the single ASR setup above. Returns segments and word timings (text + time only)."""
    global _MODEL
    from faster_whisper import WhisperModel
    cfg = {**ASR, **override}
    if _MODEL is None:
        _MODEL = WhisperModel(cfg["model"], device=cfg["device"], compute_type=cfg["compute_type"], cpu_threads=threads)
    keys = ("beam_size", "language", "vad_filter", "word_timestamps", "condition_on_previous_text", "initial_prompt")
    t0 = time.time()
    segments, info = _MODEL.transcribe(str(audio), **{k: cfg[k] for k in keys})
    segs, words = [], []
    for s in segments:
        segs.append({"start": round(s.start, 2), "dur": round(s.end - s.start, 2), "text": s.text})
        words += [[round(w.start, 2), round(w.end, 2), w.word] for w in (s.words or [])]
    return {"segments": segs, "words": words, "audio_s": round(info.duration, 1), "asr_s": round(time.time() - t0, 1),
            "asr": {k: cfg[k] for k in ("model", "compute_type", *keys)}}


# --------------------------------------------------------------------------- collection
def _dir(teacher: str, split: str) -> Path:
    if split == "distractor":
        return DATA / "_distractors" / teacher
    return DATA / f"_{split}" / teacher if split in ("dev", "frozen") else DATA / teacher


def _find_raw(teacher: str, video_id: str) -> Path | None:
    for sub in ("_frozen", "_dev", "", "_distractors", "_incoming"):
        d = DATA / sub / teacher
        if (d / f"{video_id}.json").exists():
            return d / f"{video_id}.json"
    return None


def collect_one(teacher: str, video_id: str, source: str, force: bool = False, threads: int = 0) -> dict:
    """Fetch one video's raw record if missing. New records land in data/_incoming/ until they get a split."""
    raw_path = _find_raw(teacher, video_id)
    if raw_path and not force:
        raw = json.loads(raw_path.read_text())
        fresh = "wanted_source" in raw or source == "asr"  # records from the v2 fetcher lack it: refetch those
        if fresh and (raw.get("caption_kind") == source or raw.get("wanted_source") == source):
            return raw
    meta = fetch_video(video_id, want=() if source == "asr" else ("auto", "manual"))
    raw = {k: meta[k] for k in ("id", "title", "channel", "url", "duration", "upload_date")}
    credit = next((ln for ln in meta["description"].splitlines() if re.search(r"created by", ln, re.I)), "")
    if credit:
        raw["credit_line"] = " ".join(credit.split())[:160]
    if raw_path:  # --force: keep the punctuation record; final_text ignores it if the words changed
        old_punct = json.loads(raw_path.read_text()).get("punct")
        if old_punct:
            raw["punct"] = old_punct
    if source == "asr":
        raw.update(caption_kind="asr", **transcribe(fetch_audio(video_id), threads=threads))
    else:
        kind = source if source in meta["tracks"] else next(iter(meta["tracks"]), None)  # fall back, but say so
        if kind is None:
            raise RuntimeError("no English caption track")
        t = meta["tracks"][kind]
        raw.update(caption_kind=kind, wanted_source=source, caption_lang=t["lang"], segments=t["segments"], words=t["words"])
        if kind == "auto" and "manual" in meta["tracks"]:  # reference only; never used for the .txt
            raw["manual_reference"] = segments_text(meta["tracks"]["manual"]["segments"])
    raw["text"] = segments_text(raw["segments"])
    out = raw_path or DATA / "_incoming" / teacher / f"{video_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    _write(out, json.dumps(raw, ensure_ascii=False, indent=1))
    return raw


def _write(path: Path, text: str) -> None:
    """Atomic: other sessions read data/ while this runs."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def base_text(raw: dict, trim: list | tuple = ()) -> str:
    """Normalised words of the track, minus the trimmed time ranges. The raw record is not touched."""
    if not trim:
        return normalise(raw.get("text") or segments_text(raw["segments"]))
    kept = raw["segments"]
    for t in trim:
        end = float("inf") if t.get("end_s") is None else t["end_s"]
        after = [g for g in kept if not t["start_s"] <= g["start"] < end]
        if len(after) == len(kept):
            raise RuntimeError(f"trim {t['start_s']}-{t.get('end_s')} matches no caption segment in {raw.get('id')}")
        kept = after
    return normalise(segments_text(kept))


def _punct():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import punctuate
    return punctuate


def punctuate_one(raw: dict, trim: list | tuple = (), workers: int = 12) -> bool:
    """Add raw["punct"] unless an up-to-date one is there. True when the record changed (API call made)."""
    P = _punct()
    base, have = base_text(raw, trim), raw.get("punct")
    if (have and have.get("version") == P.VERSION and have.get("model") == P.MODEL
            and P.same_words(normalise(have["text"]), base)):
        return False
    if not os.environ.get("ANTHROPIC_API_KEY"):
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    raw["punct"] = P.punctuate(base, workers=workers)
    return True


def final_text(raw: dict, trim: list | tuple = ()) -> tuple[str, str | None]:
    """(.txt text, punctuation model or None). A punct record whose words no longer match the track is ignored."""
    base, have = base_text(raw, trim), raw.get("punct")
    if have:
        styled = normalise(have["text"])
        if _punct().same_words(styled, base):
            return styled, have["model"]
    return base, None


def assign_splits(src: dict, old: dict[tuple, str]) -> dict[tuple, str]:
    """Seeded whole-video split. Existing assignments (manifest) and `seen` videos (train) are never changed."""
    split: dict[tuple, str] = {}
    for teacher, spec in src["teachers"].items():
        rng = random.Random(f"{src['seed']}:{teacher}")  # per teacher, so one teacher's list never moves another's split
        vids = spec["videos"]
        for v in vids:
            key = (teacher, v["id"])
            if key in old:
                split[key] = old[key]
            elif v.get("seen"):
                split[key] = "train"
        free = [v for v in vids if (teacher, v["id"]) not in split]
        rng.shuffle(free)
        need_f = max(0, spec["n_frozen"] - sum(1 for k, s in split.items() if k[0] == teacher and s == "frozen"))
        need_d = max(0, spec["n_dev"] - sum(1 for k, s in split.items() if k[0] == teacher and s == "dev"))
        frozen: list[dict] = []
        # frozen must cover `frozen_min_groups` (e.g. >= 2 distinct non-maths topics for the lecturer)
        for group, n in (spec.get("frozen_min_groups") or {}).items():
            topics_done: set[str] = set()
            for v in free:
                if len([f for f in frozen if f.get("group") == group]) >= n:
                    break
                if v.get("group") == group and v["topic"] not in topics_done:
                    frozen.append(v)
                    topics_done.add(v["topic"])
        for v in free:
            if len(frozen) >= need_f:
                break
            if v not in frozen:
                frozen.append(v)
        frozen = frozen[:need_f] if need_f else []
        rest = [v for v in free if v not in frozen]
        for v in frozen:
            split[(teacher, v["id"])] = "frozen"
        for i, v in enumerate(rest):
            split[(teacher, v["id"])] = "dev" if i < need_d else "train"
    for name, spec in src["distractors"].items():
        for v in spec["videos"]:
            split[(name, v["id"])] = "distractor"
    return split


def load_locked() -> dict[tuple, str]:
    if not SPLITS.exists():
        return {}
    return {(t, v): sp for t, vids in json.loads(SPLITS.read_text())["splits"].items() for v, sp in vids.items()}


def save_locked(seed: int, split: dict[tuple, str]) -> None:
    """Add new assignments. An id already in splits.json is never changed or removed."""
    merged = load_locked()
    for key, sp in split.items():
        merged.setdefault(key, sp)
    tree: dict[str, dict[str, str]] = {}
    for (t, v), sp in merged.items():
        tree.setdefault(t, {})[v] = sp
    _write(SPLITS, json.dumps({"note": "authoritative video split, written by collect.py; never edit an existing line",
                               "seed": seed, "splits": tree}, indent=1) + "\n")


def build(only: str | None, force: bool, manifest_only: bool, threads: int, punct: bool = False) -> None:
    src = json.loads(SOURCES.read_text())
    man_path = DATA / "manifest.json"
    old_entries = json.loads(man_path.read_text()) if man_path.exists() else []
    old = {(e["teacher"], e["video_id"]): e["split"] for e in old_entries}
    locked = load_locked()
    for key, sp in locked.items():
        if old.get(key, sp) != sp:
            print(f"  WARNING {key[0]}/{key[1]}: manifest says {old[key]}, splits.json says {sp}; using splits.json",
                  file=sys.stderr)
    split = assign_splits(src, {**old, **locked})
    save_locked(src["seed"], split)  # before any fetch: a failure must not lose an assignment
    had_punct = {(e["teacher"], e["video_id"]) for e in old_entries if e.get("punct")}
    groups = {**src["teachers"], **src["distractors"]}
    entries, skipped, stale = [], [], []  # stale: files of an old location, deleted after the manifest is written
    spend = {"videos": 0, "input_tokens": 0, "output_tokens": 0, "missed_words": 0}
    for teacher, spec in groups.items():
        for v in spec["videos"]:
            key = (teacher, v["id"])
            source = v.get("source") or spec.get("source") or src["default_source"]
            try:
                if manifest_only or (only and only != teacher):
                    p = _find_raw(teacher, v["id"])
                    if not p:
                        raise RuntimeError("no raw record on disk")
                    raw = json.loads(p.read_text())
                else:
                    raw = collect_one(teacher, v["id"], source, force, threads)
            except Exception as e:
                skipped.append({"teacher": teacher, "video_id": v["id"], "why": str(e)[:200]})
                print(f"  SKIP {teacher}/{v['id']}: {str(e)[:120]}", flush=True)
                p = _find_raw(teacher, v["id"])
                if not p:
                    continue
                raw = json.loads(p.read_text())  # keep the row from the record already on disk
            # move raw + text to the directory its split demands (frozen lives apart)
            dest = _dir(teacher, split[key])
            dest.mkdir(parents=True, exist_ok=True)
            cur = _find_raw(teacher, v["id"])
            if cur.parent != dest:
                _write(dest / cur.name, cur.read_text())
                stale += [cur, cur.with_suffix(".txt")]
            if punct and not (only and only != teacher):
                try:
                    if punctuate_one(raw, v.get("trim", ())):
                        _write(dest / f"{v['id']}.json", json.dumps(raw, ensure_ascii=False, indent=1))
                except Exception as e:
                    skipped.append({"teacher": teacher, "video_id": v["id"], "why": f"punctuate: {str(e)[:180]}"})
                    print(f"  PUNCT FAILED {teacher}/{v['id']}: {str(e)[:120]}", flush=True)
            try:
                text, punct_model = final_text(raw, v.get("trim", ()))
            except RuntimeError as e:
                skipped.append({"teacher": teacher, "video_id": v["id"], "why": str(e)[:200]})
                continue
            if punct_model:
                spend["videos"] += 1
                spend["missed_words"] += raw["punct"]["missed_words"]
                for k in ("input_tokens", "output_tokens"):
                    spend[k] += raw["punct"]["usage"][k]
            _write(dest / f"{v['id']}.txt", text + "\n")
            entries.append({
                "teacher": teacher, "video_id": v["id"], "title": raw.get("title"), "topic": v["topic"],
                "words": n_words(text), "source": raw.get("caption_kind"), "split": split[key], "punct": punct_model,
                "path": str((dest / f"{v['id']}.txt").relative_to(DATA)), "duration_s": raw.get("duration"),
                "upload_date": raw.get("upload_date"), "channel": raw.get("channel"),
                **({"group": v["group"]} if v.get("group") else {}),
                **({"narrator_evidence": v["narrator"]} if v.get("narrator") else {}),
                **({"narrator_credit": v["credit"]} if v.get("credit") else {}),
                **({"trim": v["trim"]} if v.get("trim") else {}),
                **({"note": v["note"]} if v.get("note") else {}),
            })
            print(f"  {split[key]:10s} {teacher}/{v['id']} {entries[-1]['words']:6d} w  {raw.get('caption_kind')}  punct={punct_model}", flush=True)
    built = {(e["teacher"], e["video_id"]) for e in entries}
    wanted = {(t, v["id"]) for t, spec in groups.items() for v in spec["videos"]}
    problems = [f"{t}/{v}: listed in sources.json but has no manifest row" for t, v in sorted(wanted - built)]
    problems += [f"{t}/{v}: {split_} video in splits.json is gone from sources.json"
                 for (t, v), split_ in sorted(load_locked().items()) if t in src["teachers"] and (t, v) not in wanted]
    problems += [f"{t}/{v}: punctuation lost (run --punctuate)"
                 for t, v in sorted(had_punct & built) if not next(e for e in entries if (e["teacher"], e["video_id"]) == (t, v))["punct"]]
    for e in entries:  # offline narrator check
        if e.get("narrator_evidence") == "yt_credit" and "sal" not in e.get("narrator_credit", "").lower():
            problems.append(f"{e['teacher']}/{e['video_id']}: no recorded credit line naming Sal")
        if e.get("narrator_evidence") == "pre2011" and not (e.get("upload_date") or "9") < "20110101":
            problems.append(f"{e['teacher']}/{e['video_id']}: uploaded {e.get('upload_date')}, not before 2011")
    DATA.mkdir(exist_ok=True)
    _write(man_path, json.dumps(entries, ensure_ascii=False, indent=1))
    for p in stale:
        p.unlink(missing_ok=True)
    import faster_whisper
    import yt_dlp
    (DATA / "manifest.meta.json").write_text(json.dumps({
        "seed": src["seed"], "default_source": src["default_source"], "normalise_version": NORMALISE_VERSION,
        "asr_setup": ASR, "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        "versions": {"yt_dlp": yt_dlp.version.__version__, "faster_whisper": faster_whisper.__version__},
        "split_rule": "whole video; seen videos = train; per teacher random.Random(f'{seed}:{teacher}').shuffle over the "
                      "unseen videos in sources.json order, frozen first (frozen_min_groups), then dev, rest train; "
                      "assignments in tools/corpus/splits.json are never changed by a re-run",
        "punctuation": {**spend, "model": _punct().MODEL, "version": _punct().VERSION,
                        "cost_usd": _punct().cost_usd(spend), "words_locked": True,
                        "note": "tokens and cost of the punct records now on disk (one pass per video)"},
        "trimmed": {f"{e['teacher']}/{e['video_id']}": e["trim"] for e in entries if e.get("trim")},
        "skipped": skipped,
        "problems": problems,
    }, indent=1))
    for d in (DATA, AUDIO.parent):  # belt and braces: nothing under data/ or the cache is ever committed
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitignore").write_text("*\n")
    by: dict[tuple, list[int]] = {}
    for e in entries:
        by.setdefault((e["teacher"] if e["split"] != "distractor" else "_distractors", e["split"]), []).append(e["words"])
    for (t, s), w in sorted(by.items()):
        print(f"{t:14s} {s:10s} {len(w):3d} videos {sum(w):7d} words")
    if skipped or problems:
        print(f"\n!!! CORPUS INCOMPLETE OR SUSPECT: {len(skipped)} failed, {len(problems)} problems !!!", file=sys.stderr)
        for line in [f"{s['teacher']}/{s['video_id']}: {s['why']}" for s in skipped] + problems:
            print(f"  {line}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", help="one teacher or distractor name")
    ap.add_argument("--force", action="store_true", help="re-fetch even if the raw record exists")
    ap.add_argument("--manifest-only", action="store_true", help="no network: rebuild text + manifest from raw records")
    ap.add_argument("--threads", type=int, default=0, help="ASR CPU threads (0 = library default)")
    ap.add_argument("--punctuate", action="store_true", help="add the punctuation pass where missing (Claude API)")
    a = ap.parse_args()
    if a.force and not a.punctuate:
        ap.error("--force re-fetches the tracks: add --punctuate so no video ends up unpunctuated")
    build(a.only, a.force, a.manifest_only, a.threads, a.punctuate)
