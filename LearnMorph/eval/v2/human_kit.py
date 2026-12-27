"""Human test kit: one static HTML file (no server) with blinded pairs, and a scorer for the answers.

  build   uv run python eval/v2/human_kit.py build --scripts a.md=<video_id> b.md=<video_id> \
              --teacher 3b1b --tag kit1 [--teacher-label "the teacher you know"] [--pairs-per-script 5]
          -> eval/v2/human/<tag>.html       send this file to participants; it opens in any browser
             eval/v2/human/<tag>.key.json   the answer key: KEEP PRIVATE, never send it
  score   uv run python eval/v2/human_kit.py score --key eval/v2/human/<tag>.key.json answers_*.json

Pair types (order and sides shuffled per kit, fixed seed):
  real_vs_gen      real teacher passage vs generated passage, with the teacher's excerpts shown:
                   "which one is really by this teacher?"   PLAN.md bar: generated picked in >= 35% of pairs
  gen_vs_other     generated passage vs a real passage by another educator: "which one is this teacher?"
  real_vs_other    real teacher vs real other educator (attention check: should be near 100%)
  real_vs_real     two real passages by the teacher (control: "can't tell" or a coin flip is the right outcome)
Every question has a "can't tell" option. The HTML holds no labels; ids are given after shuffling and every pair
asks the same question, so neither gives the pair type away.

PATH=VIDEO_ID says which frozen video the script shares its topic with: the real passage then comes from that video
and other educators' passages from the same subject. Without it a reader can pick the generated side by subject
alone. The builder prints a leak check and writes nothing if it fails; --allow-leaky writes the kit anyway, with a
warning at the top of the key file. No sentence is shown twice while the texts last. Without --scripts it builds a
sanity kit: the teacher against other real educators.
"""
import argparse
import hashlib
import html
import json
import random
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stats import cluster_bootstrap, rnd
from text import (
    FUNCTION_WORDS,
    V2,
    frozen_reference,
    is_maths,
    load_corpus,
    load_script,
    name_masker,
    raw_sentences,
    raw_window,
)

EXCERPT_WORDS = 150
TAG = "NAMETAG"
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Which one is the teacher?</title><style>
body{font:17px/1.55 Georgia,serif;max-width:1100px;margin:0 auto;padding:24px;color:#1c1c1c;background:#faf9f6}
h1{font-size:24px} .muted{color:#666;font-size:15px} .ex{background:#efece4;padding:12px 16px;border-radius:8px;margin:8px 0;font-size:15px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0} .p{background:#fff;border:1px solid #ddd;border-radius:8px;padding:14px 18px}
.p h3{margin:0 0 6px;font:600 14px system-ui} .choices{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
button{font:600 15px system-ui;padding:10px 18px;border-radius:8px;border:1px solid #888;background:#fff;cursor:pointer}
button.sel{background:#1c1c1c;color:#fff} button.nav{border-color:#1c1c1c} button:disabled{opacity:.4;cursor:default}
details{margin:8px 0} input,select{font:15px system-ui;padding:6px;margin:4px 0} @media(max-width:800px){.pair{grid-template-columns:1fr}}
</style></head><body><div id="app"></div><script>
const KIT = __DATA__;
const state = {i:-1, answers:{}, who:"", knows:"", t0:Date.now(), times:{}};
const $ = (h)=>{document.getElementById("app").innerHTML=h};
function intro(){ $(`<h1>Which one is the teacher?</h1>
<p>You will see ${KIT.pairs.length} pairs of short passages from teaching videos, written out as text. For each pair, answer one question.
There are no trick rules: go with your ear. If you really cannot tell, say so. It takes about ${KIT.minutes} minutes.</p>
<p class="muted">Names are replaced with [name]. Some passages may be imitations. Judge the voice, not the subject.</p>
<p><label>Your name or initials<br><input id="who"></label></p>
<p><label>How well do you know ${KIT.label}'s videos?<br><select id="knows"><option value="">choose</option>
<option>never watched</option><option>watched a few</option><option>watched many</option></select></label></p>
<button class="nav" onclick="start()">Start</button>`)}
function start(){state.who=document.getElementById("who").value.trim();state.knows=document.getElementById("knows").value;
 if(!state.who||!state.knows){alert("Please fill in both fields.");return} state.i=0;state.t0=Date.now();show()}
function show(){const q=KIT.pairs[state.i], a=state.answers[q.id];
 const ex=q.excerpts.length?`<details><summary>Need a reminder? Open an excerpt from ${KIT.label}</summary>${q.excerpts.map(e=>`<div class="ex">${e}</div>`).join("")}</details>`:"";
 $(`<p class="muted">Pair ${state.i+1} of ${KIT.pairs.length}</p>${ex}<h1>${q.question}</h1>
 <div class="pair"><div class="p"><h3>Passage A</h3>${q.a}</div><div class="p"><h3>Passage B</h3>${q.b}</div></div>
 <div class="choices">${["A","B","cannot_tell"].map(c=>`<button class="${a===c?"sel":""}" onclick="pick('${c}')">${c==="cannot_tell"?"Can't tell":"Passage "+c}</button>`).join("")}</div>
 <div class="choices"><button class="nav" ${state.i?"":"disabled"} onclick="go(-1)">Back</button>
 <button class="nav" ${a?"":"disabled"} onclick="go(1)">${state.i===KIT.pairs.length-1?"Finish":"Next"}</button></div>`);window.scrollTo(0,0)}
function pick(c){const q=KIT.pairs[state.i];state.answers[q.id]=c;state.times[q.id]=Math.round((Date.now()-state.t0)/1000);show()}
function go(d){state.i+=d;state.t0=Date.now();if(state.i>=KIT.pairs.length)done();else show()}
function done(){const out={kit:KIT.tag,build:KIT.build,participant:state.who,knows_teacher:state.knows,finished:new Date().toISOString(),answers:state.answers,seconds:state.times};
 const url=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{type:"application/json"}));
 const name=`answers_${KIT.tag}_${state.who.replace(/[^a-z0-9]+/gi,"_")}.json`;
 $(`<h1>Done. Thank you.</h1><p>Click to save your answers, then send the file back.</p>
 <p><a download="${name}" href="${url}"><button class="nav">Download ${name}</button></a></p>
 <p class="muted">Nothing was sent anywhere: this page works offline and your answers exist only in that file.</p>`)}
intro();
</script></body></html>"""


MAX_SENTENCE_RATIO = 1.5
SPOKEN = {"%": " percent", "+": " plus ", "=": " equals ", "^": " to the ", "°": " degrees", "&": " and ", "@": " at "}
PUNCT = {",": ",", "?": r"\?", "'": "'", "hyphen": "-", "digits": r"\d", "other": r"[^\w\s.,?'-]"}


ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
           "twelve": "twelfth"}


def _cardinal(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + (f" {ONES[n % 10]}" if n % 10 else "")
    for size, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{_cardinal(n // size)} {name}" + (f" {_cardinal(n % size)}" if n % size else "")


def spell_numbers(text):
    """Every number in words: 4 -> four, 4.6 -> four point six, 1987 -> nineteen eighty seven, 24th -> twenty fourth.

    A DISPLAY normalisation, decided on 27 Dec 2026 AFTER seeing kit results: digits marked the generated side, and
    "4" or "four" is the transcriber's spelling, not the teacher's voice. Off by default; say so when it is used.
    """
    def one(m):
        whole, frac, suffix = m["whole"].replace(",", ""), m["frac"], (m["suffix"] or "").lower()
        n = int(whole)
        if len(whole) > 15 or (len(whole) > 1 and whole[0] == "0"):  # codes and very long numbers: digit by digit
            out = " ".join(ONES[int(d)] for d in whole)
        elif re.fullmatch(r"1\d{3}", whole) and "," not in m["whole"] and not frac and n % 1000 > 9:  # years
            last = "hundred" if n % 100 == 0 else f"oh {ONES[n % 100]}" if n % 100 < 10 else _cardinal(n % 100)
            out = f"{_cardinal(n // 100)} {last}"
        else:
            out = _cardinal(n)
        if frac:
            out += " point " + " ".join(ONES[int(d)] for d in frac)
        head, _, last = out.rpartition(" ")
        if suffix == "s":
            last = last[:-1] + "ies" if last.endswith("y") else last + ("es" if last.endswith("x") else "s")
        elif suffix:
            last = ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
        out = f"{head} {last}".strip()
        before = text[:m.start()].rstrip()
        out = out[0].upper() + out[1:] if not before or before[-1] in ".?" else out
        return (" " if text[m.start() - 1:m.start()].isalpha() else "") + out + (" " if text[m.end():m.end() + 1].isalpha() else "")
    text = re.sub(r"(?P<whole>\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.(?P<frac>\d+))?(?P<suffix>(?:st|nd|rd|th|s)\b)?", one, text, flags=re.I)
    return re.sub(rf"\b({'|'.join(TENS[2:])})-({'|'.join(ONES[1:10])})\b", r"\1 \2", text, flags=re.I)


def plain(text, spell=False):
    """The punctuation real captions use and nothing else (. , ? ' and hyphens inside words), for every passage."""
    t = text.replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"(?<=\d)\s*/\s*(?=\d)", " over ", t)
    t = re.sub(r"\s[-\u2212]\s?(?=\d|[b-hj-zB-HJ-Z]\b)", " minus ", t)  # before a number or a one-letter variable
    for k, v in SPOKEN.items():
        t = t.replace(k, v)
    t = re.sub(r"\.{2,}|\u2026|!", ".", t)
    t = re.sub(r"\s*[:;\u2013\u2014]\s*|\s+-+\s*|-+\s+|--+", ", ", t)
    t = re.sub(r"(?<!\w)'|'(?!\w)", " ", t)              # single quotation marks, not apostrophes
    t = re.sub(r"[^\w\s.,?'-]", " ", t).replace("_", " ")
    t = re.sub(r"\s+([.,?])", r"\1", t)
    t = re.sub(r"([.,?])(?:\s*[.,?])+", lambda m: "?" if "?" in m[0] else "." if "." in m[0] else ",", t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    return spell_numbers(t) if spell else t


def spans(text, mask_names, words=220, spell=False):
    """{word count: [(first sentence, last sentence, passage), ...]} for runs of whole sentences within 10% of `words`.
    Runs that contain a hidden name are left out, because only real passages would show the [name] tag."""
    text = mask_names(text).replace("[name]", TAG)  # raw_sentences drops anything in square brackets
    ss = [None if TAG in s else plain(s, spell) for s in raw_sentences(text)]
    lens, out = [len(s.split()) if s else 0 for s in ss], {}
    lo, hi = 0.9 * words, 1.1 * words
    for i in range(len(ss)):
        n = 0
        for j in range(i, len(ss)):
            n += lens[j]
            if ss[j] is None or n > hi:
                break
            if n >= lo:
                out.setdefault(n, []).append((i, j, " ".join(x for x in ss[i:j + 1] if x)))
    return out


def equal_pair(x, y, rng, used=None):
    """One passage from each side, whole sentences, exactly the same number of words. `used` is the kit's record of
    sentences already shown: they are not shown again, unless a text has run out ("reused" is then added to it)."""
    used = set() if used is None else used

    def fresh(side):
        out = {n: [p for p in ps if used.isdisjoint((id(side), k) for k in range(p[0], p[1] + 1))]
               for n, ps in side.items()}
        return {n: ps for n, ps in out.items() if ps}
    fx, fy = fresh(x), fresh(y)
    if not set(fx) & set(fy):
        used.add("reused")
        fx, fy = x, y
    common = sorted(set(fx) & set(fy))
    if not common:
        raise SystemExit("no two passages of equal length: a script is too short or has almost no sentence ends")
    n = rng.choice(common)
    picks = rng.choice(fx[n]), rng.choice(fy[n])
    for side, (i, j, _) in zip((x, y), picks, strict=True):
        used.update((id(side), k) for k in range(i, j + 1))
    return picks[0][2], picks[1][2]


def _topic_words(text):
    """Content words, plural endings merged."""
    ws = re.findall(r"[a-z]+", text.lower())
    return {w.removesuffix("s") for w in ws if len(w) > 3 and w not in FUNCTION_WORDS}


def gaps(gen, real, features):
    """{feature: (share of generated passages with it, share of real ones)}, widest gap first."""
    g, r = [features(t) for t in gen], [features(t) for t in real]
    sh = {w: (sum(w in s for s in g) / len(g), sum(w in s for s in r) / len(r)) for w in set().union(*g, *r)}
    return dict(sorted(sh.items(), key=lambda kv: (-abs(kv[1][0] - kv[1][1]), kv[0])))


def widest(sh):
    return max((abs(a - b) for a, b in sh.values()), default=0.0)


def _punct(text):
    return {k for k, rx in PUNCT.items() if re.search(rx, text)}


def chance_gaps(plan, rng, draws=200):
    """What an honest kit of THIS size shows by chance: the 95th percentile of the widest word gap and the widest
    punctuation gap when the "generated" side is really the same teacher in another video on a similar subject.
    `plan` = [(real passages by length, [stand-in videos, same form], number of pairs)], one entry per script.
    Shuffling sides pair by pair instead would be too strict: passages of one script share their vocabulary."""
    words, punct = [], []
    for _ in range(draws):
        g, r, used = [], [], set()
        for real, stand_ins, n in plan:
            other = rng.choice(stand_ins)
            for _ in range(n):
                a, b = equal_pair(other, real, rng, used)
                g.append(a)
                r.append(b)
        words.append(widest(gaps(g, r, _topic_words)))
        punct.append(widest(gaps(g, r, _punct)))

    def p95(xs):
        return sorted(xs)[int(0.95 * len(xs))]
    return {"words": p95(words), "punctuation": p95(punct)}


def leak_check(gen, real, chance, side="generated"):
    """Can a reader tell the two sides apart without listening to the voice? gen[i] and real[i] are one pair;
    `chance` = chance_gaps(...); `side` names what `gen` holds."""
    words, punct = gaps(gen, real, _topic_words), gaps(gen, real, _punct)
    n = [(len(a.split()), len(b.split())) for a, b in zip(gen, real, strict=True)]
    sent = [statistics.median(len(t.split()) / max(1, len(re.findall(r"[.?]+(?=\s|$)", t))) for t in passages)
            for passages in (gen, real)]
    length = {f"{side}_longer": sum(a > b for a, b in n), "real_longer": sum(b > a for a, b in n),
              "equal": sum(a == b for a, b in n), "largest_gap": rnd(max(abs(a - b) / max(a, b) for a, b in n), 3)}
    fails = [name for name, bad in (
        ("passage length", length["largest_gap"] > 0.03 or
         abs(length[f"{side}_longer"] - length["real_longer"]) > max(2, 0.25 * len(n))),
        ("punctuation", widest(punct) > chance["punctuation"]),
        ("topic words", widest(words) > chance["words"]),
        ("sentence length", max(sent) / min(sent) >= MAX_SENTENCE_RATIO)) if bad]

    def show(sh, k):
        return {w: {side: rnd(a, 2), "real": rnd(b, 2)} for w, (a, b) in list(sh.items())[:k]}
    return {"ok": not fails, "fails": fails, "side": side, "n_pairs": len(n), "length": length, "punctuation": show(punct, len(PUNCT)),
            "words_per_sentence": {side: rnd(sent[0], 1), "real": rnd(sent[1], 1)}, "top_words": show(words, 5),
            "chance_limits": {k: rnd(v, 2) for k, v in chance.items()}}


def print_leak(k):
    side = k["side"]

    def shares(d):
        return ", ".join(f"{w} {v[side]:.0%} vs {v['real']:.0%}" for w, v in d.items())
    s, n, c = k["words_per_sentence"], k["length"], k["chance_limits"]
    print(f"\nLEAK CHECK over {k['n_pairs']} pairs, {side} vs real teacher: "
          f"{'PASS' if k['ok'] else 'FAIL (' + ', '.join(k['fails']) + ')'}")
    print(f"  longer passage       {side} {n[side + '_longer']}, real {n['real_longer']}, equal {n['equal']}; "
          f"largest gap {n['largest_gap']:.1%}   (limit 3%)")
    print(f"  punctuation present  {shares(k['punctuation'])}   ({side} vs real; limit {c['punctuation']:.0%} gap)")
    print(f"  words marking a side {shares(k['top_words'])}   (limit {c['words']:.0%} gap)")
    a, b = s[side], s["real"]
    print(f"  words per sentence   {side} {a}, real {b}, ratio {max(a, b) / min(a, b):.2f}   (limit {MAX_SENTENCE_RATIO})")
    print("  gap limits = 95th percentile for real passages against real ones by the same teacher, at this kit size")


def build(a):
    docs, info = load_corpus()
    T, rng, m = a.teacher, random.Random(f"kit-{a.seed}-{a.tag}"), name_masker()
    tdocs = [d for d in docs if d["teacher"] == T]
    others = [d for d in docs if d["teacher"] != T]
    if len(tdocs) < 2 or not others:
        raise SystemExit("need at least 2 videos of the teacher and 1 other educator")
    frozen = frozen_reference(docs, T)
    # real passages come from frozen videos only; excerpts always from the remaining videos
    ex_src = [d for d in tdocs if d["split"] != "frozen"]
    scripts = []
    for spec in a.scripts:
        path, _, vid = spec.partition("=")
        match = [d for d in frozen if d["video_id"] == vid]
        if vid and not match:
            raise SystemExit(f"{vid} is not a frozen video of {T}: {[d['video_id'] for d in frozen]}")
        p = Path(path)
        scripts.append((load_script(p), f"{p.parent.parent.name}/{p.stem}", match))
    if len({n for _, n, _ in scripts}) < len(scripts):
        scripts = [(t, f"{i}:{n}", m) for i, (t, n, m) in enumerate(scripts)]
    real_src = [m[0] for _, _, m in scripts if m] or frozen  # controls use the same videos as the scripts

    def same_subject(d, pool):
        """Videos in `pool` closest in subject to d: same topic label, else same side of maths / non-maths."""
        return [x for x in pool if x["topic"] == d["topic"]] or [x for x in pool if is_maths(x) == is_maths(d)] or pool

    cache = {}

    def sp(d):
        if d["video_id"] not in cache:
            cache[d["video_id"]] = spans(d["text"], m, a.passage_words, a.spell_numbers)
        return cache[d["video_id"]]

    def usable(pool):
        return [d for d in pool if sp(d)] or pool

    def excerpts(avoid):
        pool = [d for d in ex_src if d["video_id"] not in avoid] or ex_src
        raw = [m(raw_window(rng.choice(pool)["text"], EXCERPT_WORDS, rng)) for _ in range(a.excerpts)]
        return [html.escape(plain(t.replace("[name]", TAG), a.spell_numbers).replace(TAG, "[name]")) for t in raw]
    # without scripts this is a sanity kit: the teacher against other real educators, to see if a person can do the task
    side, watched = ("generated", "real_vs_gen") if scripts else ("other educator", "real_vs_other")
    made, left, right, used, lead = [], [], [], set(), Counter()

    def add(kind, x, y, x_role, y_role, cluster, avoid):
        coin = rng.random() < 0.5
        x_first = coin if lead[kind] == 0 else lead[kind] < 0  # each side comes first equally often in every pair type
        lead[kind] += 1 if x_first else -1
        made.append(({"question": q_teacher, "excerpts": excerpts(avoid),
                      "a": html.escape(x if x_first else y), "b": html.escape(y if x_first else x)},
                     {"type": kind, "A": x_role if x_first else y_role, "B": y_role if x_first else x_role,
                      "cluster": cluster}))
        if kind == watched:  # (generated or other educator, real teacher)
            left.append(y if x_role == "real_teacher" else x)
            right.append(x if x_role == "real_teacher" else y)
    q_teacher = f"Which passage is really by {a.teacher_label}?"
    plan = []
    for text, name, match in scripts:
        gen, real = spans(text, m, a.passage_words, a.spell_numbers), match or real_src
        for _ in range(a.pairs_per_script):
            rd = rng.choice(real)
            add("real_vs_gen", *equal_pair(gen, sp(rd), rng, used), "generated", "real_teacher", name, {rd["video_id"]})
        for _ in range(max(1, a.pairs_per_script // 2)):
            od = rng.choice(usable(same_subject(match[0], others) if match else others))
            add("gen_vs_other", *equal_pair(gen, sp(od), rng, used), "generated", "real_other", name, set())
        rd = rng.choice(real)
        plan.append((sp(rd), [sp(d) for d in usable(same_subject(rd, ex_src))], a.pairs_per_script))
    turn = rng.sample(real_src, len(real_src))  # controls go round the teacher's videos evenly
    for c in range(a.controls):
        rd = turn[c % len(turn)]
        od = rng.choice(usable(same_subject(rd, others)))
        add("real_vs_other", *equal_pair(sp(rd), sp(od), rng, used), "real_teacher", "real_other",
            "control:" + rd["video_id"], {rd["video_id"]})
        if not scripts:
            plan.append((sp(rd), [sp(d) for d in usable(same_subject(rd, ex_src))], 1))
            continue
        d2 = rng.choice(usable(same_subject(rd, [d for d in tdocs if d is not rd])))
        add("real_vs_real", *equal_pair(sp(rd), sp(d2), rng, used), "real_teacher", "real_teacher_2",
            "control:" + rd["video_id"], {rd["video_id"], d2["video_id"]})
    rng.shuffle(made)
    pairs = [{"id": f"p{i + 1:03d}", **p} for i, (p, _) in enumerate(made)]
    key = {f"p{i + 1:03d}": k for i, (_, k) in enumerate(made)}
    leak = leak_check(left, right, chance_gaps(plan, rng), side)
    print_leak(leak)
    if "reused" in used:
        print("  NOTE: a text ran out of fresh sentences, so some passages overlap; ask for fewer or shorter pairs")
    if not leak["ok"] and not a.allow_leaky:
        print("\nNo kit written. Fix the scripts, or pass --allow-leaky to build it for an informal look.")
        return False
    warning = {} if leak["ok"] else {"WARNING": f"LEAKY KIT ({', '.join(leak['fails'])}): a reader can tell the sides apart without knowing "
                                                 "the teacher. Informal look only; do not quote its results."}
    out = V2 / "human"
    out.mkdir(exist_ok=True)
    minutes = round(sum(len(p[k].split()) for p in pairs for k in "ab") / 230)  # reading speed, excerpts left closed
    build_id = hashlib.sha1(json.dumps(pairs).encode()).hexdigest()[:8]  # ties an answers file to this exact page
    data = json.dumps({"tag": a.tag, "build": build_id, "label": a.teacher_label, "minutes": minutes, "pairs": pairs}).replace("</", "<\\/")
    (out / f"{a.tag}.html").write_text(PAGE.replace("__DATA__", data))
    if a.spell_numbers:
        warning["DISPLAY"] = ("Numbers are spelled out on both sides. Decided 27 Dec 2026 after seeing kit results, in which "
                              "digits marked the generated side.")
    (out / f"{a.tag}.key.json").write_text(json.dumps(
        {**warning, "tag": a.tag, "build": build_id, "teacher": T, "manifest_sha1": info["manifest_sha1"], "leak_check": leak, "pairs": key}, indent=1))
    kinds = {}
    for k in key.values():
        kinds[k["type"]] = kinds.get(k["type"], 0) + 1
    print(f"\n{len(pairs)} pairs {kinds}\n  send:    {out / (a.tag + '.html')}\n  private: {out / (a.tag + '.key.json')}")
    for note in warning.values():
        print(f"  {note}")
    return True


def score(a):
    kit = json.loads(Path(a.key).read_text())
    key = kit["pairs"]
    rows, people = [], []
    for f in a.answers:
        ans = json.loads(Path(f).read_text())
        if ans.get("build") != kit.get("build"):
            raise SystemExit(f"{Path(f).name} was answered on another build of this kit than {Path(a.key).name}: use that kit's key")
        people.append({"participant": ans["participant"], "knows_teacher": ans.get("knows_teacher"),
                       "answered": len(ans["answers"])})
        for pid, choice in ans["answers"].items():
            k = key[pid]
            picked = k.get(choice) if choice in ("A", "B") else "cannot_tell"
            rows.append({"type": k["type"], "picked": picked, "script": k["cluster"], "participant": ans["participant"],
                         "knows": ans.get("knows_teacher")})
    target = {"real_vs_gen": "generated", "gen_vs_other": "generated", "real_vs_other": "real_teacher",
              "real_vs_real": "cannot_tell"}
    out = {"participants": people, "by_type": {}}
    for kind, want in target.items():
        rs = [r for r in rows if r["type"] == kind]
        if not rs:
            continue
        rate = lambda x, want=want: sum(r["picked"] == want for r in x) / len(x)  # noqa: E731
        # judgements are clustered twice: by script and by participant. Report both intervals; quote the wider.
        out["by_type"][kind] = {
            "measures": f"share of answers that picked '{want}'", "rate": rnd(rate(rs)), "n_answers": len(rs),
            "cannot_tell_share": rnd(sum(r["picked"] == "cannot_tell" for r in rs) / len(rs)),
            "ci95_by_script": cluster_bootstrap(rs, rate, key="script"),
            "ci95_by_participant": cluster_bootstrap(rs, rate, key="participant"),
            "n_scripts": len({r["script"] for r in rs}), "n_participants": len({r["participant"] for r in rs}),
            "per_script": {s: rnd(rate([r for r in rs if r["script"] == s])) for s in sorted({r["script"] for r in rs})},
            "by_familiarity": {k: rnd(rate([r for r in rs if r["knows"] == k])) for k in sorted({str(r["knows"]) for r in rs})}}
    g = out["by_type"].get("real_vs_gen")
    if g:
        out["plan_bar"] = {"bar": "generated picked as the teacher in >= 35% of real-vs-generated pairs",
                           "rate": g["rate"], "met": g["rate"] >= 0.35,
                           "attention_check_real_vs_other": out["by_type"].get("real_vs_other", {}).get("rate")}
    warning = kit.get("WARNING")
    out = {"WARNING": warning, **out} if warning else out
    print(json.dumps(out, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--scripts", nargs="*", default=[], metavar="PATH[=VIDEO_ID]",
                   help="leave out for a sanity kit: the teacher vs other real educators, --controls pairs")
    b.add_argument("--passage-words", type=int, default=220)
    b.add_argument("--spell-numbers", action="store_true",
                   help="write every number in words on both sides (display only; decided after seeing results)")
    b.add_argument("--allow-leaky", action="store_true", help="write the kit even if the leak check fails")
    b.add_argument("--teacher", required=True)
    b.add_argument("--teacher-label", default="this teacher")
    b.add_argument("--tag", required=True)
    b.add_argument("--pairs-per-script", type=int, default=4)
    b.add_argument("--controls", type=int, default=2, help="pairs of each control type")
    b.add_argument("--excerpts", type=int, default=2, help="reference excerpts shown per pair (0 for people who know the teacher)")
    b.add_argument("--seed", type=int, default=0)
    s = sub.add_parser("score")
    s.add_argument("--key", required=True)
    s.add_argument("--out")
    s.add_argument("answers", nargs="+")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a)
    elif not build(a):
        raise SystemExit(1)
