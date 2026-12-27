"""Where real text lands on the position scale (0 = other-educator median, 1 = same-teacher median), to set the bars.

  uv run python eval/v2/thresholds.py --teacher 3b1b      -> results/thresholds_<teacher>.json
Reference = the teacher's frozen videos, exactly as run.py uses them. One value per real video (mean over its
windows), because windows of one video are not independent.
"""
import argparse
import statistics

import numpy as np
from stats import auc, rnd
from text import V2, frozen_filter, frozen_reference, load_corpus, save_json, windows
from verifiers import Scorer

VERIFIERS = ("imp_margin", "delta_cos", "lambdag")
RANK = {"imp_margin": "rank_imp", "delta_cos": "rank_delta_cos", "lambdag": "rank_lambdag"}


def run(T, L=1000, per_video=2):
    docs, info = load_corpus()
    frozen_reference(docs, T)
    sc = Scorer(docs, ref_filter=frozen_filter(docs))
    vids = []
    for d in docs:
        if d["teacher"] == T and d["split"] == "frozen":
            continue
        rs = [sc.score(w, T, q_author=d["teacher"], q_video=d["video_id"], rank=d["teacher"] == T)
              for w in windows(d["tokens"], L, min_frac=0.6)[:per_video]]
        rs = [r for r in rs if r]
        if rs:
            vids.append({"same": d["teacher"] == T, "edu": d["teacher"], "rs": rs})
    out = {"teacher": T, "words": L, "corpus": info, "n_same_videos": sum(v["same"] for v in vids),
           "n_other_videos": sum(not v["same"] for v in vids), "verifiers": {}}
    for k in VERIFIERS:
        same = [statistics.mean(r[k] for r in v["rs"]) for v in vids if v["same"]]
        other = [statistics.mean(r[k] for r in v["rs"]) for v in vids if not v["same"]]
        f, c = statistics.median(other), statistics.median(same)

        def pos(x, q, f=f, c=c):
            return rnd((np.percentile(x, q) - f) / (c - f), 2)
        near = [r[RANK[k]] == 1 for v in vids if v["same"] for r in v["rs"]]
        near3 = [r[RANK[k]] <= 3 for v in vids if v["same"] for r in v["rs"]]
        out["verifiers"][k] = {"auc_by_video": rnd(auc(same, other)), "other_p75": pos(other, 75),
                               "other_p90": pos(other, 90), "other_p95": pos(other, 95), "same_p5": pos(same, 5),
                               "same_p10": pos(same, 10), "same_p25": pos(same, 25),
                               "real_nearest_share": rnd(sum(near) / len(near), 2),
                               "real_top3_share": rnd(sum(near3) / len(near3), 2), "n_windows": len(near)}
    # how a bar behaves on real text: share of real videos that reach it on at least two of the three verifiers
    med = {k: [statistics.median(statistics.mean(r[k] for r in v["rs"]) for v in vids if v["same"] is side)
               for side in (False, True)] for k in VERIFIERS}

    def passes(v, bar):
        return sum((statistics.mean(r[k] for r in v["rs"]) - med[k][0]) / (med[k][1] - med[k][0]) >= bar
                   for k in VERIFIERS) >= 2
    out["pass_two_of_three"] = {str(b): {side: rnd(statistics.mean(passes(v, b) for v in vids if v["same"] is flag), 2)
                                         for side, flag in (("same_teacher", True), ("other_educators", False))}
                                for b in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--teacher", required=True)
    a = ap.parse_args()
    res = run(a.teacher)
    save_json(V2 / "results" / f"thresholds_{a.teacher}.json", res)
    print(a.teacher, res["n_same_videos"], res["n_other_videos"])
    for k, v in res["verifiers"].items():
        print(" ", k, v)
    print("  pass on two of three:", res["pass_two_of_three"])
