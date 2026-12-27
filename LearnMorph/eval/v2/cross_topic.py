"""Hardest real-text check, and the one closest to the use case: the teacher on a subject the reference never covers.

Reference for the target teacher = only the videos on one side (maths or non-maths); queries = the teacher's videos
on the OTHER side (label same) and every other educator's videos (label different).
  uv run python eval/v2/cross_topic.py     -> results/cross_topic.json
"""

from text import V2, is_maths, load_corpus, save_json, windows
from validate import sample_videos, summarise
from verifiers import PRIMARY, Scorer


def run(lengths=(500, 1000), per_educator=12, max_windows=2):
    docs, info = load_corpus()
    res = {"corpus": info, "tests": {}}
    for t in sorted({d["teacher"] for d in docs if d["split"] != "distractor"}):
        for ref_maths in (True, False):
            def keep(d, t=t, ref_maths=ref_maths):
                return d["teacher"] != t or is_maths(d) == ref_maths
            queries = [d for d in docs if d["teacher"] == t and is_maths(d) != ref_maths]
            sc = Scorer(docs, ref_filter=keep)
            if len(queries) < 3 or not sc.can_be_candidate(t):
                continue
            others = sample_videos([d for d in docs if d["teacher"] != t], 4)
            name = f"{t}: reference {'maths' if ref_maths else 'non-maths'}, queries {'non-maths' if ref_maths else 'maths'}"
            res["tests"][name] = {}
            for L in lengths:
                rows = []
                for d in sample_videos(queries, per_educator) + others:
                    for w in windows(d["tokens"], L)[:max_windows]:
                        same = d["teacher"] == t
                        r = sc.score(w, t, q_author=d["teacher"], q_video=d["video_id"], rank=same)
                        if r:
                            rows.append({**r, "same": same, "cluster": d["video_id"]})
                res["tests"][name][str(L)] = summarise(rows, PRIMARY)
    # same-subject control: only educators who teach maths, so the subject cannot separate them
    from validate import trials
    names = {d["teacher"] for d in docs if is_maths(d)}
    sub = [d for d in docs if d["teacher"] in names]
    sc = Scorer(sub)
    cands = [e for e in sc.educators if all(sc.can_be_candidate(e, d["video_id"]) for d in sc.by_edu[e])]
    res["maths_educators"] = sorted(names)
    res["tests"]["maths educators only, all candidates"] = {
        str(L): summarise(trials(sub, sc, L, max_windows, cands, ("imp", "delta", "lambdag"), 8), PRIMARY) for L in lengths}
    return res


if __name__ == "__main__":
    res = run()
    save_json(V2 / "results" / "cross_topic.json", res)
    for name, by_len in res["tests"].items():
        for L, s in by_len.items():
            print(f"{name} | {L} words | " + "  ".join(
                f"{k}={v['auc']} {v['ci95']} near={v.get('own_teacher_nearest')}" for k, v in s.items() if k != "imp"),
                f"n={s['imp']['n_same']}/{s['imp']['n_diff']}")
