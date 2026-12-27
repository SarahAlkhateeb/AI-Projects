"""Validity first: can each verifier tell same-teacher from different-teacher on REAL text only?

Split is by whole video: a query is a window of L words from one video; the reference for every educator
never contains that video. A trial is (query, candidate educator); label same = the query's real teacher.
A verifier is kept at a length only if AUC >= 0.80 (KEEP_AUC) pooled over all educators AND for each target
teacher as the candidate on its own. Intervals resample whole query videos.

  uv run python eval/v2/validate.py                 # writes eval/v2/results/validity.json
  uv run python eval/v2/validate.py --lengths 500,1000 --max-windows 3
"""
import argparse
import itertools
import json
import time

from stats import auc_rows, cluster_bootstrap, rnd
from text import SENT_MARKS, V2, load_corpus, save_json, windows
from verifiers import PRIMARY, Scorer

KEEP_AUC = 0.80


def sample_videos(docs, per_educator):
    """At most `per_educator` videos per educator, evenly spaced, so two large teachers do not swamp the rest."""
    by = {}
    for d in docs:
        by.setdefault(d["teacher"], []).append(d)
    out = []
    for ds in by.values():
        step = max(1, len(ds) // per_educator)
        out += ds[::step][:per_educator]
    return out


def trials(docs, scorer, L, max_windows, candidates, use, per_educator):
    rows = []
    for d in sample_videos(docs, per_educator):
        ws = windows(d["tokens"], L)
        step = max(1, len(ws) // max_windows)
        for wi, w in enumerate(ws[::step][:max_windows]):
            for a in candidates:
                same = a == d["teacher"]
                r = scorer.score(w, a, q_author=d["teacher"], q_video=d["video_id"], use=use, rank=same)
                if r:
                    rows.append({**r, "same": same, "cand": a, "author": d["teacher"], "cluster": d["video_id"],
                                 "window": wi})
    return rows


def summarise(rows, names):
    out = {}
    for name in names:
        rs = [{**r, "score": r[name]} for r in rows if name in r]
        a = auc_rows(rs)
        out[name] = {"auc": rnd(a), "ci95": cluster_bootstrap(rs, auc_rows, n=500),
                     "n_same": sum(r["same"] for r in rs), "n_diff": sum(not r["same"] for r in rs),
                     "n_videos": len({r["cluster"] for r in rs}), "keep": bool(a is not None and a >= KEEP_AUC)}
    for name in ("imp", "delta_cos", "lambdag"):
        rs = [r for r in rows if r["same"] and f"rank_{name}" in r]
        if rs:
            out[name]["own_teacher_nearest"] = rnd(sum(r[f"rank_{name}"] == 1 for r in rs) / len(rs))
            out[name]["n_rank"] = len(rs)
    return out


def gate(pooled, per_teacher):
    """Set keep per verifier: the pooled AUC and every target teacher's own AUC must reach KEEP_AUC."""
    for name, s in pooled.items():
        s["auc_by_teacher"] = {t: v[name]["auc"] for t, v in per_teacher.items()}
        s["keep"] = all(a is not None and a >= KEEP_AUC for a in (s["auc"], *s["auc_by_teacher"].values()))
    return pooled


def run(lengths=(250, 500, 1000, 2000), max_windows=2, per_educator=8, use=("imp", "delta", "lambdag"),
        scorer_kw=None, log=print):
    docs, info = load_corpus()
    scorer = Scorer(docs, **(scorer_kw or {}))
    targets = sorted({d["teacher"] for d in docs if d["split"] != "distractor"})
    # candidates: every educator that still has a reference after losing any one video
    cands = [e for e in scorer.educators
             if all(scorer.can_be_candidate(e, d["video_id"]) for d in scorer.by_edu[e])]
    res = {"corpus": info, "ref_words": scorer.W, "candidates": cands, "n_educators": len(scorer.educators),
           "keep_auc": KEEP_AUC, "by_length": {}, "by_length_target_candidates_only": {},
           "leaky_reference": len(scorer.educators) < 3, "sentence_marks": SENT_MARKS,
           "settings": {"draws": scorer.draws, "iters": scorer.iters, "lg_draws": scorer.lg_draws, "N": scorer.N,
                        "max_windows": max_windows, "videos_per_educator": per_educator}}
    for L in lengths:
        t0 = time.time()
        rows = trials(docs, scorer, L, max_windows, cands, use, per_educator)
        if not any(r["same"] for r in rows) or all(r["same"] for r in rows):
            continue
        names = [n for n in PRIMARY if n in rows[0]]
        res["by_length"][str(L)] = summarise(rows, names)
        # the question the eval actually asks: is this text by target teacher T? (candidate = a target only)
        res["by_length_target_candidates_only"][str(L)] = {
            t: {k: {x: v[x] for x in ("auc", "ci95", "n_same", "n_diff")}
                for k, v in summarise([r for r in rows if r["cand"] == t], names).items()} for t in targets}
        gate(res["by_length"][str(L)], res["by_length_target_candidates_only"][str(L)])
        log(f"L={L}: {len(rows)} trials in {time.time() - t0:.0f}s  " +
            "  ".join(f"{k}={v['auc']}" for k, v in res["by_length"][str(L)].items()))
    kept = {}
    for name in PRIMARY:
        tested = sorted((int(L) for L, s in res["by_length"].items() if name in s), reverse=True)
        ok = list(itertools.takewhile(lambda L, name=name: res["by_length"][str(L)][name]["keep"], tested))
        kept[name] = {"min_words_for_auc_0.80": min(ok) if ok else None}  # it and every longer length passed
    res["kept"] = kept
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lengths", default="250,500,1000,2000")
    ap.add_argument("--max-windows", type=int, default=2, help="query windows per video per length")
    ap.add_argument("--videos-per-educator", type=int, default=8)
    ap.add_argument("--out", default=str(V2 / "results" / "validity.json"))
    a = ap.parse_args()
    res = run(tuple(int(x) for x in a.lengths.split(",")), a.max_windows, a.videos_per_educator)
    save_json(a.out, res)
    print(json.dumps(res["kept"], indent=1), "->", a.out)
