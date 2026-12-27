"""Corpus loading, cleaning and topic masking for style eval v2. Standard library only.

Masking (no POS tagger is installed, so this is the tagger-free variant of POSNoise / TextDistortion DV-SA):
every word on FUNCTION_WORDS is kept, lower-cased; every other word becomes `*` plus a coarse suffix class
(`*ing`, `*ed`, `*ly`, `*s`, `*`); digits and number words become `#`; ALL punctuation is dropped, because it
belongs to the captioner, not the speaker (see SENT_MARKS).
"""
import hashlib
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

V2 = Path(__file__).resolve().parent


def root():
    """Folder that holds data/ and runs/: LM_ROOT (set it when working from a git worktree), else this checkout."""
    return Path(os.environ["LM_ROOT"]) if os.getenv("LM_ROOT") else V2.parents[1]


def no_local_paths(x):
    """x with every absolute path made relative to the repo, or shortened if it lies elsewhere: results/ is public."""
    if isinstance(x, dict):
        return {no_local_paths(k): no_local_paths(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [no_local_paths(v) for v in x]
    if not isinstance(x, str):
        return x
    for base in (root().absolute(), root().resolve(), V2.parents[1]):
        x = x.replace(f"{base}/", "")
    x = x.replace(str(Path.home()), "~")
    if x.startswith("/"):  # a path outside the repo and the home folder: keep the last two parts
        x = "/".join(["<outside repo>", *Path(x).parts[1:][-2:]])
    return re.sub(r"/(?:Users|home|private)/[^\s\"']+", "<path>", x)


def save_json(path, obj):
    """The only way results are written: no local paths, and never a half-written file."""
    path = Path(path)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(no_local_paths(obj), indent=1))
    tmp.replace(path)


# ----------------------------------------------------------------------------- function-word whitelist
_FW = """
a an the this that these those some any no every each either neither both all another other others such same own
i me my mine myself you your yours yourself yourselves he him his himself she her hers herself it its itself
we us our ours ourselves they them their theirs themselves one ones oneself
who whom whose which what when where why how whoever whatever whichever whenever wherever however
somebody someone something somewhere anybody anyone anything anywhere nobody nothing nowhere everybody everyone
everything everywhere thing things stuff way ways kind kinds sort sorts lot lots bit bits couple
of in on at by for with about against between into through during before after above below to from up down out
off over under again further onto upon within without along across behind beyond near around among toward towards
per via than as like unlike despite except until till since while whereas though although because if unless
whether and or but nor so yet plus versus
am is are was were be been being do does did doing done have has had having will would shall should can could
may might must ought need needs dare used
get gets got gotten getting go goes went gone going come comes came coming take takes took taken taking
make makes made making give gives gave given giving put puts putting let lets letting say says said saying
see sees saw seen seeing look looks looked looking know knows knew known knowing think thinks thought thinking
want wants wanted wanting mean means meant meaning try tries tried trying keep keeps kept keeping
call calls called calling turn turns turned turning seem seems seemed find finds found start starts started
end ends ended happen happens happened work works worked use uses using show shows showed shown tell tells told
ask asks asked feel feels felt talk talks talked talking write writes wrote written writing
not never ever always often sometimes usually already still just only even also too very quite rather pretty
really actually basically essentially literally simply exactly certainly definitely probably maybe perhaps
almost nearly about roughly approximately enough much many more most less least few fewer little several
here there now then today again once twice first second third next last finally later soon ago before
well okay ok right alright sure yes yeah yep no nope oh ah um uh hmm huh hey hi hello welcome please thanks thank
instead otherwise therefore thus hence anyway anyways meanwhile moreover furthermore nevertheless nonetheless
indeed essentially specifically particularly especially generally typically obviously clearly apparently
back away together apart ahead forward else whole entire certain different similar
gonna wanna gotta kinda sorta lemme cause cuz won't ain't
good great nice cool bad big small long short new old same true real hard easy simple
"""
FUNCTION_WORDS = frozenset(_FW.split())
_NUMBER_WORDS = frozenset(
    "zero two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion "
    "half quarter tenth tenths hundredth percent".split())
_CLITICS = ("n't", "'s", "'re", "'ve", "'ll", "'d", "'m")

_TOKEN = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*|\d+(?:[.,:]\d+)*|[.?!]+")
_TAGS = re.compile(r"\[[^\]]{0,40}\]|\([^)]{0,3}\)|>>+|♪")
_MD = re.compile(r"^#+\s*|[*_`]", re.M)


def clean(text):
    """Strip markdown and caption tags, normalise quotes and whitespace. Words are untouched."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", _TAGS.sub(" ", _MD.sub("", text))).strip()


def words(text):
    """Lower-cased word tokens (letters and digits only), for verbatim-overlap checks."""
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", clean(text).lower())


def _mask_word(w):
    if w in FUNCTION_WORDS:
        return w
    if w in _NUMBER_WORDS:
        return "#"
    for c in _CLITICS:  # "it's" stays whole when the base is a function word; "pixel's" -> "*'s"
        if w.endswith(c) and len(w) > len(c):
            base = w[: -len(c)]
            return w if base in FUNCTION_WORDS or (c == "n't" and base + "n" in FUNCTION_WORDS) else _mask_word(base) + c
    if len(w) > 4 and w.endswith("ing"):
        return "*ing"
    if len(w) > 3 and w.endswith("ed"):
        return "*ed"
    if len(w) > 3 and w.endswith("ly"):
        return "*ly"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return "*s"
    return "*"


# Sentence marks are OFF by default. Every transcript started as auto-captions and was re-punctuated by a model, so
# sentence ends say more about that step than about the speaker. LM_V2_SENT_MARKS=1 keeps them.
SENT_MARKS = os.getenv("LM_V2_SENT_MARKS") == "1"
PSEUDO_SENTENCE = 20  # tokens per pseudo-sentence when there are no marks


def mask(text, marks=None):
    """Topic-masked token list. With marks on, sentence ends are '.' or '?' and a trailing '.' is added."""
    marks = SENT_MARKS if marks is None else marks
    out = []
    for tok in _TOKEN.findall(clean(text)):
        if tok[0] in ".?!":
            if marks and out and out[-1] not in ".?":
                out.append("?" if "?" in tok else ".")
        elif tok[0].isdigit():
            out.append("#")
        else:
            out.append(_mask_word(tok.lower()))
    if marks and out and out[-1] not in ".?":
        out.append(".")
    return out


def n_words(tokens):
    return sum(t not in ".?" for t in tokens)


def windows(tokens, n, stride=None, min_frac=1.0):
    """Windows of n WORDS (sentence marks ride along). A shorter tail is kept only if >= min_frac * n words."""
    idx = [i for i, t in enumerate(tokens) if t not in ".?"]
    stride, out, start = stride or n, [], 0
    while start < len(idx):
        take = idx[start:start + n]
        if len(take) < n * min_frac:
            break
        end = idx[start + n] if start + n < len(idx) else len(tokens)
        out.append(tokens[take[0]:end])
        if len(take) < n:
            break
        start += stride
    return out


def sentences(tokens):
    """Split at sentence marks; without marks, into fixed runs of PSEUDO_SENTENCE tokens."""
    if not any(t in ".?" for t in tokens):
        return [tokens[i:i + PSEUDO_SENTENCE] for i in range(0, len(tokens), PSEUDO_SENTENCE)]
    out, cur = [], []
    for t in tokens:
        cur.append(t)
        if t in ".?":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def raw_sentences(text):
    return [s for s in re.split(r"(?<=[.?!])\s+", clean(text)) if s]


def raw_window(text, n, rng):
    """About n words of raw text, starting at a random sentence start (for the LLM judge and the human kit)."""
    ss = raw_sentences(text)
    lens = [len(s.split()) for s in ss]
    starts = [i for i in range(len(ss)) if sum(lens[i:]) >= n] or [0]
    i, out, got = rng.choice(starts), [], 0
    while i < len(ss) and got < n:
        out.append(ss[i])
        got += lens[i]
        i += 1
    ws = " ".join(out).split()  # a transcript stretch with no sentence ends must not become a giant passage
    return " ".join(ws if len(ws) <= 1.25 * n else ws[:n])


# ----------------------------------------------------------------------------- corpus
class CorpusError(RuntimeError):
    pass


@contextmanager
def _frozen_allowed():
    """LM_ALLOW_FROZEN=1 for the enclosed loader call only; the previous environment comes back even on error."""
    old = os.environ.get("LM_ALLOW_FROZEN")
    os.environ["LM_ALLOW_FROZEN"] = "1"
    try:
        yield
    finally:
        if old is None:
            del os.environ["LM_ALLOW_FROZEN"]
        else:
            os.environ["LM_ALLOW_FROZEN"] = old


def _loader():
    """WS2's loader: the only way this eval reads transcripts. If it raises, the eval stops."""
    if str(root()) not in sys.path:
        sys.path.append(str(root()))
    from tools.corpus.load import load
    return load


def load_corpus():
    """Every transcript through tools/corpus/load.py. Returns (docs, info). Raises CorpusError if a manifest row
    did not come back or came back empty, so a missing frozen split can never pass silently."""
    manifest = root() / "data" / "manifest.json"
    raw = manifest.read_bytes()
    expected = {(e["teacher"], e["video_id"], e["split"]) for e in json.loads(raw)}
    load = _loader()
    with _frozen_allowed():
        entries = load(("train", "dev", "frozen", "distractor"))
    if manifest.read_bytes() != raw:
        raise CorpusError("data/manifest.json changed while it was being read; run again")
    docs = []
    for e in entries:
        text = clean(e["text"])
        tokens = mask(text)
        docs.append({**{k: x for k, x in e.items() if k != "text"}, "text": text, "tokens": tokens,
                     "words": n_words(tokens)})
    absent = expected - {(d["teacher"], d["video_id"], d["split"]) for d in docs if d["words"]}
    if absent:
        raise CorpusError(f"{len(absent)} of {len(expected)} manifest videos were not loaded or are empty, e.g. "
                          f"{sorted(absent)[:3]}")
    info = {"manifest": "data/manifest.json", "manifest_sha1": hashlib.sha1(raw).hexdigest(), "n_videos": len(docs),
            "provisional_fixture": False, "missing_files": [], "educators": {}}
    for d in docs:
        e = info["educators"].setdefault(d["teacher"], {"videos": 0, "words": 0, "splits": {}})
        e["videos"] += 1
        e["words"] += d["words"]
        e["splits"][d["split"]] = e["splits"].get(d["split"], 0) + 1
    return docs, info


def frozen_reference(docs, teacher, min_words=2000):
    """The teacher's frozen videos. Raises when there are too few words: scoring against anything else would
    compare a script with text its writer may have seen."""
    ref = [d for d in docs if d["teacher"] == teacher and d["split"] == "frozen"]
    if sum(d["words"] for d in ref) < min_words:
        raise CorpusError(f"{teacher}: {sum(d['words'] for d in ref)} frozen words, need {min_words}")
    return ref


def frozen_filter(docs):
    """ref_filter for Scorer: frozen videos only for every educator that has them, all videos for the others."""
    has = {d["teacher"] for d in docs if d["split"] == "frozen"}
    return lambda d: d["split"] == "frozen" or d["teacher"] not in has


MATHS = ("math", "calcul", "algebra", "probab", "statis", "equation", "number theory", "group theory")


def is_maths(d):
    return any(k in str(d.get("topic", "")).lower() for k in MATHS)


def load_script(path):
    """A generated lesson: .md prose or a *_beats.json list of {i, text}."""
    p = Path(path)
    if p.suffix == ".json":
        beats = json.loads(p.read_text())
        beats = beats.get("beats", beats) if isinstance(beats, dict) else beats
        return clean(" ".join(b["text"] for b in sorted(beats, key=lambda b: b.get("i", 0))))
    return clean(p.read_text())


def name_masker(extra=()):
    """Regex that hides who the teacher is, for the LLM judge and the human kit.

    Names come from teachers/<id>.json (`display_names_to_mask`) plus a built-in list for the first two teachers.
    """
    names = ["Grant Sanderson", "Grant", "3Blue1Brown", "3 ?blue ?1 ?brown", "Khan Academy", "Con Academy",
             "Sal Khan", "Sal", *[re.escape(x) for x in extra if x]]
    for f in sorted((root() / "teachers").glob("*.json")):
        try:
            names += [re.escape(x) for x in json.loads(f.read_text()).get("display_names_to_mask", []) if x]
        except (OSError, ValueError):
            pass
    rx = re.compile(r"\b(" + "|".join(sorted(set(names), key=len, reverse=True)) + r")\b", re.I)
    return lambda t: rx.sub("[name]", t)
