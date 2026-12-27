"""LearnMorph style eval v2: does a generated lesson sound like the real teacher, measured without an LLM gate?

  uv run python eval/v2/run.py --scripts runs/demo2/scripts/3b1b.md runs/demo3/scripts/3b1b.md --teacher 3b1b \
      --topic "How to spot a misleading chart" --tag my_run
  uv run python eval/v2/run.py --scripts runs/*/scripts/*.md --teacher auto --topic "..."   # teacher from file name
  uv run python eval/v2/run.py --scripts s.md --teacher 3b1b --reference-video <video_id>   # topic-matched mode
  -> eval/v2/results/<tag>.json

Per script: similarity to the teacher on each non-LLM verifier, placed between the real other-educator floor (0)
and the real same-teacher held-out ceiling (1); nearest-educator rank; verbatim lift. Per teacher: real-vs-generated
discriminator AUC; controls (unstyled LLM explainer, few-shot baseline) scored the same way; Gemini judge rates as a
diagnostic. Reference text: the teacher's FROZEN videos only; the run stops if they are missing. Run validate.py
first: a verifier counts only where its entry says keep: true.
"""
import argparse
import json
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks
import judge as jg
import llm
from stats import cluster_bootstrap, rnd
from text import (
    V2,
    clean,
    frozen_filter,
    frozen_reference,
    is_maths,
    load_corpus,
    load_script,
    mask,
    n_words,
    name_masker,
    raw_window,
    save_json,
    windows,
)
from verifiers import PRIMARY, Scorer

RANKS = ("rank_imp", "rank_delta_cos", "rank_lambdag")
ANCHOR_WORDS = (250, 500, 750, 1000, 1500, 2000)  # real windows are cut to the largest of these <= the script
CONTROLS = ("unstyled", "fewshot", "fewshot_equal")
SCRIPT_SYS = "You write educational video scripts."
PROSE = "Output only the words to be spoken, as plain prose paragraphs, no headings or stage directions."


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def script_name(path):
    p = Path(path)
    return f"{p.parent.parent.name}/{p.stem}" if p.parent.name == "scripts" else p.stem


def make_controls(topic, n, train_docs, same_docs, mask_names, seed, samples):
    """Control texts by the writer model, all length-matched, `samples` of each kind:
      unstyled       topic only
      fewshot        three ~300-word excerpts drawn from all of the teacher's train videos
      fewshot_equal  the same prompt, excerpts only from `same_docs`: the videos the scripts under test learned from
    Returns [(kind, sample index, text)]."""
    def few(kind, pool, i):
        rng = random.Random(f"{seed}-{kind}-{pool[0]['teacher']}-{i}")
        ex = [mask_names(raw_window(rng.choice(pool)["text"], 300, rng)) for _ in range(3)]
        return ("Here are three excerpts from transcripts of one teacher's videos.\n\n" +
                "\n\n".join(f"[excerpt {k + 1}] {e}" for k, e in enumerate(ex)) +
                f"\n\nWrite a script of about {n} words on: {topic}\nIt should sound as if this teacher is speaking: "
                f"same voice and way of teaching. Do not reuse their examples or subject matter. {PROSE}")
    jobs = [("unstyled", i, f"Write a clear explainer script of about {n} words on: {topic}\n{PROSE}")
            for i in range(samples)] + [("fewshot", i, few("fewshot", train_docs, i)) for i in range(samples)]
    if same_docs:
        jobs += [("fewshot_equal", i, few("fewshot_equal", same_docs, i)) for i in range(samples)]
    with ThreadPoolExecutor(5) as ex:
        texts = list(ex.map(lambda j: llm.claude(SCRIPT_SYS, j[2], sample=j[1]), jobs))
    return [(k, i, t) for (k, i, _), t in zip(jobs, texts, strict=True)]


def position(score, ceiling, floor):
    """Where a score sits between the floor median (0) and the ceiling median (1)."""
    if not ceiling or not floor:
        return None
    c, f = statistics.median(ceiling), statistics.median(floor)
    return None if c <= f else (score - f) / (c - f)


def place(score, ceil_rows, floor_rows, v):
    ceiling, floor = [r[v] for r in ceil_rows], [r[v] for r in floor_rows]
    pos = position(score, ceiling, floor)
    ci = None
    if pos is not None:  # uncertainty in the two anchors: resample whole real videos on each side
        both = [{**r, "side": "c", "cluster": "c:" + r["cluster"]} for r in ceil_rows] + \
               [{**r, "side": "f", "cluster": "f:" + r["cluster"]} for r in floor_rows]
        if min(len({r["cluster"] for r in ceil_rows}), len({r["cluster"] for r in floor_rows})) >= 3:
            ci = cluster_bootstrap(both, lambda rs: position(
                score, [r[v] for r in rs if r["side"] == "c"], [r[v] for r in rs if r["side"] == "f"]), n=500)
    return {"score": rnd(score, 4), "floor_median": rnd(statistics.median(floor), 4) if floor else None,
            "ceiling_median": rnd(statistics.median(ceiling), 4) if ceiling else None,
            "position": rnd(pos), "position_ci95_real_videos": ci,
            "beats_floor_share": rnd(sum(score > x for x in floor) / len(floor)) if floor else None,
            "beats_ceiling_share": rnd(sum(score > x for x in ceiling) / len(ceiling)) if ceiling else None}


def evaluate_teacher(T, scripts, docs, info, a, validity):
    tdocs = [d for d in docs if d["teacher"] == T]
    others = [d for d in docs if d["teacher"] != T]
    kw = {}
    if a.reference_video:
        ref = next((d for d in tdocs if d["video_id"] == a.reference_video), None)
        if not ref:
            raise SystemExit(f"--reference-video {a.reference_video} is not a video of {T}")
        mode, held, refdocs = "topic_matched", [d for d in tdocs if d is not ref], [ref]
        ref_filter = lambda d: d["teacher"] != T or d is ref  # noqa: E731
        kw = {"min_ref": min(1000, ref["words"])}
    else:
        mode, refdocs, ref_filter = "frozen", frozen_reference(docs, T), frozen_filter(docs)
        held = [d for d in tdocs if d["split"] != "frozen"]
        if a.reference_subject:  # reference, ceiling and floor all on one side of maths / non-maths
            def on_side(d):
                return is_maths(d) == (a.reference_subject == "maths")
            every_frozen, mode = ref_filter, f"frozen_{a.reference_subject}"
            refdocs = [d for d in refdocs if on_side(d)]
            ref_filter = lambda d: every_frozen(d) and (d["teacher"] != T or on_side(d))  # noqa: E731
            held, others = [d for d in held if on_side(d)], [d for d in others if on_side(d)]
    scorer = Scorer(docs, ref_filter=ref_filter, seed=a.seed, **kw)
    log(f"[{T}] mode={mode} reference={sum(d['words'] for d in refdocs)} words in {len(refdocs)} videos, "
        f"profile size W={scorer.W}, educators={len(scorer.educators)}")
    mask_names = name_masker()

    # ---- items: scripts, pooled scripts, controls
    items = [{"name": s["name"], "kind": "script", "text": s["text"]} for s in scripts]
    if len(scripts) > 1:
        items.append({"name": f"pooled/{T}", "kind": "pooled", "text": " ".join(s["text"] for s in scripts)})
    control_note = None
    if a.no_llm or not (a.topic or a.reference_video):
        control_note = "skipped: --no-llm" if a.no_llm else "skipped: pass --topic to generate the controls"
    else:
        # the title up to the first "|": what follows is the series or channel name
        topic = a.topic or refdocs[0]["title"].split("|")[0].strip()
        n = int(statistics.mean(len(s["text"].split()) for s in scripts) // 50 * 50)
        train = [d for d in tdocs if d["split"] == "train" and d not in refdocs]
        same = [d for d in train if d["video_id"] in set(a.pipeline_videos)]
        if len(same) != len(set(a.pipeline_videos)):
            raise SystemExit(f"--pipeline-videos must be train videos of {T}: found {[d['video_id'] for d in same]}")
        try:
            cdir = V2 / "results" / "controls"  # our own generated text, kept so luar.py can score it too
            cdir.mkdir(parents=True, exist_ok=True)
            for kind, i, text in make_controls(topic, n, train, same, mask_names, a.seed, a.control_samples):
                items.append({"name": f"{kind}{i + 1}/{T}", "kind": kind, "text": clean(text)})
                (cdir / f"{a.tag}__{kind}{i + 1}.md").write_text(text)
        except llm.LLMError as e:
            control_note = f"failed: {e}"
    for it in items:
        it["tokens"] = mask(it["text"])
        it["words"] = n_words(it["tokens"])

    # ---- real anchors, length-matched per 100-word bucket
    anchors = {}

    def real_anchor(L):
        if L not in anchors:
            ceil_rows, floor_rows = [], []
            for d in held:
                for wi, w in enumerate(windows(d["tokens"], L, min_frac=0.6)[:a.real_per_video]):
                    r = scorer.score(w, T, q_author=T, q_video=d["video_id"], rank=True)
                    if r:
                        ceil_rows.append({**r, "cluster": d["video_id"], "window": wi, "words": n_words(w)})
            per_edu = {}
            for d in others:
                if per_edu.get(d["teacher"], 0) >= a.floor_per_educator:
                    continue
                for wi, w in enumerate(windows(d["tokens"], L, min_frac=0.6)[:a.real_per_video]):
                    r = scorer.score(w, T, q_author=d["teacher"], q_video=d["video_id"])
                    if r:
                        floor_rows.append({**r, "cluster": d["video_id"], "educator": d["teacher"], "window": wi})
                        per_edu[d["teacher"]] = per_edu.get(d["teacher"], 0) + 1
            anchors[L] = (ceil_rows, floor_rows)
        return anchors[L]

    out_items = []
    for it in items:
        L = max([x for x in ANCHOR_WORDS if x <= it["words"]] or ANCHOR_WORDS[:1])
        ceil_rows, floor_rows = real_anchor(L)
        r0 = scorer.score(it["tokens"], T, rank=True)
        res = {"name": it["name"], "kind": it["kind"], "words": it["words"], "anchor_words": L,
               "n_ceiling_windows": len(ceil_rows), "n_ceiling_videos": len({r["cluster"] for r in ceil_rows}),
               "n_floor_windows": len(floor_rows), "n_floor_educators": len({r["educator"] for r in floor_rows}),
               "n_impostors": r0["n_impostors"], "leaky": r0["leaky"], "verifiers": {}, "nearest": {}}
        for v in PRIMARY:
            res["verifiers"][v] = {**place(r0[v], ceil_rows, floor_rows, v), "validity": validity(v, it["words"])}
        for rk in RANKS:
            res["nearest"][rk[5:]] = {"rank": r0[rk], "of": r0["n_impostors"] + 1, "target_is_nearest": r0[rk] == 1}
        res["lift"] = checks.lift(it["text"], {d["video_id"]: d["text"] for d in tdocs})
        out_items.append(res)
        log(f"[{T}] {it['name']:<22} {it['words']:>5}w  " + "  ".join(
            f"{v}={res['verifiers'][v]['position']}" for v in ("imp_margin", "delta_cos", "lambdag")) +
            f"  rank={[res['nearest'][k[5:]]['rank'] for k in RANKS]}  lift={res['lift']['longest_ngram']}")

    # ---- what real held-out text scores (the attainable values for the bars)
    real_summary = {}
    for L, (ceil_rows, floor_rows) in sorted(anchors.items()):
        real_summary[str(L)] = {
            "n_ceiling_windows": len(ceil_rows), "n_floor_windows": len(floor_rows),
            "target_is_nearest_share": {rk[5:]: rnd(sum(r[rk] == 1 for r in ceil_rows) / len(ceil_rows))
                                        for rk in RANKS} if ceil_rows else None,
            "ceiling_vs_floor_auc": {v: checks.auc_pair([r[v] for r in ceil_rows], [r[v] for r in floor_rows])
                                     for v in PRIMARY},
            "ceiling_position_p10_p90": {v: _spread([r[v] for r in ceil_rows], [r[v] for r in floor_rows])
                                         for v in PRIMARY} if ceil_rows and floor_rows else None}

    # ---- groups: the unit of analysis is the script
    groups = {k: group_summary([r for r in out_items if r["kind"] == k and "verifiers" in r])
              for k in ("script", *CONTROLS)}
    for k, g in groups.items():
        if g:
            log(f"[{T}] {k:<9} n={g['n_scripts']} position " + "  ".join(
                f"{v}={g['position_mean'][v]} {g['position_ci95_by_script'][v]}" for v in ("imp_margin", "delta_cos", "lambdag")))

    # ---- discriminator: real teacher vs generated scripts, held out by script / video
    real_t = {d["video_id"]: d["tokens"] for d in tdocs}
    gen = {it["name"]: it["tokens"] for it in items if it["kind"] == "script"}
    disc = {"real_vs_generated": checks.discriminate(real_t, gen, a.seed)}
    vids = sorted(real_t)
    disc["control_real_vs_real_same_teacher"] = checks.discriminate(
        {v: real_t[v] for v in vids[0::2]}, {v: real_t[v] for v in vids[1::2]}, a.seed)
    other_sample = {d["video_id"]: d["tokens"] for d in others[:: max(1, len(others) // 12)][:12]}
    disc["control_real_vs_real_other_educators"] = checks.discriminate(real_t, other_sample, a.seed)
    for kind in CONTROLS:  # the same test on the controls, for comparison
        texts = {it["name"]: it["tokens"] for it in items if it["kind"] == kind}
        if texts:
            disc[f"real_vs_{kind}"] = checks.discriminate(real_t, texts, a.seed)

    # ---- lift baselines: how much real text overlaps the teacher's other videos / other educators overlap
    lift_base = {"real_same_teacher_other_videos": [], "real_other_educators": []}
    for d in tdocs[:8]:
        r = checks.lift(d["text"][:8000], {x["video_id"]: x["text"] for x in tdocs if x is not d})
        lift_base["real_same_teacher_other_videos"].append({"video": d["video_id"], **r})
    for d in others[:: max(1, len(others) // 8)][:8]:
        r = checks.lift(d["text"][:8000], {x["video_id"]: x["text"] for x in tdocs})
        lift_base["real_other_educators"].append({"video": d["video_id"], **r})

    # ---- Gemini judge (diagnostic)
    jres = {"note": "skipped (--no-llm or --no-judge)"}
    if not (a.no_llm or a.no_judge):
        real_pool = refdocs if mode == "topic_matched" else held
        excerpt_pool = held if mode == "topic_matched" else refdocs
        rows = []
        for it in items:
            if it["kind"] == "script" or it["name"].startswith(tuple(f"{k}1/" for k in CONTROLS)):
                rows += jg.run_item(it["name"], it["text"], real_pool, others, excerpt_pool, mask_names,
                                    a.judge_pairs, a.seed)
        ctl_videos = [d for d in held if len(real_pool) > 1 or d not in real_pool][:a.judge_real_controls]
        for d in ctl_videos:
            rows += jg.run_item(f"real:{d['video_id']}", d["text"], real_pool, others, excerpt_pool, mask_names,
                                a.judge_pairs, a.seed, is_real_video=d["video_id"])
        errors = [r["error"] for r in rows if "error" in r]
        rows = [r for r in rows if "error" not in r]
        snames = [it["name"] for it in items if it["kind"] == "script"]
        rnames = [f"real:{d['video_id']}" for d in ctl_videos]
        jres = {"model": llm.JUDGE_MODEL, "thinking": llm.JUDGE_THINKING, "diagnostic_only": True,
                "passage_words": jg.PASSAGE, "n_pairs_failed": len(errors), "first_error": errors[0] if errors else None,
                "per_item": jg.summarise(rows),
                "scripts": {t: jg.group(rows, snames, t) for t in ("rvg", "attr_vs_other", "attr_vs_real")},
                "control_real_vs_real": jg.group(rows, rnames, "rvg"),
                "control_real_teacher_vs_other": jg.group(rows, rnames, "attr_vs_other"),
                "reasons_sample": []}  # reasons quote transcripts, so they stay in cache/ and out of results/
        log(f"[{T}] judge: {len(rows)} pairs done, {len(errors)} failed")

    return {"teacher": T, "mode": mode, "reference_videos": [d["video_id"] for d in refdocs],
            "reference_words": sum(d["words"] for d in refdocs), "profile_words": scorer.W,
            "n_educators": len(scorer.educators), "controls_note": control_note, "items": out_items,
            "groups": groups, "real_text": real_summary, "discriminator": disc, "lift_baseline": lift_base,
            "judge": jres}


def group_summary(srows):
    if not srows:
        return None
    def mean(x):
        return sum(r["p"] for r in x) / len(x)
    grp = {"n_scripts": len(srows), "position_mean": {}, "position_ci95_by_script": {}, "target_is_nearest_share": {}}
    for v in PRIMARY:
        rs = [{"cluster": r["name"], "p": r["verifiers"][v]["position"]} for r in srows
              if r["verifiers"][v]["position"] is not None]
        grp["position_mean"][v] = rnd(mean(rs)) if rs else None
        grp["position_ci95_by_script"][v] = cluster_bootstrap(rs, mean) if rs else None
    for rk in RANKS:
        grp["target_is_nearest_share"][rk[5:]] = rnd(
            sum(r["nearest"][rk[5:]]["target_is_nearest"] for r in srows) / len(srows))
    if len(srows) < 3:
        grp["note"] = "fewer than 3 scripts: no interval by script is given (it would be false precision)"
    return grp


def _spread(ceiling, floor):
    import numpy as np
    f, c = statistics.median(floor), statistics.median(ceiling)
    if c <= f:
        return None
    return [rnd((np.percentile(ceiling, 10) - f) / (c - f)), rnd((np.percentile(ceiling, 90) - f) / (c - f))]


def validity_lookup(info):
    """validity(verifier, words) -> {auc, keep} from results/validity.json at the nearest tested length <= words."""
    f = V2 / "results" / "validity.json"
    if not f.exists():
        return lambda v, w: {"status": "not validated: run eval/v2/validate.py"}
    val = json.loads(f.read_text())
    if val["corpus"].get("manifest_sha1") != info["manifest_sha1"]:
        return lambda v, w: {"status": "validity.json is for a different corpus: rerun eval/v2/validate.py"}
    lengths = sorted(int(x) for x in val["by_length"])

    def look(v, w):
        ok = [x for x in lengths if x <= w] or lengths[:1]
        s = val["by_length"][str(ok[-1])].get(v)
        return {"auc": s["auc"], "ci95": s["ci95"], "keep": s["keep"], "auc_by_teacher": s["auc_by_teacher"],
                "at_words": ok[-1]} if s else {"status": "n/a"}
    return look


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scripts", nargs="+", required=True, help=".md prose or *_beats.json")
    ap.add_argument("--teacher", required=True, help="teacher id, or 'auto' to read it from each file name")
    ap.add_argument("--topic", help="lesson topic, used to write the unstyled and few-shot controls")
    ap.add_argument("--reference-video", help="topic-matched mode: compare against this one (frozen) video")
    ap.add_argument("--reference-subject", choices=("maths", "non-maths"),
                    help="compare only with the teacher's frozen videos on this side, anchors restricted likewise")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-llm", action="store_true", help="no API calls at all: no controls, no judge")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--pipeline-videos", nargs="*", default=[], metavar="VIDEO_ID",
                    help="the train videos the scripts learned from: adds the equal-input control fewshot_equal")
    ap.add_argument("--control-samples", type=int, default=5, help="texts per control type (3+ gives intervals)")
    ap.add_argument("--judge-pairs", type=int, default=4, help="pairs per item and task (each asked in both orders)")
    ap.add_argument("--judge-real-controls", type=int, default=2, help="real videos run through the judge as controls")
    ap.add_argument("--real-per-video", type=int, default=2, help="real windows per video per length")
    ap.add_argument("--floor-per-educator", type=int, default=6)
    a = ap.parse_args()

    docs, info = load_corpus()
    targets = sorted({d["teacher"] for d in docs if d["split"] != "distractor"})
    by_teacher = {}
    for p in a.scripts:
        stem = Path(p).stem.replace("_beats", "")
        t = stem if a.teacher == "auto" else a.teacher
        if t not in targets:
            raise SystemExit(f"{p}: teacher '{t}' is not in the manifest (targets: {targets})")
        text = load_script(p)
        by_teacher.setdefault(t, []).append({"name": script_name(p), "path": str(p), "text": text})
    for scripts in by_teacher.values():  # names are the unit of the bootstrap, so they must be unique
        names = [x["name"] for x in scripts]
        for x in scripts:
            if names.count(x["name"]) > 1:
                x["name"] = str(Path(x["path"]).with_suffix(""))
        if len({x["name"] for x in scripts}) < len(scripts):
            raise SystemExit("the same script was passed twice")
    validity = validity_lookup(info)
    tag = a.tag = a.tag or f"{'-'.join(sorted(by_teacher))}_{time.strftime('%Y%m%d_%H%M%S')}"
    res = {"tag": tag, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "corpus": info,
           "provisional": len(info["educators"]) < 3,
           "args": {k: v for k, v in vars(a).items()}, "writer_model_for_controls": llm.WRITER_MODEL, "teachers": {}}
    for t, scripts in by_teacher.items():
        res["teachers"][t] = evaluate_teacher(t, scripts, docs, info, a, validity)
    res["llm_calls_this_run"] = dict(llm.calls)
    res["spend_total_usd_all_runs"] = llm.spend()
    out = V2 / "results" / f"{tag}.json"
    out.parent.mkdir(exist_ok=True)
    save_json(out, res)
    log(f"calls this run: {llm.calls}; total recorded spend ${res['spend_total_usd_all_runs']['total_usd']}")
    log(f"-> {out}")


if __name__ == "__main__":
    main()
