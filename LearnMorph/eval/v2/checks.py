"""Real-vs-generated discriminator and verbatim-lift check. numpy/scipy only."""
from collections import Counter
from itertools import pairwise

import numpy as np
from scipy.optimize import minimize
from stats import auc, auc_rows, cluster_bootstrap, rnd
from text import windows, words

CHUNK = 150  # words per discriminator sample


# ----------------------------------------------------------------------------- discriminator
def _grams(tokens):
    return Counter(tokens) + Counter(pairwise(tokens))


def _fit_predict(train, test, top=1500, l2=1.0):
    """L2 logistic regression on masked 1-2-gram rates, classes weighted equally. Returns P(label=1) for test."""
    df = Counter(g for r in train for g in r["grams"])
    vocab = {g: i for i, (g, c) in enumerate(df.most_common(top)) if c >= 2}

    def mat(rows):
        X = np.zeros((len(rows), len(vocab)))
        for k, r in enumerate(rows):
            n = max(sum(r["grams"].values()), 1)
            for g, c in r["grams"].items():
                if g in vocab:
                    X[k, vocab[g]] = c / n
        return X
    Xtr, Xte = mat(train), mat(test)
    mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-9
    Xtr, Xte = (Xtr - mu) / sd, (Xte - mu) / sd
    y = np.array([r["label"] for r in train], float)
    w8 = np.where(y == 1, 0.5 / max(y.sum(), 1), 0.5 / max((1 - y).sum(), 1))

    def loss(p):
        z = Xtr @ p[:-1] + p[-1]
        ll = np.logaddexp(0, z) - y * z
        g = w8 * (1 / (1 + np.exp(-z)) - y)
        return (w8 * ll).sum() + l2 * (p[:-1] ** 2).sum() / (2 * len(y)), np.append(Xtr.T @ g + l2 * p[:-1] / len(y), g.sum())
    p = minimize(loss, np.zeros(Xtr.shape[1] + 1), jac=True, method="L-BFGS-B").x
    return 1 / (1 + np.exp(-(Xte @ p[:-1] + p[-1])))


def _rows(texts, label, per_cluster=12):
    """texts: {cluster_id: masked tokens}. One row per CHUNK-word window, at most per_cluster per cluster."""
    out = []
    for cid, toks in texts.items():
        ws = windows(toks, CHUNK)
        step = max(1, len(ws) // per_cluster)
        out += [{"cluster": cid, "label": label, "grams": _grams(w)} for w in ws[::step][:per_cluster]]
    return out


def discriminate(neg, pos, seed=0):
    """Cross-validated AUC for telling `pos` from `neg`, both {cluster_id: tokens}. Held out by whole cluster.

    0.5 = indistinguishable, 1.0 = always told apart. None when a side has fewer than 2 clusters.
    """
    if len(neg) < 2 or len(pos) < 2:
        return {"auc": None, "why": f"need >= 2 clusters per side, got {len(neg)} and {len(pos)}"}
    rn, rp = _rows(neg, 0), _rows(pos, 1)
    k = min(len(neg), len(pos), 5)
    rng = np.random.default_rng(seed)
    fold = {c: i % k for side in (neg, pos) for i, c in enumerate(rng.permutation(sorted(side, key=str)))}
    rows = rn + rp
    for f in range(k):
        test = [r for r in rows if fold[r["cluster"]] == f]
        train = [r for r in rows if fold[r["cluster"]] != f]
        for r, p in zip(test, _fit_predict(train, test), strict=True):
            r["score"] = float(p)
    for r in rows:
        r["same"] = bool(r["label"])
    few = min(len(neg), len(pos)) < 3
    return {"auc": rnd(auc_rows(rows)), "ci95": None if few else cluster_bootstrap(rows, auc_rows, n=500),
            "n_pos_clusters": len(pos), "n_neg_clusters": len(neg), "n_pos_chunks": len(rp), "n_neg_chunks": len(rn),
            "chunk_words": CHUNK, "folds": k}


def score_with(neg, pos, others):
    """Train on all of neg vs pos; mean P(generated) for each text in `others` ({name: tokens})."""
    train = _rows(neg, 0) + _rows(pos, 1)
    out = {}
    for name, toks in others.items():
        test = _rows({name: toks}, 1)
        out[name] = rnd(float(np.mean(_fit_predict(train, test)))) if test else None
    return out


# ----------------------------------------------------------------------------- verbatim lift
def lift(script_text, corpus_texts, share_n=6):
    """Longest word n-gram a text shares with any text in `corpus_texts` ({id: raw text}), plus the share of
    its `share_n`-grams found there. Case and punctuation are ignored."""
    q = words(script_text)
    docs = {k: words(t) for k, t in corpus_texts.items()}

    def grams(ws, n):
        return {tuple(ws[i:i + n]) for i in range(len(ws) - n + 1)}
    longest, example, src, n = 0, "", None, 3
    while True:
        qg = grams(q, n)
        hit = next(((g, k) for k, d in docs.items() for g in qg & grams(d, n)), None)
        if not hit:
            break
        longest, example, src = n, " ".join(hit[0]), hit[1]
        n += 1
    qs = grams(q, share_n)
    found = set().union(*[qs & grams(d, share_n) for d in docs.values()]) if docs and qs else set()
    ws = example.split()  # results/ is tracked by git: never store a full phrase from a transcript
    example = " ".join(ws[:3]) + (" ..." if len(ws) > 3 else "")
    return {"longest_ngram": longest, "example": example, "source": src,
            f"share_{share_n}grams": rnd(len(found) / len(qs), 4) if qs else None}


def auc_pair(a, b):
    return rnd(auc(a, b))
