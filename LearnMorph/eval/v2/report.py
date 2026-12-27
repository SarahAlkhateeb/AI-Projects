"""Render report.md from the result files, so every number in it can be traced to results/*.json.

  uv run python eval/v2/report.py                # writes eval/v2/report.md
  uv run python eval/v2/report.py --show <tag>   # print the score table of any run.py result

Worded conclusions go through claim(condition, text): if a rerun makes one false, rendering stops there instead of
printing a stale sentence.
"""
import argparse
import json

import llm
from text import V2

R = V2 / "results"
V3 = ("imp_margin", "delta_cos", "lambdag")
TEACHERS = ("3b1b", "lecturer")
KINDS = {"script": "pipeline", "fewshot": "few-shot, any train video", "fewshot_equal": "few-shot, pipeline's 3 videos",
         "unstyled": "unstyled"}


def read(name):
    return json.loads((R / f"{name}.json").read_text())


def fmt(x, nd=2):
    return "n/a" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def ci(x):
    return "" if not x else f" [{x[0]:.2f}, {x[1]:.2f}]"


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
                      *("| " + " | ".join(map(str, r)) + " |" for r in rows)])


def claim(ok, text):
    if not ok:
        raise SystemExit(f"report.py: this sentence is no longer true of results/, rewrite it:\n  {text}")
    return text


def validity_table(val, luar):
    lengths, rows = sorted(val["by_length"], key=int), []
    for v, names in ((val, ("imp", "imp_margin", "delta_cos", "delta_burrows", "lambdag")), (luar, ("luar_raw",))):
        for n in names:
            at = {L: v["by_length"].get(L, {}).get(n) for L in lengths}
            ok = [L for L in lengths if at[L] and at[L]["keep"]]
            rows.append([n, *(f"{fmt(s['auc'])}{ci(s['ci95'])}" if s else "n/a" for s in at.values()),
                         f"from {ok[0]} words" if ok else "**rejected**"])
    return table(["verifier", *(f"{L} words" for L in lengths), "kept"], rows)


def teacher_table(val, luar, L):
    rows = []
    for n in ("imp_margin", "delta_cos", "lambdag", "delta_burrows"):
        by = val["by_length_target_candidates_only"][L]
        rows.append([n, *(f"{fmt(by[t][n]['auc'])}{ci(by[t][n]['ci95'])}" for t in TEACHERS)])
    rows.append(["luar_raw", *(fmt(luar["by_length"][L]["luar_raw"]["auc_by_teacher"][t]) for t in TEACHERS)])
    return table([f"{L} words", *(f"candidate = {t}" for t in TEACHERS)], rows)


def items(tr, kind):
    return [i for i in tr["items"] if i["kind"] == kind and "verifiers" in i]


def score_table(tr, luar=None):
    """One row per pipeline script, one per control group (mean [95% by script])."""
    lu = {i["name"]: i["verifiers"]["luar_raw"]["position"] for i in (luar or {"items": []})["items"]}
    rows = []
    for it in items(tr, "script"):
        rows.append([it["name"], it["words"], *(fmt(it["verifiers"][v]["position"]) for v in V3), fmt(lu.get(it["name"])),
                     " / ".join(str(it["nearest"][k]["rank"]) for k in ("imp", "delta_cos", "lambdag")),
                     it["lift"]["longest_ngram"]])
    for k, g in tr["groups"].items():
        if g and k != "script":
            its = items(tr, k)
            ls = [lu[i["name"]] for i in its if i["name"] in lu]
            rows.append([f"{KINDS.get(k, k)} (n={g['n_scripts']})", "", *(
                fmt(g["position_mean"][v]) + ci(g["position_ci95_by_script"][v]) for v in V3),
                f"{sum(ls) / len(ls):.2f}" if ls else "n/a", "", max(i["lift"]["longest_ngram"] for i in its)])
    n_edu = tr["items"][0]["nearest"]["imp"]["of"]
    return table(["text", "words", *V3, "luar_raw", f"rank of teacher among {n_edu} (imp / delta / lambdaG)",
                  "longest copied run"], rows)


def against(tr, kind, luar=None):
    """Each pipeline script against the range of one control group: 'below', 'inside' or 'above', per method."""
    out = {}
    lu = {i["name"]: i["verifiers"]["luar_raw"]["position"] for i in (luar or {"items": []})["items"]}
    methods = {v: (lambda i, v=v: i["verifiers"][v]["position"]) for v in V3}
    if lu:
        methods["luar_raw"] = lambda i: lu[i["name"]]
    for m, get in methods.items():
        xs = [get(i) for i in items(tr, kind)]
        out[m] = ["below" if get(s) < min(xs) else "above" if get(s) > max(xs) else "inside" for s in items(tr, "script")]
    return out


def disc_table(base):
    keys = (("real_vs_generated", "real vs pipeline"), ("real_vs_unstyled", "real vs unstyled"),
            ("real_vs_fewshot", "real vs few-shot, any"), ("real_vs_fewshot_equal", "real vs few-shot, same 3 videos"),
            ("control_real_vs_real_same_teacher", "control: teacher vs same teacher"),
            ("control_real_vs_real_other_educators", "control: teacher vs other educators"))
    rows = [[name, *(f"{fmt(base[t]['discriminator'][k]['auc'])}{ci(base[t]['discriminator'][k].get('ci95'))}"
                     for t in TEACHERS)] for k, name in keys]
    return table(["AUC, 0.5 = cannot be told apart", *TEACHERS], rows)


def judge_section(base):
    if any("per_item" not in base[t]["judge"] for t in TEACHERS):
        return "The Gemini judge was not run for these results (`no_judge: true`), so there is no judge table."
    rows, failed = [], []
    for t in TEACHERS:
        j = base[t]["judge"]
        failed.append(f"{t} {j['n_pairs_failed']}")
        for name, tasks in j["per_item"].items():
            tries = list(tasks.values())
            rows.append([name if "/" in name else f"{name} ({t})",
                         *(fmt(tasks.get(k, {}).get("x_picked")) for k in ("rvg", "attr_vs_other", "attr_vs_real")),
                         fmt(sum(x["cannot_tell"] for x in tries) / len(tries)),
                         fmt(sum(x["order_consistent"] for x in tries) / len(tries))])
    j = base[TEACHERS[0]]["judge"]
    n = max(x["n_pairs"] for tasks in j["per_item"].values() for x in tasks.values())
    return (f"`{j['model']}`, {n} pairs per cell, each asked in both orders; pairs that failed: {', '.join(failed)}. Cells are "
            "the share of answers that picked the text. Too few pairs to rank anything.\n\n" + table(
                ["text", "called the real human (vs real teacher)", "called the teacher (vs other educator)",
                 "called the teacher (vs real teacher)", "cannot tell", "same answer in both orders"], rows) + "\n\n" + claim(
                    all(base[t]["judge"]["control_real_teacher_vs_other"]["x_picked"] == 1 for t in TEACHERS),
                    "Control: shown real text by the teacher against another educator, the judge picks the teacher every time. "
                    "It rarely prefers a generated text to the real teacher."))


def render():
    val, luv = read("validity"), read("luar_validity")
    res = {t: read(f"baseline_{t}") for t in TEACHERS}
    base = {t: res[t]["teachers"][t] for t in TEACHERS}
    maths = {t: read(f"maths_{t}")["teachers"][t] for t in TEACHERS}
    luar = {t: read(f"luar_baseline_{t}") for t in TEACHERS}
    thr = {t: read(f"thresholds_{t}") for t in TEACHERS}
    cross = read("cross_topic")
    matched = [read(p.stem) for p in sorted(R.glob("topic_matched_*.json"))]
    topic = [x["teachers"]["3b1b"] for x in matched]
    shas = {x["corpus"]["manifest_sha1"] for x in (val, luv, cross, *res.values(), *luar.values(), *thr.values(), *matched,
                                                   *(read(f"maths_{t}") for t in TEACHERS))}
    if len(shas) != 1:
        raise SystemExit(f"results/ mixes corpora: {shas}. Rerun everything on one manifest.")
    corpus, spend = val["corpus"], llm.spend()
    by = val["by_length"]

    def lo_hi(L, names=V3):
        xs = [by[L][n]["auc"] for n in names]
        return f"{min(xs):.2f}-{max(xs):.2f}"

    verdict = {(t, ref, k): against(src[t], k, luar[t] if ref == "all" else None) for t in TEACHERS
               for ref, src in (("all", base), ("maths", maths)) for k in ("fewshot", "fewshot_equal")}
    flat = {k: [x for v in d.values() for x in v] for k, d in verdict.items()}

    def tally(*k):
        f = flat[k]
        return f"{f.count('below')} below, {f.count('inside')} inside, {f.count('above')} above"
    burrows = [by[L]["delta_burrows"]["auc_by_teacher"]["lecturer"] for L in by]
    lg = val["by_length_target_candidates_only"]["500"]["lecturer"]["lambdag"]
    pair = {t: thr[t]["pass_two_of_three"]["0.6"] for t in TEACHERS}
    pair8 = {t: thr[t]["pass_two_of_three"]["0.8"] for t in TEACHERS}
    unst = [i["verifiers"][v]["position"] for tr in topic for i in items(tr, "unstyled") for v in V3]
    d = {t: base[t]["discriminator"] for t in TEACHERS}
    gen_auc = [d[t][k]["auc"] for t in TEACHERS for k in ("real_vs_generated", "real_vs_unstyled", "real_vs_fewshot",
                                                          "real_vs_fewshot_equal")]
    gm = {t: base[t]["groups"] for t in TEACHERS}
    ahead = {t: [v for v in V3 if gm[t]["script"]["position_mean"][v] > gm[t]["unstyled"]["position_mean"][v]]
             for t in TEACHERS}
    subj = [[name, *(fmt(s["1000"][v]["auc"]) + ci(s["1000"][v]["ci95"]) for v in V3)]
            for name, s in cross["tests"].items()]
    bars = [[t, *(f"{thr[t]['verifiers'][v]['other_p95']} / {thr[t]['verifiers'][v]['same_p10']} / "
                  f"{thr[t]['verifiers'][v]['real_nearest_share']:.0%}" for v in V3)] for t in TEACHERS]
    passes = [[b, *(f"{thr[t]['pass_two_of_three'][b][s]:.0%}" for t in TEACHERS for s in ("same_teacher", "other_educators"))]
              for b in thr["3b1b"]["pass_two_of_three"]]
    lect = thr["lecturer"]["verifiers"]
    vs_rows = [[t, {"all": "all frozen videos", "maths": "frozen maths videos only"}[ref], KINDS[k],
                *(" / ".join(verdict[t, ref, k][v]) for v in V3), " / ".join(verdict[t, ref, k].get("luar_raw", ["n/a"]))]
               for t, ref, k in verdict]
    return f"""# Style eval v2: report (WS3)

Generated by `uv run python eval/v2/report.py` from `results/*.json`. Do not edit by hand.
Corpus: manifest sha1 `{corpus['manifest_sha1']}`, {corpus['n_videos']} videos, {len(corpus['educators'])} educators,
{sum(e['words'] for e in corpus['educators'].values()):,} words. All results below come from that manifest.
Every script-level statement rests on **{gm['3b1b']['script']['n_scripts']} pipeline scripts per teacher and one topic: provisional**.

## Answers first

1. {claim(all(by["500"][n]["keep"] for n in V3) and min(by["500"][n]["auc"] for n in V3) >= .9,
   f"**Style can be measured without an LLM.** Three topic-masked verifiers separate real teachers with AUC {lo_hi('500')} at 500 words and {lo_hi('1000')} at 1,000 (bar: 0.80), and each passes for both target teachers separately.")}
2. {claim(flat["3b1b", "all", "fewshot_equal"].count("above") == 0 and flat["lecturer", "all", "fewshot_equal"].count("above") <= 1,
   "**The pipeline has not been shown to beat a plain few-shot prompt given the same three videos.** Script by script and method by method, against the range of five few-shot texts: 3b1b " + tally("3b1b", "all", "fewshot_equal") + "; lecturer " + tally("lecturer", "all", "fewshot_equal") + ".")}
3. {claim([[x[i] for x in verdict["lecturer", "maths", "fewshot_equal"].values()].count("above") for i in (0, 1)] == [3, 1],
   "**For the lecturer the answer depends on the reference.** Against only his frozen maths videos (the lesson is a maths topic) it is " + tally("lecturer", "maths", "fewshot_equal") + ": demo2 is ahead on every verifier, demo3 on one. Two scripts that disagree settle nothing.")}
4. {claim(all(gm[t]["fewshot"]["position_mean"][v] > gm[t]["fewshot_equal"]["position_mean"][v] for t, v in (("3b1b", "imp_margin"), ("3b1b", "delta_cos"), ("lecturer", "imp_margin"), ("lecturer", "delta_cos"), ("lecturer", "lambdag"))),
   "**Input matters about as much as method.** Letting few-shot draw on all train videos instead of three raises its mean on five of six teacher-verifier pairs. The fair comparison for the pipeline is therefore the equal-input one.")}
5. {claim(set(ahead["3b1b"]) == {"imp_margin"} and set(ahead["lecturer"]) == set(V3),
   "**Against an unstyled explainer** the pipeline mean is ahead on all three verifiers for the lecturer, but only on `imp_margin` for 3b1b.")}
6. {claim(min(gen_auc) > .95, f"**Everything generated is still easy to tell from real speech**: discriminator AUC {min(gen_auc):.2f}-{max(gen_auc):.2f}, few-shot included.")}

## Verifier validity (real text only; same teacher vs different teacher, split by whole video)

{validity_table(val, luv)}

A verifier is kept only if the pooled AUC **and** the AUC for each target teacher reach {val['keep_auc']:.2f}. Per teacher:

{teacher_table(val, luv, "500")}

- {claim(max(burrows) < .8, f"Burrows' Delta is rejected: for the lecturer it scores {min(burrows):.2f}-{max(burrows):.2f}, near chance, which the pooled figure hides.")}
- Weakest kept cell: `lambdag` for the lecturer at 500 words, {fmt(lg['auc'])}{ci(lg['ci95'])}. The interval reaches below 0.80, so use 1,000 words for him.
- `imp` and `imp_margin` are one verifier scored two ways. Count them once.
- `luar_raw` reads unmasked words, so it may partly follow topic. It is a cross-check, not one of the three.

**Subject control** (1,000 words). A lesson moves the teacher to a new subject, so validity must survive that:

{table(["test", *V3], subj)}

{claim(min(cross["tests"][k]["1000"][v]["auc"] for k in cross["tests"] if k.startswith("lecturer") for v in V3) < .8,
"The lecturer's style shifts with subject, so a one-subject reference is weak for him. His frozen split covers six subjects; keep it mixed, and treat the maths-only comparison below as a second view, not a pass/fail test.")}

## Baseline (0 = median other educator, 1 = median real held-out text by the teacher)

Topic of every text: {res['3b1b']['args']['topic'].lower()}. Group rows are means with 95% intervals over texts.

**3b1b**

{score_table(base['3b1b'], luar['3b1b'])}

**lecturer**

{score_table(base['lecturer'], luar['lecturer'])}

**lecturer, frozen maths videos only** (reference and both anchors restricted to maths)

{score_table(maths['lecturer'])}

**Pipeline against few-shot** (demo2 / demo3, each placed against the lowest-to-highest range of the five few-shot texts):

{table(["teacher", "reference", "compared with", *V3, "luar_raw"], vs_rows)}

Copied runs: real videos by the same teacher share up to {max(x['longest_ngram'] for x in base['3b1b']['lift_baseline']['real_same_teacher_other_videos'])} words in a row (3b1b) and {max(x['longest_ngram'] for x in base['lecturer']['lift_baseline']['real_same_teacher_other_videos'])} (lecturer) with each other.

{disc_table(base)}

The discriminator is saturated, so it cannot rank writers yet. Part of its signal may be transcription rather than
style: real text is auto-caption that a model re-punctuated, generated text is clean prose.

## Gemini judge (diagnostic only)

{judge_section(base)}

## Thresholds: corrections to PLAN.md section 6

Real text on the same scale, one value per video, 1,000-word windows. Cells: other educators' 95th percentile / the
teacher's own 10th percentile / share of the teacher's real windows for which the teacher is nearest.

{table(["", *V3], bars)}

Share of real videos that reach a bar on at least two of the three verifiers:

{table(["bar", "3b1b: own videos", "3b1b: other educators", "lecturer: own videos", "lecturer: other educators"], passes)}

| PLAN.md bar | Verdict | Recommended |
|---|---|---|
| Above the other-teacher floor on two verifiers | Too weak: unstyled 3b1b text already passes | Mean position **>= 0.6 on two of three**. Real videos pass {pair['3b1b']['same_teacher']:.0%} / {pair['lecturer']['same_teacher']:.0%} of the time, other educators' {pair['3b1b']['other_educators']:.0%} / {pair['lecturer']['other_educators']:.0%} (3b1b / lecturer) |
| Stretch: halfway to the ceiling (0.5) | Weaker than the pass bar above | Stretch **>= 0.8 on two of three** (real videos pass {pair8['3b1b']['same_teacher']:.0%} / {pair8['lecturer']['same_teacher']:.0%}) |
| Teacher is nearest in >= 70% of samples | Fine for 3b1b. Out of reach for the lecturer on two verifiers: his real text manages {lect['imp_margin']['real_nearest_share']:.0%} and {lect['delta_cos']['real_nearest_share']:.0%} | 3b1b: keep, on two verifiers. Lecturer: >= 50% on `lambdag` only (real text: {lect['lambdag']['real_nearest_share']:.0%}) |
| Clearly above the unstyled control | Keep | Intervals by script must not overlap, controls on the **same topic** |
| (none) | Add | Above the equal-input few-shot mean: a method must earn its complexity |
| (none) | Add | Longest copied run <= 10 words |
| Humans pick generated in >= 35% of pairs | Untested | Keep; also require >= 80% correct on real-vs-other pairs, or the panel cannot judge |

Use at least 5 scripts per writer version, on more than one topic.

**If a writer picks its candidates with some of these verifiers** (`writer_v3.py` ranks on `imp_margin` and `lambdag`),
those two are no longer independent evidence for it. Judge such versions on `delta_cos` and `luar_raw`.

## Limits

- **Topic-matched mode (`--reference-video`) inflates scores.** {claim(max(unst) > 1, f"On the four frozen 3b1b topics, an unstyled explainer scores {min(unst):.2f} to {max(unst):.2f} where 1 is the real teacher, because it shares its topic with the only reference video.")} Read it only as the gap to unstyled and few-shot texts on the same topic, never against 0.6. A milder form applies to any script on a frozen video's topic.
- **No human answers yet.** The kit builder pairs each script with the frozen video on its topic and writes nothing if the pair gives the answer away. The first two topic-matched scripts fail that check, so kits built from them (`--allow-leaky`) are for an informal look only.
- **One topic and one writer model** ({res['3b1b']['writer_model_for_controls']}) behind every generated text here.
- **Judge model.** The Google key is on the free tier, so the judge is a small model. Set `LM_V2_JUDGE_MODEL` once billing is on.
- **Simplifications:** no part-of-speech tagger (word list plus suffix classes); LambdaG uses 5-grams and one reference model per educator, not the paper's 10-grams and 100 samples. Validity was measured on these versions.

## API spend

${spend['total_usd']:.2f} recorded in `cache/usage.jsonl` when this report was rendered (cap $8). The ledger is shared, so runs of
`run.py` by other workstreams are included. Gemini is counted at paid prices although the key is on the free tier.

{table(["model", "calls", "input tokens", "output tokens", "USD"], [[m, f"{x['calls']:,}", f"{x['in']:,}", f"{x['out']:,}", f"{x['usd']:.3f}"] for m, x in spend["by_model"].items()])}

Sources and corrections to PLAN.md sections 1 and 8: `literature.md`.
"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--show", metavar="TAG", help="print the score table of results/<TAG>.json instead")
    a = ap.parse_args()
    if a.show:
        for t, tr in read(a.show)["teachers"].items():
            print(f"**{t}** (reference: {tr['mode']})\n\n{score_table(tr)}\n")
    else:
        (V2 / "report.md").write_text(render())
        print("->", V2 / "report.md")
