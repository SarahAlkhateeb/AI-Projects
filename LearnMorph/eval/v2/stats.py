"""AUC and cluster bootstrap. The cluster is always the SCRIPT or the VIDEO, never a single judgement or chunk."""
import numpy as np
from scipy.stats import rankdata


def auc(pos, neg):
    """P(random positive > random negative), ties count half. None if either side is empty."""
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    if not len(pos) or not len(neg):
        return None
    ranks = rankdata(np.concatenate([pos, neg]))
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def cluster_bootstrap(rows, stat, n=1000, seed=0, key="cluster"):
    """95% interval of stat(rows) when whole clusters are resampled with replacement.

    rows: list of dicts with a cluster id under `key`. Returns [lo, hi], or None with fewer than 3 clusters
    (an interval from 1-2 clusters would be false precision).
    """
    groups = {}
    for r in rows:
        groups.setdefault(r[key], []).append(r)
    ids = sorted(groups, key=str)
    if len(ids) < 3:
        return None
    rng, vals = np.random.default_rng(seed), []
    for _ in range(n):
        sample = [r for i in rng.integers(0, len(ids), len(ids)) for r in groups[ids[i]]]
        v = stat(sample)
        if v is not None and not np.isnan(v):
            vals.append(v)
    if len(vals) < n / 2:
        return None
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]


def auc_rows(rows, score="score", label="same"):
    return auc([r[score] for r in rows if r[label]], [r[score] for r in rows if not r[label]])


def rnd(x, k=3):
    return None if x is None else round(float(x), k)
