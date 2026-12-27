# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = ["torch", "transformers==4.57.6", "einops", "numpy", "scipy"]
# ///
"""OPTIONAL third verifier: LUAR authorship embeddings (Rivera-Soto et al. 2021), kept out of the project env.

torch and transformers are not project dependencies, so this file declares its own (PEP 723) and runs in a
throwaway environment:

  uv run --script eval/v2/luar.py                       # validity on real text -> results/luar_validity.json
  uv run --script eval/v2/luar.py --scripts runs/demo2/scripts/3b1b.md --teacher 3b1b --tag baseline

Model: rrivera1849/LUAR-MUD at the revision pinned on its model card (Apache-2.0). It runs custom model code
(trust_remote_code); config.py and model.py at that revision were read on 2026-12-27 and only define the network.
If Hugging Face cannot be reached the script says so and exits 2; nothing else depends on it.

Two input variants are scored, because LUAR is known to lean on topic (arXiv 2311.07564: AUC 0.80 -> 0.55 as
topic control tightens):  raw = real words, names hidden;  masked = the same topic masking as the other verifiers
(out of distribution for the model, reported for comparison only).
Protocol matches validate.py: query = window of L words from one video; an educator is represented by the mean
embedding of up to PROFILE_WINDOWS reference windows that never include the query's video.
"""
import argparse
import statistics
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stats import auc_rows, cluster_bootstrap, rnd
from text import (
    V2,
    frozen_filter,
    frozen_reference,
    load_corpus,
    load_script,
    mask,
    name_masker,
    save_json,
    windows,
)

CHECKPOINT, REVISION = "rrivera1849/LUAR-MUD", "e4f6f815a47bf32cf555229011387a3d467a4162"
SEG_WORDS, MAX_TOKENS, PROFILE_WINDOWS = 50, 96, 4


def load_model():
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
        tok = AutoTokenizer.from_pretrained(CHECKPOINT, revision=REVISION)
        model = AutoModel.from_pretrained(CHECKPOINT, revision=REVISION, trust_remote_code=True).eval()
    except Exception as e:
        print(f"LUAR unavailable ({type(e).__name__}: {str(e)[:300]}). Skipped; the other verifiers do not need it.")
        raise SystemExit(2) from None

    def embed(word_list):
        """One 512-d vector for a list of words: the episode is every SEG_WORDS-word segment of the text."""
        segs = [" ".join(word_list[i:i + SEG_WORDS]) for i in range(0, len(word_list), SEG_WORDS)]
        b = tok(segs, padding=True, truncation=True, max_length=MAX_TOKENS, return_tensors="pt")
        with torch.inference_mode():
            v = model(input_ids=b["input_ids"].unsqueeze(0), attention_mask=b["attention_mask"].unsqueeze(0))[0]
        v = v.numpy().astype(np.float64)
        return v / (np.linalg.norm(v) + 1e-12)
    return embed


def views(text, hide):
    raw = hide(text).split()
    return {"raw": raw, "masked": mask(text)}


def word_windows(ws, n, min_frac=1.0):
    out = [ws[i:i + n] for i in range(0, len(ws), n)]
    return [w for w in out if len(w) >= n * min_frac]


class Bank:
    def __init__(self, docs, embed, L, variants=("raw",), per_video=4):
        hide = name_masker()
        self.rows = []  # one row per (doc, window, variant)
        for d in docs:
            v = views(d["text"], hide)
            wins = {"raw": word_windows(v["raw"], L, 0.6), "masked": windows(v["masked"], L, min_frac=0.6)}
            for variant in variants:
                for wi, w in enumerate(wins[variant][:per_video]):
                    self.rows.append({"teacher": d["teacher"], "video": d["video_id"], "window": wi,
                                      "variant": variant, "split": d["split"], "emb": embed(w)})

    def profile(self, edu, variant, excl_video, ok=lambda r: True):
        rs = [r for r in self.rows if r["teacher"] == edu and r["variant"] == variant and r["video"] != excl_video
              and ok(r)]
        if not rs:
            return None
        step = max(1, len(rs) // PROFILE_WINDOWS)
        m = np.mean([r["emb"] for r in rs[::step][:PROFILE_WINDOWS]], axis=0)
        return m / (np.linalg.norm(m) + 1e-12)

    def educators(self):
        return sorted({r["teacher"] for r in self.rows})


def validity(docs, embed, lengths, max_windows, variants=("raw",)):
    out = {}
    targets = sorted({d["teacher"] for d in docs if d["split"] != "distractor"})
    for L in lengths:
        bank = Bank(docs, embed, L, variants)
        for variant in variants:
            rows = []
            for q in [r for r in bank.rows if r["variant"] == variant and r["window"] < max_windows]:
                sims = {}
                for a in bank.educators():
                    p = bank.profile(a, variant, q["video"])
                    if p is not None:
                        sims[a] = float(q["emb"] @ p)
                for a, s in sims.items():
                    rows.append({"score": s, "same": a == q["teacher"], "cluster": q["video"], "cand": a,
                                 "nearest": max(sims, key=sims.get) == q["teacher"], "own": q["teacher"] in sims})
            if not any(r["same"] for r in rows) or all(r["same"] for r in rows):
                continue
            a = auc_rows(rows)
            same = [r for r in rows if r["same"]]
            by_t = {t: rnd(auc_rows([r for r in rows if r["cand"] == t])) for t in targets}
            out.setdefault(str(L), {})[f"luar_{variant}"] = {
                "auc": rnd(a), "ci95": cluster_bootstrap(rows, auc_rows, n=500), "auc_by_teacher": by_t,
                "keep": all(x is not None and x >= 0.80 for x in (a, *by_t.values())),  # same gate as validate.py
                "n_same": len(same), "n_diff": len(rows) - len(same), "n_videos": len({r["cluster"] for r in rows}),
                "own_teacher_nearest": rnd(sum(r["nearest"] for r in same) / len(same))}
            print(f"L={L} luar_{variant}: AUC={rnd(a)} n_same={len(same)} n_diff={len(rows) - len(same)}", flush=True)
    return out


def score_scripts(docs, embed, scripts, T):
    """Position of each script between the real floor (other educators) and ceiling (held-out same teacher)."""
    hide = name_masker()
    frozen_reference(docs, T)
    ok = frozen_filter(docs)  # bank rows carry teacher and split, so the same filter applies
    out, banks = [], {}
    for name, text in scripts.items():
        L = max([x for x in (250, 500, 750, 1000, 1500, 2000) if x <= len(text.split())] or [250])
        bank = banks[L] = banks.get(L) or Bank(docs, embed, L)
        res = {"name": name, "words": len(text.split()), "anchor_words": L, "reference": "frozen",
               "verifiers": {}}
        for variant in ("raw",):
            q = embed(views(text, hide)[variant])
            s = float(q @ bank.profile(T, variant, None, ok))
            ceiling, floor, sims = [], [], {}
            for r in bank.rows:
                if r["variant"] != variant or (r["teacher"] == T and r["split"] == "frozen"):
                    continue
                p = bank.profile(T, variant, r["video"], ok)
                if p is not None:
                    (ceiling if r["teacher"] == T else floor).append(float(r["emb"] @ p))
            for e in bank.educators():
                p = bank.profile(e, variant, None, ok)
                if p is not None:
                    sims[e] = float(q @ p)
            c, f = (statistics.median(ceiling) if ceiling else None), (statistics.median(floor) if floor else None)
            res["verifiers"][f"luar_{variant}"] = {
                "score": rnd(s, 4), "ceiling_median": rnd(c, 4), "floor_median": rnd(f, 4),
                "position": rnd((s - f) / (c - f)) if c is not None and f is not None and c > f else None,
                "beats_floor_share": rnd(sum(s > x for x in floor) / len(floor)) if floor else None,
                "rank": 1 + sum(v > sims[T] for e, v in sims.items() if e != T), "of": len(sims),
                "n_ceiling": len(ceiling), "n_floor": len(floor)}
        out.append(res)
        print(name, {k: (v["position"], v["rank"]) for k, v in res["verifiers"].items()}, flush=True)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scripts", nargs="*", default=[])
    ap.add_argument("--teacher")
    ap.add_argument("--extra", nargs="*", default=[], help="NAME=PATH control texts to score like scripts")
    ap.add_argument("--tag", default="run")
    ap.add_argument("--lengths", default="250,500,1000")
    ap.add_argument("--max-windows", type=int, default=4)
    a = ap.parse_args()
    docs, info = load_corpus()
    embed = load_model()
    if a.scripts:
        scripts = {f"{Path(p).parent.parent.name}/{Path(p).stem}": load_script(p) for p in a.scripts}
        scripts.update({k: load_script(v) for k, v in (x.split("=", 1) for x in a.extra)})
        res = {"corpus": info, "model": CHECKPOINT, "revision": REVISION, "teacher": a.teacher,
               "items": score_scripts(docs, embed, scripts, a.teacher)}
        out = V2 / "results" / f"luar_{a.tag}.json"
    else:
        res = {"corpus": info, "model": CHECKPOINT, "revision": REVISION, "profile_windows": PROFILE_WINDOWS,
               "by_length": validity(docs, embed, [int(x) for x in a.lengths.split(",")], a.max_windows)}
        out = V2 / "results" / "luar_validity.json"
    save_json(out, res)
    print("->", out)
