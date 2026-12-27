"""One punctuation + capitalisation pass for every transcript, with the words locked.

Why: YouTube's ASR tracks keep the speech (fillers, restarts) but come in two generations,
one punctuated and one not. To make all text comparable, every track is reduced to its
bare lower-case word sequence (`bare_tokens`) and re-punctuated by ONE model.

Guarantee: the model only supplies punctuation and capitals. `transfer` copies those onto
the original tokens by alignment, so the output word sequence always equals the input
word sequence, whatever the model returns (checked by `same_words`).

Third-party transcript text is sent to the Anthropic API here and nowhere else.
"""
from __future__ import annotations

import difflib
import os
import re
from concurrent.futures import ThreadPoolExecutor

MODEL = os.environ.get("LM_PUNCT_MODEL", "claude-haiku-5-5")
VERSION = 1            # bump to force a re-run of the pass
CHUNK_WORDS = 280
BEFORE_WORDS, AFTER_WORDS = 40, 25
PRICE_PER_MTOK = {"claude-haiku-5-5": (0.10, 0.50)}  # input, output USD; for the usage report only

SYSTEM = """You restore punctuation and capitalisation in verbatim transcripts of a person teaching aloud.

The user message has three parts: <before> (the preceding words, context only), <text> (lower-case words with no punctuation) and <after> (the next few words, context only).

Return the <text> words, punctuated and capitalised, and nothing else.

Rules:
- Keep every word of <text> exactly as given and in the same order. Never add, remove, correct, merge, split or reorder words. Fillers (uh, um), repeated words, false starts and mis-heard words stay exactly as they are. Numbers, symbols and maths notation stay as written.
- You may add only: full stops, question marks, exclamation marks, commas, and "--" attached to the end of a word where the speaker breaks off and restarts.
- Capitalise sentence starts, the word I, and proper nouns. Nothing else.
- This is spoken language: follow the speaker's own sentence boundaries, including sentences that begin with And, So or But. Do not tidy it into written prose.
- <text> is a fragment. It may begin or end mid-sentence: use <before> to decide whether its first word starts a sentence, and do not end with a full stop unless the sentence really ends there (<after> shows what comes next).
- Do not repeat <before> or <after>. No tags, quotes or commentary in the output."""

_EDGE = re.compile(r"^[\"'(\[]+|[.,?!;:\"')\]]+$")
_KEY = re.compile(r"[^a-z0-9]")
_TRAIL = re.compile(r"(?:--|[.,?!])+$")


def bare_tokens(text: str) -> list[str]:
    """The locked word sequence: lower-case, sentence punctuation stripped, symbols inside tokens kept."""
    out = []
    for tok in text.replace("--", " ").split():
        while True:
            new = _EDGE.sub("", tok)
            if new == tok:
                break
            tok = new
        if tok:
            out.append(tok.lower())
    return out


def _key(tok: str) -> str:
    return _KEY.sub("", tok.lower()) or tok


def same_words(a: str, b: str) -> bool:
    return bare_tokens(a) == bare_tokens(b)


def transfer(tokens: list[str], styled: str) -> tuple[list[str], int]:
    """Copy punctuation and capitals from the model's text onto the original tokens.
    Returns (tokens, number of original tokens the model's text did not cover)."""
    cand = []
    for tok in styled.replace("\u2014", "--").split():
        if cand and not _KEY.sub("", tok.lower()):  # stray punctuation token: attach to the previous word
            if tok in ("--", ".", ",", "?", "!"):
                cand[-1] += tok
            continue
        cand.append(tok)
    sm = difflib.SequenceMatcher(a=[_key(t) for t in tokens], b=[_key(t) for t in cand], autojunk=False)
    out, missed = list(tokens), len(tokens)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            orig, new = tokens[blk.a + k], cand[blk.b + k]
            trail = _TRAIL.search(new)
            core = new[:trail.start()] if trail else new
            core = _EDGE.sub("", core)
            if core.lower() == orig:
                out[blk.a + k] = core + (trail.group() if trail else "")
            else:  # same letters, different symbols: keep ours, take its capital and trailing marks
                o = orig[0].upper() + orig[1:] if core[:1].isupper() else orig
                out[blk.a + k] = o + (trail.group() if trail else "")
            missed -= 1
    for i in range(1, len(out)):  # tokens the model skipped: at least capitalise after a sentence end
        if out[i] == tokens[i] and out[i - 1][-1:] in ".?!":
            out[i] = out[i][0].upper() + out[i][1:]
    # last word on the lock: punctuation that would change a token (e.g. "--" after a cut-off "dis-") is dropped
    out = [new if bare_tokens(new) == [orig] else orig for new, orig in zip(out, tokens, strict=True)]
    return out, missed


def _call(client, before: str, text: str, after: str) -> tuple[str, dict]:
    import anthropic
    try:
        r = client.messages.create(
            model=MODEL, max_tokens=4000, system=SYSTEM,
            thinking={"type": "disabled"}, output_config={"effort": "low"},
            messages=[{"role": "user", "content": f"<before>{before}</before>\n<text>{text}</text>\n<after>{after}</after>"}],
        )
    except anthropic.BadRequestError as e:
        return "", {"input_tokens": 0, "output_tokens": 0, "error": str(e)[:200]}
    out = "".join(b.text for b in r.content if b.type == "text") if r.stop_reason != "refusal" else ""
    out = re.sub(r"</?(?:text|before|after)>", " ", out)
    return out, {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens}


def punctuate(text: str, client=None, workers: int = 6) -> dict:
    """Punctuate one transcript. Returns {text, model, version, usage, chunks, missed_words}."""
    import anthropic
    client = client or anthropic.Anthropic(max_retries=6)
    toks = bare_tokens(text)
    spans = [(i, min(i + CHUNK_WORDS, len(toks))) for i in range(0, len(toks), CHUNK_WORDS)]
    if len(spans) > 1 and spans[-1][1] - spans[-1][0] < 60:  # no tiny tail chunk
        spans[-2:] = [(spans[-2][0], spans[-1][1])]

    def one(span):
        a, b = span
        # context before is raw words (chunks run in parallel); the model only needs it to place the first capital
        best, usage = None, {"input_tokens": 0, "output_tokens": 0}
        for _ in range(2):
            styled, u = _call(client, " ".join(toks[max(0, a - BEFORE_WORDS):a]), " ".join(toks[a:b]), " ".join(toks[b:b + AFTER_WORDS]))
            usage = {k: usage[k] + u.get(k, 0) for k in usage}
            out, missed = transfer(toks[a:b], styled)
            if best is None or missed < best[1]:
                best = (out, missed)
            if missed <= 0.03 * (b - a):
                break
        return best[0], best[1], usage

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, spans))
    out = [t for r in res for t in r[0]]
    assert [x.lower() for x in bare_tokens(" ".join(out))] == toks, "punctuation pass changed the word sequence"
    if out:
        out[0] = out[0][0].upper() + out[0][1:]
    return {"text": " ".join(out), "model": MODEL, "version": VERSION, "chunks": len(spans),
            "missed_words": sum(r[1] for r in res),
            "usage": {k: sum(r[2][k] for r in res) for k in ("input_tokens", "output_tokens")}}


def cost_usd(usage: dict, model: str = MODEL) -> float:
    pin, pout = PRICE_PER_MTOK.get(model, (0.0, 0.0))
    return round(usage["input_tokens"] * pin / 1e6 + usage["output_tokens"] * pout / 1e6, 4)
