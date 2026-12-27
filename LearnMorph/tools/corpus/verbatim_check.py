"""Are human captions cleaner than the speech? Numbers, before bulk collection.

    uv run python tools/corpus/verbatim_check.py            # 2 already-seen videos per teacher
    uv run python tools/corpus/verbatim_check.py <id> ...   # other videos

Per video it compares four texts of the same audio:
    manual        human caption track
    yt_auto       YouTube's own ASR track (free second opinion, no punctuation)
    asr_plain     faster-whisper, no prompt
    asr_verbatim  faster-whisper, the corpus ASR setup (prompt that keeps fillers / restarts)
and prints filler rate, restart rate, mean sentence length and word error between them.
Results: data/_verbatim_check/results.json (metrics only; the transcripts stay in the cache).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C

DEFAULT = ["aircAruvnKk", "WUvTyaaNkzM", "rAof9Ld5sOg", "N2PpRnFqnqY"]  # all four are `train` (already seen)
FILLERS = {"um", "uh", "uhm", "umm", "er", "erm", "ah", "hmm", "mm", "eh"}
MARKERS = ["you know", "i mean", "let me", "so", "well", "right", "okay", "actually", "and"]
CACHE = C.ROOT / "runs" / "_cache" / "verbatim_check"


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", C.normalise(text).lower().replace("-", " "))


def metrics(text: str) -> dict:
    t = C.normalise(text)
    w = words(t)
    n = max(len(w), 1)
    per_k = lambda c: round(1000 * c / n, 2)  # noqa: E731
    joined = " " + " ".join(w) + " "
    sents = [s for s in re.split(r"(?<=[.?!])\s+", t) if s.strip()]
    rep1 = sum(1 for i in range(1, len(w)) if w[i] == w[i - 1])
    rep2 = sum(1 for i in range(2, len(w) - 1) if w[i:i + 2] == w[i - 2:i])
    out = {
        "words": len(w),
        "fillers_per_1k": per_k(sum(1 for x in w if x in FILLERS)),
        "dash_marks_per_1k": per_k(len(re.findall(r"--|\.\.\.", t))),       # written restart marks (punctuated sources)
        "repeat_word_per_1k": per_k(rep1),                                   # "the the": restart proxy that needs no punctuation
        "repeat_bigram_per_1k": per_k(rep2),                                 # "if I, if I"
        "mean_sentence_words": round(len(w) / len(sents), 1) if len(sents) > 5 else None,
        "sentences": len(sents),
    }
    for m in MARKERS:
        out[f"{m.replace(' ', '_')}_per_1k"] = per_k(joined.count(f" {m} "))
    return out


def align(ref: list[str], hyp: list[str]) -> dict:
    """Word-level Levenshtein with backtrace. WER = (S + D + I) / len(ref)."""
    n, m = len(ref), len(hyp)
    vocab = {w: i for i, w in enumerate(set(ref) | set(hyp))}
    r = np.array([vocab[w] for w in ref])
    h = np.array([vocab[w] for w in hyp])
    D = np.zeros((n + 1, m + 1), dtype=np.int32)
    D[0] = np.arange(m + 1)
    ar = np.arange(m + 1)
    for i in range(1, n + 1):
        cand = np.empty(m + 1, dtype=np.int32)
        cand[0] = i
        cand[1:] = np.minimum(D[i - 1, :-1] + (h != r[i - 1]), D[i - 1, 1:] + 1)
        D[i] = np.minimum.accumulate(cand - ar) + ar
    i, j, sub, dele, ins = n, m, [], [], []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and D[i, j] == D[i - 1, j - 1] + (ref[i - 1] != hyp[j - 1]):
            if ref[i - 1] != hyp[j - 1]:
                sub.append((ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and D[i, j] == D[i - 1, j] + 1:
            dele.append(ref[i - 1])
            i -= 1
        else:
            ins.append(hyp[j - 1])
            j -= 1
    top = lambda xs: [f"{k}x{c}" if isinstance(k, str) else f"{k[0]}→{k[1]}x{c}" for k, c in Counter(xs).most_common(12)]  # noqa: E731
    return {"wer": round((len(sub) + len(dele) + len(ins)) / max(n, 1), 4), "ref_words": n, "sub": len(sub),
            "only_in_ref": len(dele), "only_in_hyp": len(ins), "top_only_in_ref": top(dele), "top_only_in_hyp": top(ins),
            "top_sub": top(sub)}


def run(video_ids: list[str]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    results = {}
    for vid in video_ids:
        cache = CACHE / f"{vid}.json"
        rec = json.loads(cache.read_text()) if cache.exists() else {}
        if "manual" not in rec:
            meta = C.fetch_video(vid, want=("manual", "auto"))
            rec.update(title=meta["title"], duration=meta["duration"],
                       manual=C.segments_text(meta["tracks"]["manual"]["segments"]),
                       manual_lang=meta["tracks"]["manual"]["lang"],
                       yt_auto=C.segments_text(meta["tracks"]["auto"]["segments"]) if "auto" in meta["tracks"] else None)
        audio = C.fetch_audio(vid)
        for name, override in (("asr_verbatim", {}), ("asr_plain", {"initial_prompt": None})):
            if name not in rec:
                t = C.transcribe(audio, **override)
                rec[name] = C.segments_text(t["segments"])
                rec[name + "_speed"] = round(t["audio_s"] / t["asr_s"], 2)
                cache.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
                print(f"[{vid}] {name}: {t['audio_s']}s audio in {t['asr_s']}s ({rec[name + '_speed']}x realtime)", flush=True)
        cache.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
        texts = {k: rec[k] for k in ("manual", "yt_auto", "asr_plain", "asr_verbatim") if rec.get(k)}
        res = {"title": rec["title"], "duration": rec["duration"], "manual_lang": rec["manual_lang"],
               "speed_x_realtime": {k: rec.get(k + "_speed") for k in ("asr_plain", "asr_verbatim")},
               "metrics": {k: metrics(v) for k, v in texts.items()}, "wer": {}}
        W = {k: words(v) for k, v in texts.items()}
        for ref, hyp in (("asr_verbatim", "manual"), ("asr_plain", "manual"), ("yt_auto", "manual"), ("asr_verbatim", "yt_auto"),
                         ("asr_verbatim", "asr_plain")):
            if ref in W and hyp in W:
                res["wer"][f"{hyp}_vs_{ref}"] = align(W[ref], W[hyp])
        results[vid] = res
        print(f"\n== {vid}  {rec['title'][:60]}")
        cols = ["words", "fillers_per_1k", "dash_marks_per_1k", "repeat_word_per_1k", "repeat_bigram_per_1k", "mean_sentence_words",
                "so_per_1k", "and_per_1k", "you_know_per_1k", "i_mean_per_1k", "let_me_per_1k"]
        print(f"{'':13s}" + "".join(f"{c.replace('_per_1k', '/k')[:13]:>14s}" for c in cols))
        for k, m in res["metrics"].items():
            print(f"{k:13s}" + "".join(f"{m[c]!s:>14s}" for c in cols))
        for k, a in res["wer"].items():
            print(f"WER {k:26s} {a['wer']:.3f}  sub {a['sub']}  only_in_ref {a['only_in_ref']}  only_in_hyp {a['only_in_hyp']}")
            print(f"      only in {k.split('_vs_')[1]}: {a['top_only_in_ref'][:10]}")
            print(f"      only in {k.split('_vs_')[0]}: {a['top_only_in_hyp'][:10]}")
    out = C.DATA / "_verbatim_check"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    run(sys.argv[1:] or DEFAULT)
