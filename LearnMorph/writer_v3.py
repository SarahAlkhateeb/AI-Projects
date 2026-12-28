"""Writer v3 (WS6 experiment): which writing method best reproduces a teacher's spoken style on a new subject?

    .venv/bin/python writer_v3.py --teacher 3b1b lecturer --topic "How vaccines train the immune system" \
        --arm F B B-opus --out runs/exp_writer1/scripts

Every arm shares one code path and one lesson plan per teacher and topic. They differ only here:
  F       three separate ~300-word real excerpts in the prompt
  B       one continuous stretch of real transcript (up to 3,000 words) in the prompt
  B-opus  B, written by Opus instead of Sonnet
  C       B with N candidates per passage, reranked by a non-LLM scorer that eval/v2 does not report
  D       C, then a second pass that puts back measured features of speech
  E       C with the teacher's measured surface figures as targets in the prompt and a filter on candidates
  C2      C with counted targets for sentence length, questions and numbers only; candidates that keep the whole
          lesson near those three figures go first
  E2      E with the number target added and the same ordering of candidates as C2
  E2-noplan  E2 without the content plan: beat labels only, no goals, examples or facts
  E3      E2-noplan with stronger sentence-length control, in the prompt and in the ordering of candidates

Stages: segment train videos -> move grammar (every number computed in code) -> plan -> passages.
The corpus is read only through tools/corpus/load.py, TRAIN split only (plus distractor educators for the
reranker). API replies are cached under runs/exp_writer1/cache, keyed by prompt hash, so a rerun is free.
--short writes one complete lesson of 480-540 words in two passages; --brief gives it facts and fact rules (JSON).
Output: <arm>_<teacher>_<topic>.md (plain narration) and .json (plan, passages, planned beats, checks).
"""
import argparse
import hashlib
import json
import math
import os
import random
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path

import runmeta
import style_traits as st
from learnmorph import BEAT_TAXONOMY
from tools.corpus.load import load

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "runs" / "exp_writer1"
SONNET, OPUS = "claude-sonnet-5-6", "claude-opus-5-6"
# USD per 1M tokens: input, output, 5-minute cache write, cache read (official pricing page, 27 Dec 2026)
PRICES = {SONNET: (2.0, 10.0, 2.5, 0.10), OPUS: (4.0, 20.0, 5.0, 0.20)}
MAX_USD = float(os.getenv("LM_WS6_MAX_USD", "13"))  # writer only; the scoring controls are paid separately
N_PASSAGES, PASSAGE_WORDS, SHORT = 3, 400, False
SHORT_SHAPE = {"N_PASSAGES": 2, "PASSAGE_WORDS": 255, "SHORT": True}  # --short: one complete lesson of 480-540 words
SHORT_WORDS = (480, 540)
RERANKED = ("C", "D", "E", "C2", "E2", "E2-noplan", "E3")
NO_PLAN = ("E2-noplan", "E3")
LENGTH_TOLERANCE = {"E3": 0.05}  # off_target band for sentence length; 15% for the other arms
CONTEXT_WORDS, MAX_LIFT = 3000, 10
# Train videos close enough to a topic to leak content: never shown to the writer for that topic.
TOO_CLOSE = {"vaccine": ("Virus", "Bacteria"), "becomes law": ("Electoral",),
             "central limit": ("Convolutions", "Central limit"), "supernova": ("Black holes",),
             "noise-cancel": ("Fourier", "wiggling", "slow down"), "tides": ("Black holes",),
             "same face": ("Black holes",)}
# Manifest topics in the same subject area as a lesson. Used only to log excerpts that come from such videos.
AREAS = {"misleading chart": ("statistics", "probability"), "vaccine": ("biology",), "bridges": ("physics",),
         "becomes law": ("civics",), "leap years": ("astronomy",), "central limit": ("statistics", "probability"),
         "supernova": ("astronomy",), "noise-cancel": ("physics", "signal processing"), "roman empire": ("history",),
         "tides": ("physics", "astronomy"), "traffic": ("physics", "differential equations"), "dream": ("biology",),
         "same face": ("physics", "astronomy"),
         # no manifest topic covers these subjects
         "build mountains": (), "languages die": (), "old painting": (), "procrastinate": (), "bus routes": ()}
MARKS = ("--", ":", ";", "(", '"', "!")  # what a writer may add that a transcript may or may not have
CHANNEL = re.compile(r"three blue one brown|3\s?blue\s?1\s?brown|patreon|subscribe|sponsor|\bstore\b", re.I)
_lock = threading.Lock()


# --------------------------------------------------------------------------- API
def spent():
    f, usd = RUN / "usage.jsonl", 0.0
    for line in f.read_text().splitlines() if f.exists() else []:
        r = json.loads(line)
        p = PRICES[r["model_requested"]]
        usd += sum(p[i] * (r.get(k) or 0) for i, k in enumerate(runmeta.TOKEN_KEYS)) / 1e6
    return usd


def api_key():
    if not os.getenv("ANTHROPIC_API_KEY") and (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ANTHROPIC_API_KEY":
                os.environ[k.strip()] = v.strip().strip("'\"")
    return runmeta.api_key()


def _post(payload):
    body = json.dumps(payload).encode()
    for attempt in range(5):
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
            "x-api-key": api_key(), "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:400]
            if e.code not in (408, 429, 500, 502, 503, 504, 529) or attempt == 4:
                raise RuntimeError(f"HTTP {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(4 * 2 ** attempt)


def ask(system, user, model=SONNET, sample=0, effort="low", schema=None, cache=True):
    """One cached reply. The system prompt (which holds the transcript) and the user turn are cache breakpoints:
    passages of one lesson share the first, candidates of one passage share both."""
    mark = {"cache_control": {"type": "ephemeral"}} if cache else {}
    payload = {"model": model, "max_tokens": 16000,
               "system": [{"type": "text", "text": system, **mark}],
               "messages": [{"role": "user", "content": [{"type": "text", "text": user, **mark}]}],
               "output_config": {"effort": effort}}
    if schema:
        payload["output_config"]["format"] = {"type": "json_schema", "schema": schema}
    key = hashlib.sha256(json.dumps([payload, sample], sort_keys=True).encode()).hexdigest()[:24]
    f = RUN / "cache" / f"{key}.json"
    if not f.exists():
        with _lock:
            if spent() >= MAX_USD:
                raise SystemExit(f"spend cap ${MAX_USD} reached")
        data = _post(payload)
        runmeta.record(model, data)
        text = "".join(b["text"] for b in data["content"] if b["type"] == "text")
        if data["stop_reason"] != "end_turn" or not text.strip():
            raise RuntimeError(f"unusable reply from {model}: stop_reason={data['stop_reason']}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"model": model, "sample": sample, "usage": data["usage"], "text": text}))
    text = json.loads(f.read_text())["text"]
    return json.loads(text) if schema else text.strip()


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def arr(items):
    return {"type": "array", "items": items}


STR = {"type": "string"}


# --------------------------------------------------------------------------- source text (train only)
def tidy(text):
    """Drop sentences that name the teacher or plug the channel. Every other word stays as transcribed."""
    text = re.sub(r"\s+", " ", text.replace("\u2019", "'"))
    return " ".join(s for s in st.sentences(text) if not st.NAMES.search(s) and not CHANNEL.search(s))


def train_docs(teacher, topic=""):
    skip = [w for k, ws in TOO_CLOSE.items() if k in topic.lower() for w in ws]
    docs = [{**d, "text": tidy(d["text"])} for d in load("train", teacher)]
    return [d for d in docs if not any(w in d["title"] for w in skip)]


def run_of(text, n, start=0):
    """About n words of continuous text from sentence `start`, cut at a sentence end."""
    out, got = [], 0
    for s in st.sentences(text)[start:]:
        k = len(s.split())
        if out and got + k > n:
            break
        out.append(s)
        got += k
    return " ".join(out)


def window(doc, n, rng):
    ss = st.sentences(doc["text"])
    ok = [i for i in range(len(ss)) if sum(len(s.split()) for s in ss[i:]) >= n] or [0]
    return run_of(doc["text"], n, rng.choice(ok))


def context(teacher, topic, arm):
    """The real speech the writer reads: [(video_id, text)]. Drawn by topic, so lessons do not share one video."""
    docs, rng = train_docs(teacher, topic), random.Random(f"ctx-{teacher}-{topic}")
    if arm == "F":
        return [(d["video_id"], window(d, 300, rng)) for d in rng.sample(docs, 3)]
    d = rng.choice([d for d in docs if len(d["text"].split()) >= 2000])
    return [(d["video_id"], run_of(d["text"], CONTEXT_WORDS))]


def near_openings(teacher, topic, excerpts):
    """Which of these real excerpts come from train videos in the lesson's own subject area. Logged, never blocked.
    None means the topic has no entry in AREAS, so nothing was checked."""
    areas = next((a for k, a in AREAS.items() if k in topic.lower()), None)
    if areas is None:
        return None
    near = [(d, " ".join(d["text"].split())) for d in train_docs(teacher) if d.get("topic") in areas]
    return [{"video_id": d["video_id"], "topic": d["topic"], "excerpt": e[:80]}
            for e in excerpts for d, text in near if " ".join(e.split()) in text]


# --------------------------------------------------------------------------- move grammar and contrast pairs
def segment(doc):
    schema = obj(beats=arr(obj(beat={"type": "string", "enum": list(BEAT_TAXONOMY)}, start_quote=STR, summary=STR)))
    return ask("You segment teaching transcripts into pedagogical beats. Every span of the transcript belongs to "
               f"exactly one beat. Beat types:\n{json.dumps(BEAT_TAXONOMY, indent=1)}",
               f"Transcript:\n\n{doc['text']}\n\nList the beats in order. start_quote = the first 8 words of the beat, "
               "copied exactly. summary = one line on what the teacher does there.",
               schema=schema, cache=False)["beats"]


def locate(text_words, quote, start):
    low = [re.sub(r"\W", "", w.lower()) for w in text_words]
    q = [re.sub(r"\W", "", w.lower()) for w in quote.split()]
    for n in (8, 6, 4):
        k = q[:n]
        for i in range(start, len(low) - len(k) + 1):
            if k and low[i:i + len(k)] == k:
                return i
    return None


def move_grammar(teacher):
    """Beat statistics counted in code from the located beat openings, plus verbatim openings as examples."""
    f = RUN / "profiles" / f"{teacher}_grammar.json"
    if f.exists():
        return json.loads(f.read_text())
    docs = train_docs(teacher)
    with ThreadPoolExecutor(6) as ex:
        segs = list(ex.map(segment, docs))
    rows, trans, seqs, lost = [], Counter(), [], 0
    for d, beats in zip(docs, segs, strict=True):
        words, at, found = d["text"].split(), 0, []
        for b in beats:
            i = locate(words, b["start_quote"], at)
            if i is None:
                lost += 1
                continue
            found.append((i, b["beat"]))
            at = i + 1
        ends = [i for i, _ in found[1:]] + [len(words)]
        for (i, beat), e in zip(found, ends, strict=True):
            rows.append({"beat": beat, "words": e - i, "pos": i / len(words), "video": d["video_id"],
                         "text": " ".join(words[i:min(e, i + 45)])})
        seqs.append([b for _, b in found])
        trans.update(zip(seqs[-1], seqs[-1][1:], strict=False))
    rng, beats = random.Random(teacher), {}
    for beat, n in Counter(r["beat"] for r in rows).most_common():
        mine = [r for r in rows if r["beat"] == beat]
        beats[beat] = {
            "count": n, "share": round(n / len(rows), 3), "median_words": statistics.median(r["words"] for r in mine),
            "median_position_0_to_1": round(statistics.median(r["pos"] for r in mine), 2),
            "followed_by": {b: c for (a, b), c in trans.most_common() if a == beat and c >= 2},
            "verbatim_openings": [r["text"] for r in rng.sample(mine, min(3, n))]}
    g = {"teacher": teacher, "videos": [d["video_id"] for d in docs], "n_beats": len(rows), "unlocated_beats": lost,
         "mean_words_per_beat": round(statistics.mean(r["words"] for r in rows)),
         "lessons_open_with": dict(Counter(s[0] for s in seqs if s)),
         "lessons_end_with": dict(Counter(s[-1] for s in seqs if s)), "beats": beats}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(g, indent=1, ensure_ascii=False))
    return g


def contrast_pairs(teacher, topic):
    """Two real excerpts beside a generic rewrite of the same content."""
    docs, rng = train_docs(teacher, topic), random.Random(f"pair-{teacher}")
    out = []
    for d in rng.sample(docs, 2):
        real = window(d, 110, rng)
        out.append((real, ask("You rewrite spoken explanations as standard textbook prose.",
                              f"Rewrite this so it carries the same information in neutral, tidy, generic explainer "
                              f"prose of similar length. Return only the rewrite.\n\n{real}", cache=False)))
    return out


# --------------------------------------------------------------------------- plan
def make_plan(teacher, topic, brief=None):
    g = move_grammar(teacher)
    n_beats = min(9, max(5, round(N_PASSAGES * PASSAGE_WORDS / g["mean_words_per_beat"])))
    beat = obj(beat={"type": "string", "enum": list(g["beats"])}, goal=STR, example_or_picture=STR)
    schema = obj(facts=arr(STR), passages=arr(obj(beats=arr(beat))))
    extra = ("" if not SHORT else
             "\n\nThis is a short lesson that has to be complete on its own. In order: an opening hook, one question, the "
             "mechanism, the answer to that question, and a closing beat that ends on a statement. Raise no question that "
             "the lesson does not answer, and leave nothing for a next video.")
    if brief:
        extra += ("\n\nFacts you may use; pick what fits, do not cram:\n- " + "\n- ".join(brief["facts"])
                  + "\n\nRules every statement has to respect:\n- " + "\n- ".join(brief["rules"])
                  + "".join(f"\n\n{n}" for t, n in brief.get("notes", {}).items() if t == teacher))
    plan = ask(
        "You plan a lesson the way one particular teacher builds lessons. You are given that teacher's move grammar: "
        "counts from their real lessons and verbatim openings of each kind of beat. Follow the counts for how a "
        "lesson opens, what follows what, how often each beat occurs and how it ends. The plan carries content only: "
        "say nothing about tone or wording.",
        f"Move grammar:\n{json.dumps(g['beats'], ensure_ascii=False)}\nLessons open with: {g['lessons_open_with']}\n"
        f"Lessons end with: {g['lessons_end_with']}\n\nTopic: {topic}\n\nPlan a spoken lesson of "
        f"{N_PASSAGES * PASSAGE_WORDS} words: {n_beats} beats in total, split into exactly {N_PASSAGES} consecutive "
        "passages of similar length. One idea developed properly beats a survey. For every beat give the goal and one "
        "specific example, number or picture, new and not taken from the grammar's quotes. facts = the figures, names "
        "and claims the lesson relies on, each one correct and checkable." + extra,
        effort="medium", schema=schema, cache=False)
    if len(plan["passages"]) != N_PASSAGES:
        raise RuntimeError(f"plan has {len(plan['passages'])} passages, wanted {N_PASSAGES}")
    if brief:
        plan["facts"] += [f"Rule: {x}" for x in brief["rules"]]
    return plan


# --------------------------------------------------------------------------- passages
def build_system(ctx, pairs):
    real = "\n\n".join(f"<transcript>\n{t}\n</transcript>" for _, t in ctx)
    contrast = "\n\n".join(f"<real>\n{a}\n</real>\n<generic>\n{b}\n</generic>" for a, b in pairs)
    return (
        "Below is real speech by one teacher, transcribed word for word from their videos. You will write the "
        "transcript of a different lesson by the same person, on a subject they have not covered.\n\n"
        f"{real}\n\nThe same person again, each time beside a generic rewrite of the same content. Yours has to read "
        f"like <real>, never like <generic>:\n\n{contrast}\n\n"
        "What you write is also a transcript of someone talking, not prose written for the page. Take everything from "
        "the transcripts: how long sentences run and how they are joined, how often the speaker restarts, repeats a "
        "word, uses a filler or leaves a sentence loose, how they address the listener, how they point at what is on "
        "screen, how long they stay on one thing. Match how often each of these happens; do not tidy them away and do "
        "not turn an occasional habit into a constant one.\n"
        "Do not reuse the transcripts' examples or subject matter, and never repeat more than six of their words in a "
        "row. No names for the speaker or the channel, no sign-off, no mention of other videos by title. Output only "
        "the spoken words: no headings, labels, stage directions or notes.")


def build_user(topic, plan, k, so_far, content=True):
    beats = [f"passage {i + 1}{' <- write this one now' if i == k else ''}: "
             + " | ".join(f"[{b['beat']}]" + (f" {b['goal']} ({b['example_or_picture']})" if content else "")
                          for b in p["beats"])
             for i, p in enumerate(plan["passages"])]
    where = ("This is the very start of the lesson." if k == 0 else
             "It continues straight on from the last words above: no re-introduction, no recap.")
    end = "The lesson ends with this passage." if k == N_PASSAGES - 1 else "Stop where the next passage can carry on."
    if SHORT and k == N_PASSAGES - 1:
        end += (" By its end the lesson must answer every question it has raised. Close with a real closing line, a "
                "statement, not a question and not a pointer to another lesson.")
    return (f"Subject of the new lesson: {topic}\n\n"
            + ("Content plan (what to say, not how to say it):\n" if content else
               "Order of beats (you choose the content; every fact must be correct):\n") + "\n".join(beats)
            + ("\n\nFacts to stay consistent with:\n- " + "\n- ".join(plan["facts"]) if content else "")
            + (f"\n\nThe lesson so far:\n<so_far>\n{so_far}\n</so_far>" if so_far else "")
            + f"\n\nWrite passage {k + 1} of {N_PASSAGES}, about {PASSAGE_WORDS * 0.925:.0f} words. {where} {end}")


def words_of(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.replace("\u2019", "'").lower())


def longest_shared(text, sources):
    """Longest run of words that `text` shares with any source."""
    q, best = words_of(text), 0
    for s in sources:
        w = words_of(s)
        while True:
            n = best + 1
            have = {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}
            if not any(tuple(q[i:i + n]) in have for i in range(len(q) - n + 1)):
                break
            best = n
    return best


def check(text, sources):
    """Reasons to reject a candidate. Code only."""
    bad = []
    lift = longest_shared(text, sources)
    if lift > MAX_LIFT:
        bad.append(f"copies {lift} words")
    if st.NAMES.search(text) or CHANNEL.search(text):
        bad.append("names the teacher or channel")
    n = len(text.split())
    if not SHORT and not 0.8 * PASSAGE_WORDS <= n <= 1.6 * PASSAGE_WORDS:  # check_short has its own limits
        bad.append(f"{n} words")
    if re.search(r"^#|^\s*[-*] |\*\*|<\w+>|\[", text, re.M):
        bad.append("markup")
    return bad


def check_short(text, k, so_far):
    """Extra reasons to reject a candidate for passage k of a short lesson."""
    n, total = len(text.split()), len(so_far.split()) + len(text.split())
    if k < N_PASSAGES - 1:
        lo, hi = PASSAGE_WORDS - 30, PASSAGE_WORDS + 30
        return [] if lo <= n <= hi else [f"{n} words, wanted {lo}-{hi}"]
    bad = [] if SHORT_WORDS[0] <= total <= SHORT_WORDS[1] else [
        f"lesson is {total} words, wanted {SHORT_WORDS[0]}-{SHORT_WORDS[1]}"]
    return bad + (["lesson ends on a question"] if text.rstrip(" \"'").endswith("?") else [])


class Reranker:
    """Non-LLM scorer fitted on TRAIN text of the teacher and the distractor educators, for ranking candidates.

    Score = mean over a passage's masked word 1- and 2-grams of log P(gram | teacher) - log P(gram | others),
    every other educator weighted equally. It is deliberately NOT one of the verifiers eval/v2 reports, so
    their scores stay evidence about the winners. Only the topic masking is shared with eval/v2.
    """

    def __init__(self, teacher, docs=None):
        sys.path.append(str(ROOT / "eval" / "v2"))
        from text import mask
        self.mask = mask
        by = {}
        for d in docs or load(("train", "distractor")):
            by.setdefault(d["teacher"], Counter()).update(self.grams(d["text"]))
        vocab = Counter(g for c in by.values() for g in c)
        self.vocab = {g for g, n in vocab.items() if n >= 2}  # used by at least two educators
        prob = {t: self.smooth(c) for t, c in by.items()}
        others = [p for t, p in prob.items() if t != teacher]
        self.weight = {g: math.log(prob[teacher][g]) - math.log(statistics.mean(p[g] for p in others))
                       for g in self.vocab}

    def grams(self, text):
        t = self.mask(text)
        return Counter([*t, *pairwise(t)])

    def smooth(self, counts):
        total = sum(counts[g] for g in self.vocab) + 0.5 * len(self.vocab)
        return {g: (counts[g] + 0.5) / total for g in self.vocab}

    def score(self, text):
        gs = [(g, n) for g, n in self.grams(text).items() if g in self.vocab]
        return sum(self.weight[g] * n for g, n in gs) / max(sum(n for _, n in gs), 1)

    def rank(self, texts):
        """Indices of `texts`, best first, and their scores."""
        scores = [round(self.score(t), 4) for t in texts]
        return sorted(range(len(texts)), key=lambda i: -scores[i]), scores


def used_marks(texts):
    """Marks beyond . , ? and apostrophes that this teacher's transcripts really use, with their rate per 1,000
    words: at least 1 per 1,000 overall and present in half the videos."""
    words = sum(len(t.split()) for t in texts)
    rate = {m: round(1000 * sum(t.count(m) for t in texts) / words, 1) for m in MARKS}
    return {m: r for m, r in rate.items() if r >= 1 and 2 * sum(m in t for t in texts) >= len(texts)}


def surface(text):
    """Countable surface figures of speech: sentence length and rates per 1,000 words."""
    ss = st.sentences(text)
    lens = sorted(len(s.split()) for s in ss)
    rate = st.rates(text, {"questions": r"\?", "fillers": st.FILLERS, "doubled words": r"\b(\w+),? \1\b"})
    return {"mean": statistics.mean(lens), "spread": [lens[int(len(lens) * q)] for q in (0.1, 0.5, 0.9)], **rate,
            "and_so": sum(bool(re.match(r"(and|so)\b", s, re.I)) for s in ss) / len(ss)}


SMALL_WORDS = r"\b(two|three|four|five|six|seven|eight|nine)\b"
LARGE_WORDS = (r"\b(ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|"
               r"fifty|sixty|seventy|eighty|ninety)\b")


def number_style(texts):
    """How numbers are written: words holding a digit per 1,000 words, and which numbers are spelled out."""
    text = " ".join(texts)
    digits = [w for w in text.split() if re.search(r"\d", w)]
    small = sum(bool(re.fullmatch(r"\W*[2-9]\W*", w)) for w in digits)
    large = sum(bool(re.search(r"\d\d", w)) for w in digits)
    small_words, large_words = (len(re.findall(p, text, re.I)) for p in (SMALL_WORDS, LARGE_WORDS))
    return {"digits": 1000 * len(digits) / len(text.split()), "small_in_words": small_words / max(small + small_words, 1),
            "large_in_digits": large / max(large + large_words, 1),
            "percent": "%" if text.count("%") >= len(re.findall(r"\bpercent\b", text)) else "percent"}


def share(rate, k):
    """How often a feature should occur in passage k. Short lessons spread the lesson's total over the passages."""
    if not SHORT:
        return rate * PASSAGE_WORDS / 1000
    return round(rate * (k + 1) * PASSAGE_WORDS / 1000) - round(rate * k * PASSAGE_WORDS / 1000)


def number_block(real, k=0):
    n = real["numbers"]
    return (f" About {share(n['digits'], k):.0f} number(s) in digits in the whole passage, counting every "
            "repeat: keep the few figures the explanation needs and leave the plan's other figures out. Of the numbers "
            f"from two to nine, {n['small_in_words']:.0%} are written as words; of those from ten up, "
            f"{n['large_in_digits']:.0%} are in digits. Percentages are written with {n['percent']}.")


def off_target(text, real, length_tol=0.15):
    """How far a text lies outside the bands around the teacher's figures (by default 15% for sentence length, 30% for the
    question and number rates), summed. 0 = inside all three."""
    s = surface(text)
    pairs = ((s["mean"], real["mean"], length_tol), (s["questions"], real["questions"], 0.3),
             (number_style([text])["digits"], real["numbers"]["digits"], 0.3))
    return sum(max(0, (abs(x / t - 1) if t else x) - tol) for x, t, tol in pairs)


def target_block(real, arm="E", k=0):
    """The teacher's figures, scaled to one passage. Numbers only. C2 gets sentence length, questions and numbers."""
    if arm == "C2":
        q = share(real["questions"], k)
        return (f"\n\nCounted in this speaker's real transcripts, and wanted in this passage: sentences average "
                f"{real['mean']:.0f} words (one in ten under {real['spread'][0]}, half under {real['spread'][1]}, one in "
                f"ten over {real['spread'][2]}), and the long ones chain clause to clause; {q:.0f} question(s) in the "
                f"whole passage.{number_block(real, k)}")
    if arm == "E3":
        lo, hi = real["mean"] * 0.85, real["mean"] * 1.15
        return target_block(real, "E2", k) + (
            f" The average sentence length of the passage has to come out between {lo:.0f} and {hi:.0f} words, so at least "
            f"half of the sentences are under {real['spread'][1]} words and stand between the long ones.")
    n = {x: share(real[x], k) for x in ("questions", "fillers", "doubled words")}
    return (f"\n\nCounted in this speaker's real transcripts, and wanted in this passage: sentences average "
            f"{real['mean']:.0f} words (one in ten under {real['spread'][0]}, half under {real['spread'][1]}, one in ten "
            f"over {real['spread'][2]}), and the long ones chain clause to clause; {n['questions']:.0f} question(s) in "
            f"the whole passage; {n['fillers']:.0f} filler(s) (um, you know, kind of, sort of, I mean); "
            f"{n['doubled words']:.0f} place(s) where a word is said twice in a row; {real['and_so']:.0%} of sentences "
            "open with And or So. Punctuation is only . , ? and apostrophes" + "".join(
                f", plus {m} about {share(rate, k):.0f} time(s)" for m, rate in real["marks"].items()) + "." + (number_block(real, k) if arm != "E" else ""))


def caption_marks(text, marks):
    """Swap or drop every mark outside . , ? apostrophes and `marks` (from used_marks). No word changes."""
    text = re.sub(r"\s*(?:--+|[\u2014\u2013])\s*(?=\D)|\s+-+\s+", " -- " if "--" in marks else ", ", text)
    if swap := "".join(m for m in ":;(" if m not in marks):
        text = re.sub(rf"\s*[{swap}]\s*(?=\D)", ", ", text)
    if "(" not in marks:
        text = text.replace(")", "")
    if '"' not in marks:
        text = re.sub(r"[\"\u201c\u201d]", "", text)
    if "!" not in marks:
        text = text.replace("!", ".")
    return re.sub(r",\s*([,.?])", r"\1", text)


def write_passage(system, user, model, sources, n, reranker, real=None, arm="E", so_far="",
                  extra_check=None):
    """n = 1: first candidate that passes the checks. n > 1: best-ranked one that does. With `real` figures, arm E
    puts candidates within 20% of the teacher's mean sentence length first; C2 and E2 put first those that leave the
    lesson so far closest to the teacher's bands (off_target). `extra_check` adds reasons to reject; with it, a passage
    whose candidates all fail gets one more round of n."""
    def problems(t):
        return check(t, sources) + (extra_check(t) if extra_check else [])
    first = ask(system, user, model, 0)  # alone, so the others read the prompt cache
    if n > 1:
        with ThreadPoolExecutor(n - 1) as ex:
            texts = [first, *ex.map(lambda i: ask(system, user, model, i), range(1, n))]
            if extra_check and all(map(problems, texts)):
                texts += ex.map(lambda i: ask(system, user, model, i), range(n, 2 * n))
        texts = [caption_marks(t, real["marks"]) for t in texts] if real and arm != "C2" else texts
        order, scores = reranker.rank(texts)
        if real and arm != "E":
            order.sort(key=lambda i: round(off_target(f"{so_far}\n\n{texts[i]}", real, LENGTH_TOLERANCE.get(arm, 0.15)), 3))
        elif real:
            order.sort(key=lambda i: abs(surface(texts[i])["mean"] / real["mean"] - 1) > 0.2)  # stable
    else:
        texts, order, scores = [first], [0], [None]
        while check(texts[-1], sources) and len(texts) < 4:
            order.append(len(texts))
            texts.append(ask(system, user, model, len(texts)))
            scores.append(None)
    issues = [problems(t) for t in texts]
    pick = next((i for i in order if not issues[i]), min(order, key=lambda i: len(issues[i])))
    return texts[pick], {"picked": pick, "order": order, "scores": scores, "issues": issues, "candidates": texts}


def restore_speech(text, ctx, sources, model):
    """Arm D: one more pass over a finished passage, driven by per-1,000-word rates counted in the real text.
    Returns the new text and None, or the text unchanged and the reason no attempt could be used."""
    pats = {"fillers": st.FILLERS, "doubled_words": r"\b(\w+),? \1\b", "hedges": st.HEDGES}
    real = " ".join(sources)
    want, have = st.rates(real, pats), st.rates(text, pats)
    lens = sorted(len(s.split()) for s in st.sentences(real))
    band = [lens[int(len(lens) * q)] for q in (0.1, 0.5, 0.9)]
    mine = sorted(len(s.split()) for s in st.sentences(text))
    system = ("You restore a cleaned-up transcript to what was really said. This is the speaker, word for word:\n\n"
              f"<transcript>\n{ctx[0][1]}\n</transcript>")
    user = (f"This passage was over-edited:\n<passage>\n{text}\n</passage>\n\nRates per 1,000 words, real speaker: "
            f"{want}. This passage: {have}.\nSentence length in words at the 10th, 50th and 90th percentile, real "
            f"speaker: {band}. This passage: {[mine[int(len(mine) * q)] for q in (0.1, 0.5, 0.9)]}.\n\nReturn the "
            "passage with those numbers brought to the speaker's, by joining or splitting sentences and by adding or "
            "removing fillers, repeated words and restarts where this speaker has them. If a number already matches, "
            "leave that feature alone. Keep every fact, the order and about the same length. It will be read aloud, so "
            "it must still be easy to follow. Return only the passage.")
    for i in range(3):
        out = ask(system, user, model, i)
        bad = check(out, sources)
        if not bad:
            return out, None
    return text, f"restore pass not applied, last attempt: {', '.join(bad)}"


# --------------------------------------------------------------------------- one lesson
def slug(topic):
    return "_".join(re.findall(r"[a-z0-9]+", topic.lower().replace("'", ""))[:6])


def write_lesson(teacher, topic, arm, out, c_model=SONNET, n_cand=4, reranker=None, brief=None, name=None):
    model = {"F": SONNET, "B": SONNET, "B-opus": OPUS}.get(arm, c_model)
    n = n_cand if arm in RERANKED else 1
    docs = train_docs(teacher)
    sources = [d["text"] for d in docs]
    ctx, pairs, plan = context(teacher, topic, arm), contrast_pairs(teacher, topic), make_plan(teacher, topic, brief)
    system, passages = build_system(ctx, pairs), []
    real = ({**surface(" ".join(sources)), "marks": used_marks(sources), "numbers": number_style(sources)}
            if arm in ("E", "C2", "E2", *NO_PLAN) else None)
    openings = [o for b in move_grammar(teacher)["beats"].values() for o in b.get("verbatim_openings", [])]
    near = near_openings(teacher, topic, [*openings, *(a for a, _ in pairs), *(t for _, t in ctx)])
    for k, p in enumerate(plan["passages"]):
        so_far = "\n\n".join(x["text"] for x in passages)
        user = build_user(topic, plan, k, so_far, arm not in NO_PLAN) + (target_block(real, arm, k) if real else "")
        text, info = write_passage(system, user, model, sources, n, reranker, real, arm, so_far,
                                   (lambda t, k=k, before=so_far: check_short(t, k, before)) if SHORT else None)
        passages.append({"i": k + 1, "beats": p["beats"], "text": text, **info})
    issues = [{"passage": p["i"], "problem": b} for p in passages for b in p["issues"][p["picked"]]]
    if arm == "D":  # after the whole lesson is chosen, so D and C share every earlier step
        for p in passages:
            p["text_before_pass"] = p["text"]
            p["text"], problem = restore_speech(p["text"], ctx, sources, model)
            if problem:
                issues.append({"passage": p["i"], "problem": problem})
    text = "\n\n".join(p["text"] for p in passages)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"{arm}_{teacher}_{name or slug(topic)}"
    meta = {"teacher": teacher, "topic": topic, "arm": arm, "model": model, "candidates_per_passage": n,
            "context": [{"video_id": v, "words": len(t.split())} for v, t in ctx], "words": len(text.split()),
            "longest_shared_run": longest_shared(text, sources), "issues": issues,
            "same_area_excerpts_in_prompts": near, "plan": plan, "passages": passages}
    f.with_suffix(".json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    f.with_suffix(".md").write_text(text + "\n")
    print(f"{time.strftime('%H:%M:%S')} {f.name}: {meta['words']} words, longest shared run "
          f"{meta['longest_shared_run']}, ${spent():.2f}, excerpts from same-area videos in the prompts: "
          f"{'not checked, topic has no entry in AREAS' if near is None else len(near)}", flush=True)
    if issues:
        print(f"FAILED CHECKS {f.name}: {issues}", flush=True)
    return issues


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--teacher", nargs="+", required=True)
    ap.add_argument("--topic", nargs="+", required=True)
    ap.add_argument("--arm", nargs="+", required=True, choices=["F", "B", "B-opus", *RERANKED])
    ap.add_argument("--out", default=str(RUN / "scripts"))
    ap.add_argument("--c-model", default=SONNET, choices=list(PRICES), help="writer for the reranked arms")
    ap.add_argument("--candidates", type=int, default=4)
    ap.add_argument("--allow-failed", action="store_true", help="exit 0 even if a shipped passage failed its checks")
    ap.add_argument("--short", action="store_true", help="one complete lesson of 480-540 words")
    ap.add_argument("--brief", type=Path, help="JSON with facts, rules and optional notes per teacher")
    ap.add_argument("--name", help="file name after <arm>_<teacher>_, instead of the topic (one topic only)")
    a = ap.parse_args()
    if a.name and len(a.topic) > 1:
        ap.error("--name needs exactly one --topic")
    if a.short:
        globals().update(SHORT_SHAPE)
    brief = json.loads(a.brief.read_text()) if a.brief else None
    os.environ.pop("LM_ALLOW_FROZEN", None)  # this process must never be able to read the evaluation reference
    RUN.mkdir(parents=True, exist_ok=True)
    runmeta.start(RUN, a, {"writer": [SONNET, OPUS], "c_model": a.c_model})
    for t in a.teacher:
        move_grammar(t)
    pairs = [(t, topic) for t in a.teacher for topic in a.topic]
    with ThreadPoolExecutor(5) as ex:  # shared stages first, so that arms never pay for them twice
        list(ex.map(lambda x: (make_plan(*x, brief), contrast_pairs(*x)), pairs))
        rr = {t: Reranker(t) for t in a.teacher} if set(RERANKED) & set(a.arm) else {}
        failed = 0
        for arm in a.arm:  # arm by arm: D reads C's cached candidates
            failed += sum(map(bool, ex.map(
                lambda x, arm=arm: write_lesson(*x, arm, a.out, a.c_model, a.candidates, rr.get(x[0]), brief, a.name),
                pairs)))
    if failed and not a.allow_failed:
        raise SystemExit(f"{failed} script(s) hold passages that failed their checks (see `issues` in the .json files)")


if __name__ == "__main__":
    main()
