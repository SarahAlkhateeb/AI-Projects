"""Sanity checks that need no corpus and no network:  uv run python eval/v2/test_v2.py"""
import json
import math
import os
import random
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

import text
from checks import lift
from human_kit import equal_pair, leak_check, plain, spans, spell_numbers
from stats import auc, cluster_bootstrap
from text import (
    CorpusError,
    frozen_reference,
    mask,
    n_words,
    no_local_paths,
    raw_window,
    sentences,
    windows,
)
from validate import gate
from verifiers import BOS, KN, Scorer


def test_mask():
    m = mask("Grant's 28x28 pixels don't matter -- it's really just 3 things, okay? Yes.", marks=True)
    assert m == ["*'s", "#", "*", "#", "*s", "don't", "*", "it's", "really", "just", "#", "things", "okay", "?", "yes", "."], m
    assert n_words(m) == 14 and len(sentences(m)) == 2
    plain = mask("Grant's 28x28 pixels don't matter -- it's really just 3 things, okay? Yes.", marks=False)
    assert plain == [t for t in m if t not in ".?"] and len(sentences(plain * 3)) == 3
    assert "pixels" not in " ".join(mask("The pixels of the Fourier transform are derivatives."))


def test_windows():
    toks = mask("one two three. " * 100)
    ws = windows(toks, 50)
    assert len(ws) == 6 and all(n_words(w) == 50 for w in ws)
    assert len(windows(toks, 400, min_frac=0.6)) == 1 and not windows(toks, 400)


def test_kn_sums_to_one():
    sents = [mask(s, marks=True) for s in ("so this is the thing .", "and so we get the * of it .", "is this the * ?",
                               "so we take the *s and we get it .")]
    kn = KN(sents, N=4)
    vocab = {t for s in sents for t in s}
    for ctx in ([BOS, BOS, BOS], [BOS, "so", "this"], ["we", "get", "the"], ["never", "seen", "context"]):
        total = sum(math.exp(kn.logprob_next(ctx, t)) for t in vocab) + math.exp(kn.logprob_next(ctx, "<unseen>"))
        assert abs(total - 1) < 1e-9, (ctx, total)
    seen, unseen = kn.logprob(sents[0]), kn.logprob(mask("* the ? of we so .", marks=True))
    assert seen > unseen


def test_stats():
    assert auc([3, 4, 5], [1, 2]) == 1.0 and auc([1, 2], [1, 2]) == 0.5 and auc([], [1]) is None
    rows = [{"cluster": c, "x": c % 2} for c in range(10) for _ in range(5)]
    lo, hi = cluster_bootstrap(rows, lambda rs: sum(r["x"] for r in rs) / len(rs), n=300)
    assert lo < 0.5 < hi and cluster_bootstrap(rows[:10], lambda rs: 0.0) is None  # under 3 clusters: no interval


def test_lift():
    r = lift("We say: the cat sat on my old mat, friends.", {"v": "Well, THE cat sat on my old mat today."})
    assert r["longest_ngram"] == 7 and r["source"] == "v", r
    assert r["example"] == "the cat sat ...", r  # results/ must not hold transcript phrases


# ---- a small invented corpus: four "teachers" with different function-word habits, same content words
HABITS = {"t1": "so we can just see that this is really what we get and then",
          "t2": "however one must therefore consider which of these would have been",
          "t3": "you know I think they always say well because it was never my",
          "t4": "if there are any others then each should also be either more or less"}


def fixture_docs(n_videos=4, words=1500):
    docs = []
    for t, habit in HABITS.items():
        shared = "the a of to in and is it for on with as at by".split()
        for v in range(n_videos):
            rng = random.Random(f"{t}{v}")
            text = " ".join(rng.choice(habit.split() if rng.random() < 0.35 else shared if rng.random() < 0.5
                                       else ["graph", "moving", "changed", "vectors"]) for _ in range(words))
            toks = mask(text)
            docs.append({"teacher": t, "video_id": f"{t}v{v}", "split": "frozen" if v == 0 else "train", "topic": "maths",
                         "text": text, "tokens": toks, "words": n_words(toks)})
    return docs


def test_same_author_outscores_others_on_each_kept_verifier():
    docs = fixture_docs()
    sc = Scorer(docs, min_ref=1000)
    for name in ("imp", "imp_margin", "delta_cos", "lambdag"):
        same, diff = [], []
        for d in docs:
            r = {c: sc.score(windows(d["tokens"], 500)[0], c, q_author=d["teacher"], q_video=d["video_id"], rank=True)
                 for c in HABITS}
            same.append(r[d["teacher"]][name])
            diff += [r[c][name] for c in HABITS if c != d["teacher"]]
            assert r[d["teacher"]]["rank_" + name.removesuffix("_margin")] == 1, (name, d["video_id"])
        assert auc(same, diff) > 0.95, (name, auc(same, diff))


def test_gate_needs_every_teacher():
    pooled = {"x": {"auc": 0.9}, "y": {"auc": 0.9}}
    gate(pooled, {"a": {"x": {"auc": 0.95}, "y": {"auc": 0.95}}, "b": {"x": {"auc": 0.81}, "y": {"auc": 0.55}}})
    assert pooled["x"]["keep"] is True and pooled["y"]["keep"] is False


@contextmanager
def fake_corpus(loader):
    """A two-row manifest on disk, read through `loader` instead of tools/corpus/load.py."""
    rows = [{"teacher": "t1", "video_id": "a", "split": "train"}, {"teacher": "t1", "video_id": "b", "split": "frozen"}]
    old_loader, old_root = text._loader, os.environ.get("LM_ROOT")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "data").mkdir()
        (Path(tmp) / "data" / "manifest.json").write_text(json.dumps(rows))
        os.environ["LM_ROOT"], text._loader = tmp, lambda: lambda splits: loader(rows)
        try:
            yield
        finally:
            text._loader = old_loader
            os.environ.pop("LM_ROOT") if old_root is None else os.environ.update(LM_ROOT=old_root)


def raises(kind, fn, *a):
    try:
        fn(*a)
    except kind:
        return True
    return False


def test_missing_frozen_text_stops_the_eval():
    def full(rows):
        assert os.environ["LM_ALLOW_FROZEN"] == "1"  # allowed during the load...
        return [{**r, "text": "so this is it " * 600} for r in rows]

    def blocked(rows):
        raise PermissionError("frozen")
    before = os.environ.get("LM_ALLOW_FROZEN")
    with fake_corpus(full):
        docs, info = text.load_corpus()
        assert len(docs) == 2 and len(info["manifest_sha1"]) == 40
        assert [d["video_id"] for d in frozen_reference(docs, "t1")] == ["b"]
    with fake_corpus(lambda rows: [r for r in full(rows) if r["split"] != "frozen"]):
        assert raises(CorpusError, text.load_corpus)  # frozen rows silently dropped
    with fake_corpus(lambda rows: [{**r, "text": ""} if r["split"] == "frozen" else r for r in full(rows)]):
        assert raises(CorpusError, text.load_corpus)  # frozen rows present but blank
    with fake_corpus(blocked):
        assert raises(PermissionError, text.load_corpus)  # no fallback that reads the files another way
    assert os.environ.get("LM_ALLOW_FROZEN") == before  # ...and not after it, even when it raised
    assert raises(CorpusError, frozen_reference, [d for d in fixture_docs() if d["split"] != "frozen"], "t1")


def test_raw_window_is_bounded():
    assert len(raw_window("no sentence end here " * 900, 300, random.Random(0)).split()) == 300


def test_kit_passages_match_in_length_and_punctuation():
    assert plain('Wait: "so" (really) it\'s 1/2 -- yes! 50% of the well-known set; ok...') == (
        "Wait, so really it's 1 over 2, yes. 50 percent of the well-known set, ok.")
    assert plain("365 - 2 is x -1 - a well-known fact - really.") == "365 minus 2 is x minus 1, a well-known fact, really."
    rng = random.Random(0)

    def talk(lo, hi, mark):
        return " ".join(" ".join(["so"] * rng.randint(lo, hi)) + mark for _ in range(150))
    x, y = (spans(t, lambda s: s) for t in (talk(5, 12, "!"), talk(20, 45, ".")))
    for _ in range(50):
        a, b = equal_pair(x, y, rng)
        assert len(a.split()) == len(b.split()) and "!" not in a and a.endswith(".") and b.endswith(".")
    x = spans(" ".join(f"word{i} " + "so " * rng.randint(4, 11) + "end." for i in range(150)), lambda s: s, 80)
    y, used, seen = spans(talk(20, 30, "."), lambda s: s, 80), set(), []
    while "reused" not in used:
        seen.append(equal_pair(x, y, rng, used)[0])
    shown = [w for t in seen[:-1] for w in t.split() if w.startswith("word")]
    assert len(seen) > 5 and len(shown) == len(set(shown))  # nothing comes back before a text has run out
    assert spans("Hello Grant. " * 300, lambda s: s.replace("Grant", "[name]")) == {}  # a name tag would mark the real side


def test_spell_numbers():
    for raw, want in {
            "4 stars": "Four stars", "about 4.6 billion": "about four point six billion", "in 1987": "in nineteen eighty seven",
            "in 1054, 1905 and 1500": "in ten fifty four, nineteen oh five and fifteen hundred",
            "6,500 or 1,054": "Six thousand five hundred or one thousand fifty four", "the 24th": "the twenty fourth",
            "the 30s": "the thirties", "2x, x2": "Two x, x two", "so 365. 7 is": "so three hundred sixty five. Seven is",
            "bond 007": "bond zero zero seven", "twenty-five well-known": "twenty five well-known", "0 and 1, 2, 3": "Zero and one, two, three",
            "the 12th and 20th": "the twelfth and twentieth", "no numbers": "no numbers"}.items():
        assert spell_numbers(raw) == want, (raw, spell_numbers(raw))
        assert spell_numbers(want) == want  # text that already uses words is left alone
    assert plain("It is 50% of 1/2.", spell=True) == "It is fifty percent of one over two."
    assert plain("It is 50% of 1/2.") == "It is 50 percent of 1 over 2."  # off unless asked for
    long = "There are 4 of them here. " * 60
    assert not any(re.search(r"\d", p) for ps in spans(long, lambda s: s, 80, True).values() for _, _, p in ps)


def test_leak_check():
    a = "The curve bends upward here. So the slope is growing as we move along. "
    b = "Look at this chart and its broken axis. The bars on it mislead you. "  # 14 words, like a
    none = {"words": 0.4, "punctuation": 0.4}

    def fails(gen, real):
        return leak_check([gen] * 4, [real] * 4, none)["fails"]
    assert fails(a, a) == []
    assert fails(b, a) == ["topic words"]
    assert fails(a, a.replace("here.", "here,").replace("So", "so")) == ["punctuation", "sentence length"]
    assert fails(a, a + "So we go. ") == ["passage length"]


def test_results_hold_no_local_paths():
    home, here = str(Path.home()), str(text.V2.parents[1])
    local = [f"/{d}/" for d in ("Users", "private")]  # built here so a grep for them finds no file in eval/v2
    out = json.dumps(no_local_paths({
        "a": f"{here}/runs/x.md", "b": f"{home}/other/x.md", "c": [local[1] + "tmp/t/x.md"], f"{here}/k": 1,
        "e": f"cannot open '{home}/other/x.md'", "f": home, "g": "1/2 of runs/x.md", "h": f"{home}/x.md"}))
    assert home not in out and Path.home().name not in out and local[1] not in out, out
    assert '"a": "runs/x.md"' in out and '"k": 1' in out and '"g": "1/2 of runs/x.md"' in out, out
    bad = [p.name for p in (text.V2 / "results").glob("*.json")
           if any(x in p.read_text() for x in (*local, home))]
    assert not bad, bad


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
