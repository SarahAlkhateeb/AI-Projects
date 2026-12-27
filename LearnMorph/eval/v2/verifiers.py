"""Non-LLM authorship verifiers on topic-masked text. numpy only.

All three answer: "how much does query Q look like educator A, compared with other educators?"

  imp      General Impostors (Koppel & Winter 2014): min-max similarity on masked character 4-grams, repeated
           over random halves of the feature set and random halves of the impostors; score = share of rounds in
           which A beats every sampled impostor. `imp_margin` is the mean similarity gap to the best impostor
           (continuous; does not saturate at 0 or 1).
  delta    Cosine Delta / Burrows' Delta on z-scored rates of the most frequent masked tokens (function words
           plus the `*` classes).
  lambdag  LambdaG-style grammar likelihood ratio (Nini et al., arXiv 2403.08462): per-word log-likelihood of Q
           under a Kneser-Ney n-gram model of A, minus its mean log-likelihood under models of the impostors.
           Deviations from the paper, for speed in pure Python and to reuse models across candidates: N=5 (paper
           10); the reference models are one per impostor educator and draw (paper: 100 mixed-author samples);
           no POS tagger (masking in text.py); no calibration step (AUC and ranks need none).

Size control: every educator is represented by reference samples of the same length W (`ref_words`), drawn
`draws` times from their reference videos, because bigger profiles look closer to everything.
Strict protocol: the query's own video is never in any profile, and when the query is real text by educator B
scored against A != B, B is left out of the impostors (a generated script's "author" is never among them).
If that leaves no impostor (fewer than 3 educators), B's other videos are used and the result is flagged leaky.
"""
import math
import zlib
from collections import Counter, defaultdict

import numpy as np
from text import n_words, sentences, windows

BOS = "<s>"


def _seed(*parts):
    return zlib.crc32("|".join(map(str, parts)).encode())


class KN:
    """Interpolated Kneser-Ney n-gram model with one fixed discount, over masked sentences."""

    def __init__(self, sents, N=5, D=0.75):
        self.N, self.D = N, D
        types = [set() for _ in range(N + 1)]
        top = defaultdict(Counter)
        for sent in sents:
            s = [BOS] * (N - 1) + sent
            for i in range(N - 1, len(s)):
                for n in range(1, N):
                    types[n + 1].add(tuple(s[i - n:i + 1]))
                top[tuple(s[i - N + 1:i])][s[i]] += 1
                types[1].add((s[i],))
        self.tabs = [None] * (N + 1)
        self.tabs[N] = top
        for n in range(1, N):  # lower orders use continuation counts: distinct left extensions
            tab = defaultdict(Counter)
            for g in types[n + 1]:
                tab[g[1:-1]][g[-1]] += 1
            self.tabs[n] = tab
        self.tot = [None] + [{c: sum(t.values()) for c, t in self.tabs[n].items()} for n in range(1, N + 1)]
        self.V = len(types[1])

    def logprob_next(self, ctx, t):
        """log P(t | ctx): interpolate from the unigram model up to the longest context that was seen."""
        p = 1.0 / (self.V + 1)
        for n in range(1, self.N + 1):
            c = tuple(ctx[len(ctx) - n + 1:]) if n > 1 else ()
            tab = self.tabs[n].get(c)
            if tab:
                p = (max(tab.get(t, 0) - self.D, 0.0) + self.D * len(tab) * p) / self.tot[n][c]
        return math.log(p)

    def logprob(self, sent):
        """Sum of log P(token | context) over one sentence."""
        s = [BOS] * (self.N - 1) + sent
        return sum(self.logprob_next(s[i - self.N + 1:i], s[i]) for i in range(self.N - 1, len(s)))


class Scorer:
    def __init__(self, docs, ref_filter=None, ref_words=None, ref_cap=5000, min_ref=1000, draws=6, iters=100,
                 lg_draws=2, N=5, top_tokens=200, max_char_feats=8000, seed=0):
        """docs: corpus docs with `teacher`, `video_id`, `tokens`. ref_filter(doc) -> may this video be reference?"""
        self.docs = [d for d in docs if (ref_filter is None or ref_filter(d))]
        self.draws, self.iters, self.lg_draws, self.N, self.seed, self.min_ref = draws, iters, lg_draws, N, seed, min_ref
        self.by_edu = defaultdict(list)
        for d in self.docs:
            self.by_edu[d["teacher"]].append(d)
        self.owner = {d["video_id"]: d["teacher"] for d in self.docs}
        self.avail = {e: sum(d["words"] for d in ds) for e, ds in self.by_edu.items()}
        self.educators = sorted(e for e, w in self.avail.items() if w >= min_ref)
        if ref_words is None:  # smallest profile any candidate can end up with, so all profiles can be equal
            worst = [self.avail[e] - (max(d["words"] for d in self.by_edu[e]) if len(self.by_edu[e]) > 1 else 0)
                     for e in self.educators]
            ref_words = max(min_ref, min([ref_cap, *worst]))
        self.W = int(ref_words)
        cg, ug = Counter(), Counter()
        for d in self.docs:
            cg.update(self._char4(d["tokens"]))
            ug.update(d["tokens"])
        self.cvocab = {g: i for i, (g, c) in enumerate(cg.most_common(max_char_feats)) if c >= 3}
        self.uvocab = {g: i for i, (g, _) in enumerate(ug.most_common(top_tokens))}
        rng = np.random.default_rng(seed)
        self.masks = (rng.random((iters, len(self.cvocab))) < 0.5).astype(np.float32)
        self._rng_imp = rng.random((iters, 4096))  # per-round impostor sampling, indexed by educator hash
        self._cache, self._memo = {}, {}

    # ---- features
    @staticmethod
    def _char4(tokens):
        s = " ".join(tokens)
        return Counter(s[i:i + 4] for i in range(len(s) - 3))

    def cvec(self, tokens):
        v = np.zeros(len(self.cvocab), np.float32)
        for g, c in self._char4(tokens).items():
            i = self.cvocab.get(g)
            if i is not None:
                v[i] = c
        return np.sqrt(v / max(v.sum(), 1))

    def uvec(self, tokens):
        v = np.zeros(len(self.uvocab), np.float64)
        for g, c in Counter(tokens).items():
            i = self.uvocab.get(g)
            if i is not None:
                v[i] = c
        return v / max(len(tokens), 1)

    # ---- reference samples
    def _excl(self, edu, video):
        """The excluded video only matters for the educator who owns it."""
        return video if video is not None and self.owner.get(video) == edu else None

    def _ref_docs(self, edu, excl_video):
        return [d for d in self.by_edu.get(edu, []) if d["video_id"] != excl_video]

    def can_be_candidate(self, edu, excl_video=None):
        return sum(d["words"] for d in self._ref_docs(edu, self._excl(edu, excl_video))) >= self.min_ref

    def draw(self, edu, excl_video, j):
        """j-th reference sample of educator `edu`: W words of whole sentences, from shuffled videos."""
        excl_video = self._excl(edu, excl_video)
        key = ("draw", edu, excl_video, j)
        if key not in self._cache:
            rng = np.random.default_rng(_seed(self.seed, edu, excl_video, j))
            docs = self._ref_docs(edu, excl_video)
            sents = [s for i in rng.permutation(len(docs)) for s in sentences(docs[i]["tokens"])]
            total = sum(n_words(s) for s in sents)
            if total > self.W:  # contiguous run from a random start, wrapping around
                start, out, got = int(rng.integers(0, len(sents))), [], 0
                while got < self.W:
                    s = sents[start % len(sents)]
                    out.append(s)
                    got += n_words(s)
                    start += 1
                sents = out
            self._cache[key] = sents
        return self._cache[key]

    def _profiles(self, edu, excl_video):
        excl_video = self._excl(edu, excl_video)
        key = ("prof", edu, excl_video)
        if key not in self._cache:
            toks = [[t for s in self.draw(edu, excl_video, j) for t in s] for j in range(self.draws)]
            self._cache[key] = (np.stack([self.cvec(t) for t in toks]), np.stack([self.uvec(t) for t in toks]))
        return self._cache[key]

    def _zstats(self, excl_video):
        """Mean and spread of token rates over 500-word chunks of the reference corpus (query video left out).
        The mean weighs educators equally."""
        if "chunks" not in self._cache:
            rows = [(d["teacher"], d["video_id"], self.uvec(w)) for d in self.docs
                    for w in windows(d["tokens"], 500, min_frac=0.5)]
            self._cache["chunks"] = (np.array([r[0] for r in rows]), np.array([r[1] for r in rows]),
                                     np.array([r[2] for r in rows]))
        edus, vids, X = self._cache["chunks"]
        keep = vids != excl_video
        e, Xk = edus[keep], X[keep]
        mu = np.mean([Xk[e == name].mean(axis=0) for name in np.unique(e)], axis=0)
        return mu, Xk.std(axis=0) + 1e-6

    def _kn(self, edu, excl_video, j):
        excl_video = self._excl(edu, excl_video)
        key = ("kn", edu, excl_video, j)
        if key not in self._cache:
            self._cache[key] = KN(self.draw(edu, excl_video, j), self.N)
        return self._cache[key]

    # ---- per-query quantities for every educator, computed once and reused across candidates
    def _query(self, q_tokens, q_video, use):
        key = (hash(tuple(q_tokens)), q_video, use)
        if key in self._memo:
            return self._memo[key]
        edus = [e for e in self.educators if self.can_be_candidate(e, q_video)]
        res = {"edus": edus}
        if "imp" in use:
            qc = self.cvec(q_tokens)
            pick = np.arange(self.iters) % self.draws
            sim = {}
            for e in edus:  # one educator at a time keeps memory flat
                P = self._profiles(e, q_video)[0]
                num, den = np.minimum(P, qc) @ self.masks.T, np.maximum(P, qc) @ self.masks.T
                sim[e] = (num / np.maximum(den, 1e-9))[pick, np.arange(self.iters)]
            res["sim"] = sim
        if "delta" in use:
            mu, sd = self._zstats(q_video)
            zq = (self.uvec(q_tokens) - mu) / sd
            res["cos"], res["bur"] = {}, {}
            for e in edus:
                Z = (self._profiles(e, q_video)[1] - mu) / sd
                res["cos"][e] = float(np.mean(Z @ zq / (np.linalg.norm(Z, axis=1) * np.linalg.norm(zq) + 1e-9)))
                res["bur"][e] = float(-np.abs(Z - zq).mean())
        if "lambdag" in use:
            qs, nq = sentences(q_tokens), max(n_words(q_tokens), 1)
            res["lp"] = {e: float(np.mean([sum(self._kn(e, q_video, j).logprob(s) for s in qs)
                                           for j in range(self.lg_draws)])) / nq for e in edus}
        if len(self._memo) > 64:
            self._memo.clear()
        self._memo[key] = res
        return res

    def score(self, q_tokens, cand, q_author=None, q_video=None, use=("imp", "delta", "lambdag"), rank=False):
        """Similarity of query to educator `cand` under each verifier. Higher = more like `cand`.

        q_author / q_video: who really produced the query and from which video (None for generated text).
        rank=True also returns the rank of `cand` among the educators compared (1 = nearest).
        """
        q = self._query(q_tokens, q_video, tuple(use))
        if cand not in q["edus"]:
            return None
        pool = [e for e in q["edus"] if e != cand]
        strict = [e for e in pool if e != q_author]
        imps = strict or pool
        if not imps:
            return None
        out = {"leaky": not strict, "n_impostors": len(imps), "ref_words": self.W}
        if "imp" in use:
            S = np.stack([q["sim"][e] for e in imps])                       # (impostors, iters)
            best_all = S.max(axis=0)
            if len(imps) >= 4:  # classic impostors: a random half of them each round
                cols = [_seed(e) % self._rng_imp.shape[1] for e in imps]
                on = self._rng_imp[:, cols].T < 0.5
                on[:, ~on.any(axis=0)] = True
                best = np.where(on, S, -np.inf).max(axis=0)
            else:
                best = best_all
            out["imp"] = float((q["sim"][cand] > best).mean())
            out["imp_margin"] = float((q["sim"][cand] - best_all).mean())
            if rank:
                out["rank_imp"] = int(1 + sum(q["sim"][e].mean() > q["sim"][cand].mean() for e in imps))
        if "delta" in use:
            out["delta_cos"], out["delta_burrows"] = q["cos"][cand], q["bur"][cand]
            if rank:
                out["rank_delta_cos"] = int(1 + sum(q["cos"][e] > q["cos"][cand] for e in imps))
        if "lambdag" in use:
            lp = q["lp"]
            out["lambdag"] = lp[cand] - float(np.mean([lp[e] for e in imps]))
            if rank:  # the same ratio with each impostor as the candidate; ordering equals ordering by lp
                out["rank_lambdag"] = int(1 + sum(lp[e] > lp[cand] for e in imps))
        return out


PRIMARY = ("imp", "imp_margin", "delta_cos", "delta_burrows", "lambdag")
