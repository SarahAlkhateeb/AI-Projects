"""LearnMorph v3 storyboard: a written script + a look -> scene spec -> narration -> MP4 and web lesson.

    .venv/bin/python learnmorph_storyboard_v3.py --run lesson2 --name lecturer --teacher lecturer --title "..." \\
        --script runs/exp_writer1/short/x.md --look runs/proto1/style_packs/measured-lecturer.json
    ... --name lecturer --reskin lecturer_paper --canvas runs/proto1/style_packs/paper-notebook.json   # same scenes, other colours

Stages (each: produce -> judge -> retry, max 3; state in runs/<run>/state/<name>/). A stage is redone only when its inputs changed:
  facts     a model that did not write the script lists factual errors; code applies the smallest edits (CHANGES.md)
  plan      scenes as sentence ranges, how each recurring thing looks, question stops, pictures needed
  pictures  one call per picture: pen strokes (drawn look) or a static SVG (prepared look); data only, validated here
  tts       remotion/scripts/tts.ts (audio first, so every later stage knows when each word is said)
  scenes    one call per scene: template props + events; judged by code, by the layout gate and by a vision model against the words
  consistency  one look at the whole lesson; scenes it faults go back to the scene stage
  final     full gate, web lesson, MP4, loudness, rates against the measured ones

A serious defect that survives every round fails the run (exit code 1, listed in gate_report.json and CHANGES.md) unless --allow-defects.
The model fills JSON props; all animation code stays in remotion/. "sketch" is the one prop added here: it places a
drawing from the pictures stage and is expanded into ordinary `path` marks before anything else sees the spec.
"""

import argparse
import ast
import base64
import colorsys
import contextlib
import fcntl
import hashlib
import http.client
import inspect
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
import uuid
import wave
import xml.etree.ElementTree as ET
from itertools import pairwise
from pathlib import Path

import runmeta

ROOT = Path(__file__).resolve().parent
REMOTION = ROOT / "remotion"
WRITER = os.getenv("LM_WRITER_MODEL", "claude-opus-5-6")
JUDGE = os.getenv("LM_JUDGE_MODEL", "claude-sonnet-5-6")
# USD per 1M tokens: input, output, 5-minute cache write, cache read
PRICES = {"claude-opus-5-6": (4.0, 20.0, 5.0, 0.20), "claude-sonnet-5-6": (2.0, 10.0, 2.5, 0.10)}
MAX_TOKENS = 24000
MAX_USD = float(os.getenv("LM_WS8_MAX_USD", "12"))  # per run folder, shared by every process working in it
MAX_TTS_USD = float(os.getenv("LM_WS8_MAX_TTS_USD", "2"))
TTS_USD_PER_CHAR = 0.08 / 1000
MAX_ROUNDS = 3
FPS = 30
SMALL_OK = int(os.getenv("LM_WS8_SMALL_OK", "1"))  # weight of small remarks accepted at the first try; 3 saves a round when money is short
MAX_STILL_S = 4.0  # longest stretch of speech with nothing drawn, moved or pointed at, for looks without a moving pen tip
LATE_S = 3.0  # how long after it is said a thing may still be missing from the screen
EARLY_S = 2.0  # how long before it is said a word may be written
READ_S = 0.5  # shortest time a word must stand there, from when it is said, to count as shown
WRITE_S = 2.0  # silence at a question so that a slow pen can finish writing it
SERIOUS = 4  # weight from which an issue must not be left in a finished lesson


# --------------------------------------------------------------------------- files
class Lesson:
    """One lesson: where it lives, whose measurements it follows, which look it wears."""

    def __init__(self, run, name, teacher, title, look, canvas=None, speed=1.0, ids=None):
        self.run, self.name, self.teacher, self.title, self.speed = run, name, teacher, title, speed
        self.root = ROOT / "runs" / run
        self.state, self.out = self.root / "state" / name, self.root / name
        self.state.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        self.prefix = ids or "s" + hashlib.sha256(name.encode()).hexdigest()[:3]  # scene ids and audio files are shared by a run
        # The scripts name their output folder and the page data after the look; a neutral key keeps the teacher id out of both.
        self.pack = "look-s" + hashlib.sha256(name.encode()).hexdigest()[:3]
        link = self.root / self.pack
        if not link.exists():
            link.symlink_to(self.out.name)
        self.look_path, self.look = look, jload(look)
        if canvas:
            self.look["canvas"] = jload(canvas)["canvas"]
        self.look["evidence"] = []  # source video ids stay out of the output
        self.example = Path(look).parents[1] / "scenes" / f"{Path(look).stem}.json"
        self.drawn = self.look["build"]["mode"] == "drawn_live"
        self.template = "draw_board" if self.drawn else "morph_object"
        b = self.look.get("behaviour") or {}
        self.pointer, self.hand, self.one_pen = bool(b.get("pointer")), (b.get("hand") or {}).get("px_per_s"), bool(b.get("pen"))
        self.build_s = b.get("element_build_s") or (2.4 if self.drawn else 1.0)
        self.target = targets(teacher)
        self.process = {}  # how this result was checked and what was left out; goes into gate_report.json and CHANGES.md
        self.trust, self.pace = "", False  # --trust-saved-judgements, --pace-checks
        self.can_pace = bool(self.hand and self.pointer and b.get("board") == "scroll")  # looks the renderer lets point, scroll and write a question on the board
        self.pace_target = pace_targets(teacher)

    def log(self, msg):
        line = f"{time.strftime('%H:%M:%S')} [{self.name}] {msg}"
        print(line, flush=True)
        with open(self.state / "log.txt", "a") as f:
            f.write(line + "\n")


def targets(teacher):
    """{rate: (median, low, high)} measured in the teacher's own videos."""
    p = jload(ROOT / "profiles" / teacher / "style_pack.json")
    ev = p["build"]["mode_evidence_measured"]
    src = {"new_elements_per_min": p["build"]["new_elements_per_min"], "element_build_s": p["build"]["element_build_s"], "morphs_per_min": ev["morphs_per_min"],
           "pen_switches_per_min": p["canvas"]["pen_switches_per_min"], "wpm": p["rhythm"]["wpm"]}
    return {k: (v["median"], *v["range"]) for k, v in src.items()}


# name in the gate's `pace.like_measure_look` -> (where the teacher's measured value is, how far that estimate may be off, from runs/proto1/README.md)
PACE_ROWS = {"build_time_fraction": (("build", "mode_evidence_measured", "build_time_fraction"), 0.04), "element_build_s_median": (("build", "element_build_s"), 0.6),
             "seconds_between_clears": (("build", "seconds_between_clears"), 0.3), "no_new_content_hold_p95_s": (("rhythm", "no_new_content_hold_p95_s"), 2.0)}


def pace_targets(teacher):
    """{name: (median, low, high)} of the drawing pace, as far as it was measured for this teacher."""
    p, out = jload(ROOT / "profiles" / teacher / "style_pack.json"), {}
    for k, (path, _) in PACE_ROWS.items():
        v = p
        for x in path:
            v = v.get(x, {})
        if v:
            out[k] = (v["median"], *v["range"])
    return out


def teacher_notes(teacher):
    """The numbered list 'What the renderer should do' from the measured notes: data, never written by hand here."""
    t = (ROOT / "profiles" / teacher / "renderer_pack.notes.md").read_text()
    t = t[t.index("## What the renderer should do"):]
    return "\n".join(re.findall(r"^\d+\. .+$", t[:t.index("\n## ", 5)], re.M))


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def jload(p):
    return json.loads(Path(p).read_text())


def jdump(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, p)




def stage(path, key, produce):
    """Resume: a finished stage is reused only while the inputs it was made from (`key`) are the same."""
    if Path(path).exists() and jload(path).get("inputs") == key:
        return jload(path)["result"]
    result = produce()
    jdump(path, {"inputs": key, "result": result})
    return result


def supersede(ls, why):
    """From the moment something is made or checked again, the finished files no longer belong to a verdict: they move to stale/ and the report says so. Looks made from the same scenes too."""
    twins = ls.state / "twins.json"
    for out in [ls.out, *(ls.root / n for n in (jload(twins) if twins.exists() else []))]:
        for f in [*out.glob("lesson*.mp4"), *out.glob("lesson*.html"), *out.glob("stats.json"), *out.glob("measured.json")]:
            (out / "stale").mkdir(exist_ok=True)
            os.replace(f, out / "stale" / f.name)
        rep, notes = out / "gate_report.json", out / "CHANGES.md"
        if rep.exists() and "superseded" not in jload(rep):
            jdump(rep, {**jload(rep), "pass": False, "superseded": {"why": why, "when": time.strftime("%Y-%m-%d %H:%M:%S")}})
            if notes.exists():
                notes.write_text(f"**Superseded: {why}. What follows is about the files in stale/.**\n\n{notes.read_text()}")
            ls.log(f"the finished files in {out.name}/ moved to stale/: {why}")


def anew(ls, why, produce):
    """`produce`, but the finished files are out of date from then on."""
    def run():
        supersede(ls, why)
        return produce()
    return run


# --------------------------------------------------------------------------- API and money
@contextlib.contextmanager
def ledger(run_root):
    """The run's money book, locked across processes: {"held": {call id: usd}, "tts_chars": n}."""
    root = Path(run_root)
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "spend.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        f = root / "spend.json"
        book = jload(f) if f.exists() else {"held": {}, "tts_chars": 0}
        yield book
        jdump(f, book)


def spent(run_root):
    f, usd = Path(run_root) / "usage.jsonl", 0.0
    for line in f.read_text().splitlines() if f.exists() else []:
        r = json.loads(line)
        usd += sum(p * (r.get(k) or 0) for p, k in zip(PRICES[r["model_requested"]], runmeta.TOKEN_KEYS, strict=True)) / 1e6
    return usd


def worst_case(payload, images):
    """The most this call can cost: every character a third of a token at the cache-write price, full-size images, all output tokens."""
    p = PRICES[payload["model"]]
    chars = len(json.dumps({**payload, "messages": [m if isinstance(m["content"], str) else {**m, "content": [c for c in m["content"] if c["type"] == "text"]} for m in payload["messages"]]}))
    return ((chars / 3 + 5000 * images) * p[2] + payload["max_tokens"] * p[1]) / 1e6


def hold(run_root, usd):
    """Set money aside before a call. A hold left by a killed process stays: that call may have been billed."""
    with ledger(run_root) as book:
        total = spent(run_root) + sum(book["held"].values())
        if total + usd > MAX_USD:
            raise SystemExit(f"spend cap ${MAX_USD}: ${total:.2f} spent or set aside, the next call could cost ${usd:.2f}")
        k = uuid.uuid4().hex[:12]
        book["held"][k] = usd
    return k


def load_key():
    if not os.getenv("ANTHROPIC_API_KEY") and (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ANTHROPIC_API_KEY":
                os.environ[k.strip()] = v.strip().strip("'\"")
    return runmeta.api_key()


class TryAgain(Exception):
    """One HTTP attempt failed in a way worth repeating. `billed`: the server may have done, and charged for, the work."""
    def __init__(self, why, billed):
        super().__init__(why)
        self.billed = billed


def post(payload):
    """One HTTP attempt."""
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(payload).encode(), headers={
        "x-api-key": load_key(), "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = f"HTTP {e.code}: {e.read().decode(errors='replace')[:400]}"
        if e.code in (408, 429, 500, 502, 503, 504, 529):
            raise TryAgain(msg, e.code in (408, 504)) from None
        raise RuntimeError(msg) from None
    except (OSError, ValueError, http.client.HTTPException) as e:  # timed out, cut off or unreadable
        raise TryAgain(f"{type(e).__name__}: {e}", True) from None


def paid_call(run_root, payload, images, send):
    """The reply, with every attempt on the books. A hold stays when the attempt may have been billed or its cost could not be written down."""
    usage = Path(run_root) / "usage.jsonl"
    for attempt in range(5):
        k = hold(run_root, worst_case(payload, images))
        try:
            data = send(payload)
        except (TryAgain, RuntimeError) as e:
            if not getattr(e, "billed", False):
                with ledger(run_root) as book:
                    book["held"].pop(k)
            if isinstance(e, RuntimeError) or attempt == 4:
                raise RuntimeError(str(e)) from None
            time.sleep(4 * 2 ** attempt)
            continue
        with ledger(run_root) as book:  # the real cost replaces the hold in one step
            size = usage.stat().st_size if usage.exists() else 0
            runmeta.record(payload["model"], data)
            written = usage.exists() and usage.stat().st_size > size
            if written:
                book["held"].pop(k)
        if not written:
            raise SystemExit(f"the cost of a call could not be written to {usage}; its hold stays and the run stops")
        return data


def ask(run_root, system, user, model=None, effort="medium", schema=None, images=(), send=None, max_tokens=MAX_TOKENS):
    """One reply, cached on disk by prompt hash. The system prompt is a cache breakpoint shared by all scenes of a lesson."""
    model, send = model or WRITER, send or post
    if model not in PRICES:
        raise SystemExit(f"no price known for {model}; add it to PRICES so the spend cap can hold")
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg" if str(p).endswith("jpg") else "image/png",
                                            "data": base64.b64encode(Path(p).read_bytes()).decode()}} for p in images]
    payload = {"model": model, "max_tokens": max_tokens,
               "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
               "messages": [{"role": "user", "content": [*content, {"type": "text", "text": user}]}],
               "output_config": {"effort": effort}}
    if schema:
        payload["output_config"]["format"] = {"type": "json_schema", "schema": schema}
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
    f = Path(run_root) / "cache" / f"{key}.json"
    if not f.exists():
        data = paid_call(run_root, payload, len(images), send)
        text = "".join(b["text"] for b in data["content"] if b["type"] == "text")
        if data["stop_reason"] != "end_turn" or not text.strip():
            raise RuntimeError(f"unusable reply from {model}: stop_reason={data['stop_reason']}")
        jdump(f, {"model": model, "usage": data["usage"], "text": text})
    return jload(f)["text"]


def parse_json(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return json.loads(t[t.index("{"): t.rindex("}") + 1])


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def arr(items):
    return {"type": "array", "items": items}


STR, INT = {"type": "string"}, {"type": "integer"}

# --------------------------------------------------------------------------- the renderer's own code, called through one helper
TOOL_TS = r"""
// Written by learnmorph_storyboard_v3.py. Reads the CURRENT schema, compiler and drawing kit in remotion/; changes nothing there.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
const R = process.cwd(); const imp = (p: string) => import(pathToFileURL(path.join(R, p)).href); const req = createRequire(path.join(R, "package.json"));
const [cmd, ...a] = process.argv.slice(2); const out = (v: unknown) => fs.writeFileSync(a[0], JSON.stringify(v));
async function main() {
  if (cmd === "schema") {
    const z = req("zod"); const S: any = await imp("src/v3/schema.ts");
    return out({ props: Object.fromEntries(Object.entries(S.TEMPLATE_PROPS).map(([k, v]) => [k, z.toJSONSchema(v, { io: "input" })])), actions: S.TEMPLATE_ACTIONS });
  }
  if (cmd === "raster") {
    const { openSession } = await imp("scripts/remotion.ts") as any; const s = await openSession(path.dirname(a[1]));
    for (const f of a.slice(2)) {
      const svg = fs.readFileSync(f, "utf8"); const m = svg.match(/viewBox="0 0 (\d+) (\d+)"/)!; const w = Number(m[1]), h = Number(m[2]);
      const props = { svg: svg.replace(/(<svg[^>]*>)/, `$1<rect width="${w}" height="${h}" fill="${a[1].split("#")[1] ? "#" + a[1].split("#")[1] : "#000000"}"/>`), width: w, height: h };
      await s.still(await s.comp("SvgStill", props), props, 0, f.replace(/\.svg$/, ".png").replace("/assets/img/", "/state/raster/"));
    }
    await s.close(); return out({ ok: true });
  }
  // timeline | pace <out> <run> <pack> <mode>
  const L: any = await imp("scripts/lib.ts"); const K: any = await imp("src/v3/kit.tsx"); const C: any = await imp("src/v3/compile.ts"); const P: any = req("@remotion/paths");
  const { compiled, issues } = L.compileRun(a[1], a[2], a[3]); if (!compiled) return out({ issues, scenes: [] });
  if (cmd === "pace") return out({ issues: [], ...(await imp("src/v3/pace.ts") as any).drawingPace(compiled) });
  const T: any = await imp("src/v3/timeline.ts");
  const kit = K.makeKit(compiled.pack, compiled.fps, false, undefined, compiled.drawings ?? {});
  const scenes = compiled.scenes.map((s: any) => {
    const chain = C.chainOf(compiled.scenes, s); const pen = s.template === "draw_board" || (s.template === "checkpoint" && s.props.continues) ? T.sceneTimeline(compiled, s, kit) : null;
    const marks = pen ? pen.marks : s.props.marks ?? []; const carried = pen ? pen.carried : C.carriedMarks(chain, s); const all = [...carried, ...marks];
    const geos = pen ? pen.geos : Object.fromEntries(all.map((m: any) => [m.id, K.markGeometry(m, kit)])); const tl = pen ? pen.tl : K.buildTimeline(marks, carried, s.events, s.duration, kit, geos);
    const box = (m: any) => {
      if (m.kind === "picture") return [m.x, m.y, m.x + m.w, m.y + m.h];
      if (m.kind === "text") { const w = kit.drawn ? K.strokeTextWidth(m.text, m.size) : m.text.length * m.size * 0.56; const x = m.anchor === "middle" ? m.x - w / 2 : m.anchor === "end" ? m.x - w : m.x; return [x, m.y - m.size * 0.8, x + w, m.y + m.size * 0.25]; }
      const b = geos[m.id].strokes.map((q: any) => P.getBoundingBox(q.d)); return [Math.min(...b.map((q: any) => q.x1)), Math.min(...b.map((q: any) => q.y1)), Math.max(...b.map((q: any) => q.x2)), Math.max(...b.map((q: any) => q.y2))];
    };
    const st = s.template === "morph_object" ? C.carriedState([...chain, s]) : null;
    return { id: s.id, template: s.template, from: s.from, duration: s.duration, cp: s.cp ? { pause: s.cp.pauseFrame, hold: s.cp.holdFrames, resume: s.cp.resumeFrame } : null,
      speech: [s.audio.segments[0].from, s.audio.segments.at(-1).from + s.audio.segments.at(-1).duration],
      marks: all.map((m: any) => ({ id: m.id, kind: m.kind, text: m.text, color: m.color, carried: carried.includes(m), ...(m.prepared ? { prepared: true } : {}), box: box(m).map(Math.round), len: Math.round(geos[m.id].total), start: tl[m.id]?.start ?? null, dur: tl[m.id]?.dur ?? null, erase: tl[m.id]?.erase ?? null })),
      events: s.events, build: kit.buildFrames ?? 24, known: st ? st.known : null, last: st?.last ?? null };
  });
  out({ issues: [], total: compiled.durationInFrames, stats: compiled.stats, scenes });
}
main().catch((e) => { console.error(e); process.exit(1); });
"""


def node(ls, script, *args, check=True, env=None):
    """Run one of remotion's scripts (or the helper) from remotion/. Never writes there."""
    # .venv is an x86_64 Python: without this, node inherits Rosetta and the headless browser never starts
    native = ["arch", "-arm64"] if sys.platform == "darwin" and os.uname().version.find("ARM64") >= 0 else []
    r = subprocess.run([*native, "npx", "tsx", str(script), *map(str, args)], cwd=REMOTION, capture_output=True, text=True, timeout=1800, env={**os.environ, **(env or {})})
    if check and r.returncode:
        raise RuntimeError(f"{Path(script).name} {' '.join(map(str, args))}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r


def tool(ls, cmd, *args):
    ts, out = ls.root / "_tools" / f"tool_{ls.prefix}.ts", ls.state / f"tool_{cmd}.json"
    ts.parent.mkdir(parents=True, exist_ok=True)
    if not ts.exists() or ts.read_text() != TOOL_TS:
        ts.write_text(TOOL_TS)
    node(ls, ts, cmd, out, *args)
    return jload(out)


# --------------------------------------------------------------------------- stage: facts
def read_script(path):
    """The narration and the model that wrote it. `.md`: the whole file is spoken; `.json` (writer_v3): the passages plus the fact list."""
    path = Path(path)
    side = path.with_suffix(".json")
    d = jload(side) if side.exists() else {}
    text = path.read_text() if path.suffix == ".md" else "\n\n".join(p["text"] for p in d["passages"])
    return {"text": text.strip(), "model": d.get("model"), "facts": (d.get("plan") or {}).get("facts", [])}


def sentences(text):
    """[(start, end)] of the sentences; joined with the gaps between them they are exactly the text."""
    ends = [m.end(1) for m in re.finditer(r"([.?!][\"”']?)(?=\s|$)", text)]
    out, a = [], 0
    for e in ends:
        s = a + len(text[a:e]) - len(text[a:e].lstrip())
        out.append((s, e))
        a = e
    return out


FACTS_SYSTEM = """You check a spoken lesson for errors before it is recorded. List only statements that are wrong, would
mislead a learner, or are invented figures. Do not list simplifications a careful teacher would accept, style, repetition or
missing detail. For each, give the exact sentence fragment as `quote` (copied character for character, occurring once) and
`replacement`: the smallest change to that fragment that makes it true and keeps the speaker's wording. An empty list is a good answer."""


def apply_edits(text, edits):
    done = []
    for e in edits:
        if text.count(e["quote"]) != 1 or not e["replacement"].strip():
            raise ValueError(f"edit does not match exactly once: {e['quote']!r}")
        text = text.replace(e["quote"], e["replacement"])
        done.append(e)
    return text, done


# Words that are only ever said twice in a row by accident. Not here: words doubled for effect or by grammar ("very, very", "had had", "two, two become four").
STUMBLES = ("a an the this these those it it's its i i'm you you're your we we're our they they're their he she his her and but or if in on at to of from with by for "
            "is are was were what what's which who how when where there there's here here's let's as").split()


def smooth_speech(text):
    """Drop a bare "uh"/"um" and collapse an immediately repeated word or two-word phrase inside a sentence. Returns (text, changes)."""
    done, unit = [], "|".join(map(re.escape, sorted(STUMBLES, key=len, reverse=True)))
    # that/so/you know are doubled with a comma only by accident, without one on purpose ("that that")
    rules = [(r"(?:(?<=[\w]),)?[ ]?\b(?:uh|um)\b,?(?=[ .?!,])", lambda m: ""),
             (rf"\b((?:{unit})(?: [\w']+)?),? \1\b(?!['-])", lambda m: m[1]),
             (r"\b((?:that|so)(?: [\w']+)?), \1\b(?!['-])", lambda m: m[1])]
    for pat, new in rules:
        while m := re.search(pat, text, re.I):
            a, b = max(0, m.start() - 20), m.end() + 20
            fixed = text[:m.start()] + new(m) + text[m.end():]
            if m.start() == 0 or re.search(r"(?:^|[.?!]\s+)$", text[:m.start()]):  # the sentence now starts here
                k = m.start() + len(fixed[m.start():]) - len(fixed[m.start():].lstrip())
                fixed = fixed[:m.start()] + fixed[k:k + 1].upper() + fixed[k + 1:]
            done.append({"before": text[a:b], "after": fixed[a:b - len(text) + len(fixed)]})
            text = fixed
    return text, done


def speakable(text):
    """Characters the voice cannot say -> plain ones. Returns (text, changes)."""
    table = {"—": ", ", "–": "-", "“": '"', "”": '"', "’": "'", "‘": "'", "…": "...", "\u00a0": " "}  # noqa: RUF001
    return "".join(table.get(c, c) for c in text), [{"before": k, "after": v} for k, v in table.items() if k in text]



def stage_facts(ls, script, notes):
    """Two separate questions, so that every edit is credited to whoever found it: the checker alone, then the supplied notes."""
    checker = WRITER if script["model"] != WRITER else JUDGE
    schema = obj(errors=arr(obj(quote=STR, problem=STR, replacement=STR)))
    base = f"The lesson's fact list:\n{json.dumps(script['facts'], indent=1)}\n\nThe narration:\n"
    edits, text = [], script["text"]
    found = json.loads(ask(ls.root, FACTS_SYSTEM, base + text, model=checker, schema=schema, effort="high"))["errors"]
    if len(found) > 3:
        raise SystemExit(f"{len(found)} factual errors found: this script needs rewriting, not patching: {[e['quote'] for e in found]}")
    text, done = apply_edits(text, found)
    edits += [{**e, "source": f"fact-check by {checker}"} for e in done]
    for note in notes:
        user = f"{base}{text}\n\nSomeone else raised this one point about the narration:\n{note['note']}\n\n" + (
            "It has been decided that this correction is made. Give the smallest edits that make it, reading naturally aloud, and change nothing else." if note.get("decided") else
            "Judge that point only. If the narration really contains an error it describes, give the smallest edits that settle it; if it is acceptable for this "
            "audience, or the text does not say it, give an empty list.")
        got = json.loads(ask(ls.root, FACTS_SYSTEM, user, model=checker, schema=schema, effort="high"))["errors"][:3]
        text, done = apply_edits(text, got)
        edits += [{**e, "source": f"note supplied by {note['source']}, {'worded' if note.get('decided') else 'judged'} by {checker}"} for e in done]
        if not got:
            ls.log(f"note from {note['source']} led to no edit")
    text, smoothed = smooth_speech(text)
    text, chars = speakable(text)
    return {"text": text, "edits": edits, "smoothed": smoothed, "characters": chars, "checker": checker}


# --------------------------------------------------------------------------- stage: plan
PLAN_SYSTEM = """You plan the pictures for a narrated lesson that people watch as a video or step through in a browser. The narration is
finished and must not change. You split it into scenes and decide what each one shows.

{look}

MEASURED IN THIS TEACHER'S OWN VIDEOS (follow it; it outranks your own taste)
{notes}

The narration is your brief. Where the speaker says what is being drawn or shown ("here is a row of ...", "over here on the side", "side by side"), plan
exactly that picture, with that number of things, those shapes and that placement. Do not add people, scenery or examples the words do not call for.

Rules
- `cast`: every thing that appears in more than one scene, once: `thing`, and `appearance`: its shape, relative size and colour role, precise enough that two
  people would draw it alike. Every scene and picture shows it that way.
- Scenes cover all sentences in order, none skipped or used twice. {n_lo} to {n_hi} scenes in all. A normal scene is 20 to 70 words.
- Exactly {n_cp} of them are `checkpoint` scenes: a stop where the learner predicts what comes next. A checkpoint is 1 or 2 sentences
  whose narration leads up to something the learner can work out from what was just shown, and then gives the answer.
  `resume_phrase` is copied from that narration (must occur in it once): the lesson stops just before it, so everything the voice says
  before it must NOT contain or imply the answer, and what follows gives the answer. 8 to 45 words come before it, 3 to 30 after:
  the question stays on screen while the answer is spoken. A checkpoint shows ONLY its question picture, the prompt and the options, so its `idea` describes
  just that picture. While the answer is spoken only the right option is ticked, nothing new is drawn: so a sentence that names new things or a process to be
  drawn step by step must stay a normal scene, and what the answer looks like can be shown in the scene after it.
  `prompt` (max 40 characters) asks about exactly that; 3 `options` of 1 to 3 words; prompt and options together at most 11 words.
  `why` is one short line for a learner who picks a wrong option. `prompt_anchor` and `options_anchor` are phrases from the narration before
  `resume_phrase` at which they appear (within the last third is best).
  Never make the first or last scene a checkpoint and never put two next to each other. The answer must not have been said or shown earlier.
- A good question has exactly one right answer that follows from what was shown; both wrong options are mistakes a real learner would make, parallel in form and
  length; every word in it has already been explained or is everyday language; no joke or filler option.
- `idea`: one or two concrete sentences: which objects are on screen, how they are arranged, what changes while the voice speaks. It must be
  understandable with the sound off, must agree with what is said, and everything concrete that the words name must be in it.
- `board`: scenes with the same number share one picture that keeps growing; a new number starts on an empty canvas. {boards}
- `placement`: where on the 16:9 canvas this scene's new things go, given what is already on that board. Fill the canvas: a scene alone on a board uses all of it.
- `pictures`: drawings of things that lines, circles and boxes cannot show. {n_pics} Each `shows` describes one isolated subject for an illustrator, in detail, with no
  words in it, and repeats the cast's appearance for anything in the cast. A picture with use "question" fills the tall panel beside a checkpoint question:
  it must set the question up without giving the answer away. Every checkpoint needs its own. Names are lower_snake_case.
  No real people, brands, logos or known characters."""

LOOKS = {
    True: """The look: a board and pens. Everything is drawn live, stroke by stroke, and stays up; nothing slides, morphs or fades. A few BIG, simple line
drawings with handwritten labels, built up while talking. One pen at a time: colour is decided by the pen in the hand, so describe things by shape, not colour.""",
    False: """The look: a dark canvas with clean prepared graphics. Objects appear already drawn and are then moved, split, merged, resized and
recoloured: one object carries the idea and changes shape, and it returns looking the same each time. Simple coloured shapes stand for things.
What can move, copy and change is a circle or a rounded box, large or small, in one of the colour roles below; it cannot be cut or bent, but it can carry one sign
from this set, which moves and copies with it: \u25b2 \u25a0 \u25cf \u25c6 \u2605 \u271a. Where the words give things different shapes or notches, that sign is the shape. A sign can also stand alone.""",
}
QUIZ_SYSTEM = """You check the plan of a narrated lesson before it is drawn. You get the narration, the measured habits of the teacher and the plan.
Report a problem only if it is real; an empty list is a good answer. Check
- each question: exactly one option is right given what was said before it; both wrong options are mistakes a real learner could make, not jokes or fillers;
  every term in the question and the options has been explained by then or is everyday language; the narration before the stop, the earlier scenes and the
  question picture do not give the answer away; the `resume_phrase` really gives the answer. Working the answer out from what is in the picture is the purpose of the
  question; it is given away only if it was said in so many words, or is marked or written in the picture
- each scene's idea: it shows what the words say (the number, order, place and state of things), leaves out nothing concrete that the words name, and adds
  nothing the words do not call for
- A question scene can only show its one picture, the question and the options; when the answer is spoken the right option is ticked. Do not ask for more there.
- the habits: nothing in the plan breaks a measured habit (for example people on screen where the teacher never shows any)
`scene` is the scene's number, `problem` says what is wrong, `fix` what to do, and `serious` whether a learner would be misled, or could not answer or could not
fail to answer the question. A wrong option that is merely less tempting is not serious."""
QUESTION_SYSTEM = """You repair one question of a narrated lesson. The narration is recorded and cannot change; you choose where it stops, what is asked and what the options are.
`resume_phrase`, `prompt_anchor` and `options_anchor` are copied from this scene's narration, each occurring in it once. The lesson stops just before `resume_phrase`: 6 or more
words come before it and 3 or more after, nothing said before it may give the answer away, and what follows must give it. Both anchors come before it.
`prompt` at most 40 characters, a complete question in everyday words; 3 options of 1 to 3 words, parallel in form, one right, two that a real learner might believe; together at
most 11 words. `why`: one short line for whoever picks that wrong option. Keep `picture` as it is. Plain letters and punctuation only."""


def plan_schema():
    cp = obj(prompt=STR, prompt_anchor=STR, options_anchor=STR, options=arr(obj(id=STR, text=STR, why=STR)), correct=STR, resume_phrase=STR, picture=STR)
    scene = obj(first=INT, last=INT, kind={"type": "string", "enum": ["scene", "checkpoint"]}, purpose=STR, idea=STR, board=INT, placement=STR,
                pictures=arr(STR), checkpoint={"anyOf": [cp, {"type": "null"}]})
    pic = obj(name=STR, shows=STR, use={"type": "string", "enum": ["board", "question"]}, shape={"type": "string", "enum": ["wide", "square", "tall"]})
    return obj(cast=arr(obj(thing=STR, appearance=STR)), scenes=arr(scene), pictures=arr(pic))


def words(s):
    return [w for w in s.split() if re.search(r"\w", w)]


def unwritable(text):
    """Characters the pen lettering has no glyph for (it would draw a question mark)."""
    glyphs = jload(REMOTION / "src/v3/strokeFont.json")["glyphs"]
    return [f"\"{text}\": the lettering cannot write {bad}" for bad in ["".join(sorted({c for c in text if c not in glyphs and c != " "}))] if bad]


def once(phrase, text, what):
    n = text.count(phrase) if phrase else 0
    return [] if n == 1 else [f"{what} \"{phrase}\" occurs {n} times in this scene's narration; copy a phrase that occurs exactly once, verbatim"]



def check_plan(plan, sents, text, n_cp, paced=False):
    issues, nxt = [], 1
    sc, pics = plan["scenes"], {p["name"]: p for p in plan["pictures"]}
    for i, s in enumerate(sc):
        w = f"scene {i + 1}"
        if s["first"] != nxt or s["last"] < s["first"] or s["last"] > len(sents):
            issues.append(f"{w}: sentences {s['first']}-{s['last']} do not follow on (expected to start at {nxt})")
            return issues
        nxt = s["last"] + 1
        nar = text[sents[s["first"] - 1][0]:sents[s["last"] - 1][1]]
        issues += [f"{w}: unknown picture {p}" for p in s["pictures"] if p not in pics]
        cp = s["checkpoint"]
        if (s["kind"] == "checkpoint") != bool(cp):
            issues.append(f"{w}: kind and checkpoint block disagree")
            continue
        if not cp:
            if not 12 <= len(words(nar)) <= 85:
                issues.append(f"{w}: {len(words(nar))} words; a normal scene has 20 to 70")
            continue
        if i in (0, len(sc) - 1) or sc[i - 1]["kind"] == "checkpoint":
            issues.append(f"{w}: a checkpoint cannot be first, last or next to another")
        bad = [x for k in ("prompt_anchor", "options_anchor", "resume_phrase") for x in once(cp[k], nar, f"{w} {k}")]
        issues += bad
        if bad:
            continue
        r = nar.index(cp["resume_phrase"])
        before = nar[:r]
        if not 6 <= len(words(before)) <= 48 or not 3 <= len(words(nar[r:])) <= 34:
            issues.append(f"{w}: {len(words(before))} words before the stop and {len(words(nar[r:]))} after; wanted 8-45 and 3-30")
        issues += [f"{w}: {k} must come before resume_phrase" for k in ("prompt_anchor", "options_anchor") if nar.index(cp[k]) >= r]
        right = [o for o in cp["options"] if o["id"] == cp["correct"]]
        if len(cp["options"]) != 3 or len(right) != 1:
            issues.append(f"{w}: needs 3 options, one of them correct")
        elif right[0]["text"].lower() in before.lower():
            issues.append(f"{w}: the answer is spoken before the stop")
        if len(cp["prompt"]) > 44 or any(len(o["text"]) > 24 or len(o["why"]) > 140 for o in cp["options"]):
            issues.append(f"{w}: prompt over 40, an option over 24 or a `why` over 140 characters")
        issues += [f"{w}: {x}" for t in [cp["prompt"], *[o["text"] for o in cp["options"]]] for x in unwritable(t)]
        n = sum(len(words(t)) for t in [cp["prompt"], *[o["text"] for o in cp["options"]]])
        if n > (QUESTION_WORDS if paced else 11):
            issues.append(f"{w}: prompt and options have {n} words; at most {QUESTION_WORDS if paced else 11}")
        if paced:
            if cp["picture"]:
                issues.append(f"{w}: the question is written on the board, so `picture` must be \"\"")
            need, room = sum(question_s(cp)), len(words(before)) / 2.75 + MAX_WRITE_S
            if need > room:
                issues.append(f"{w}: the pen needs {need:.0f} s to write this question but has {room:.0f} s before the stop; stop later or shorten it")
        elif pics.get(cp["picture"], {}).get("use") != "question":
            issues.append(f"{w}: its picture must be one with use \"question\"")
    if nxt != len(sents) + 1:
        issues.append(f"sentences {nxt}-{len(sents)} are not covered")
    n = sum(s["kind"] == "checkpoint" for s in sc)
    if n != n_cp:
        issues.append(f"{n} checkpoints; wanted {n_cp}")
    if any(not re.fullmatch(r"[a-z][a-z0-9_]*", p) for p in pics):
        issues.append("picture names must be lower_snake_case")
    return issues


def colour_name(hexa):
    h, _, s = colorsys.rgb_to_hls(*(int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    return "white or grey" if s < 0.15 else ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink")[sum(h * 360 >= x for x in (15, 42, 70, 165, 195, 255, 290))] if h * 360 < 345 else "red"


def plan_system(ls, text):
    minutes = len(words(text)) / 165
    n = round(minutes * 60 / (20 if ls.drawn else 16))
    n_cp = 2 if minutes < 4 else 3
    boards = ("The board scrolls to new space rather than being wiped: 2 or 3 neighbouring scenes share a number, with at most three big drawings side by side."
              if ls.drawn else "Usually 2 or 3 neighbouring scenes share a number, while the same object goes on changing.")
    pics = "At most 5 for the lesson besides the question pictures; reuse them, and keep each to a few bold lines." if ls.drawn else \
        "At most 3 for the lesson besides the question pictures: prefer the simple shapes, which can move and change."
    if ls.pace:
        boards = f"The whole lesson uses {boards_for(minutes * 60)} boards, each for a run of neighbouring scenes. A question always stays on the board of the scene before it."
        pics = "At most 5 for the lesson, all with use \"board\": people and props, which are put up ready-made. Questions have no picture."
    look = LOOKS[ls.drawn] + ("\nThe hand is slow: a simple drawing 500 px across takes 6 to 8 s, a short word 1 to 2 s, and the hand cannot run ahead of the voice. A scene has about "
                              "one second for every 2.7 words, so most scenes have time for one big drawing and its label, long ones for two." if ls.hand else "")
    if not ls.drawn:
        look += "\nColour roles: " + ", ".join(f"{c['role']} {c['hex']}" for c in ls.look["canvas"]["palette"] if c["role"] != "watch") + "."
        for w in [colour_name(c["hex"]) for c in ls.look["canvas"]["palette"] if c["role"] == "watch"]:
            look += (f" One more colour, {w}, is reserved: the renderer gives it for a moment to whatever is being pointed at. Never describe a thing as {w}; "
                     "say that it is pointed at.")
    return n_cp, PLAN_SYSTEM.format(look=look, notes=teacher_notes(ls.teacher), n_lo=n - 1, n_hi=n + 3, n_cp=n_cp, boards=boards, n_pics=pics) + (
        PACED_PLAN.format(words=QUESTION_WORDS) if ls.pace else "")


PACED_PLAN = """

THIS LESSON'S DRAWING PACE (where it differs from the rules above, this holds)
The teacher draws for about a sixth of the time and points at what is on the board for the rest. So
- A scene adds one or two simple things, each drawn in about 2 seconds, and otherwise points at what is there already. Say in `idea` what is drawn, and what is pointed at
  on which words. Plan the drawing of one scene so that the next scenes can go on pointing at it.
- Each scene gets a quarter of the screen, about 860 x 460 px, side by side in reading order; the board moves up when it is full. `placement` says how things sit in that quarter.
- People, animals and props are ready-made pictures that appear at once. Only what the explanation is about is drawn by hand.
- A question is handwritten on the board under what was drawn before, without a picture: `picture` is "", and `idea` says which things on the board it is about. What the learner needs to
  work it out must have been drawn by the scenes before. Prompt and options together have at most {words} words, and at least 15 words are spoken before the stop, so that there is time to write.
- The last scene ends on the thing the lesson is about, with the pen resting on it."""


def judge_plan(ls, plan, sents, text):
    sc = [{"scene": i + 1, "words": text[sents[s["first"] - 1][0]:sents[s["last"] - 1][1]], "idea": s["idea"], "checkpoint": s["checkpoint"]} for i, s in enumerate(plan["scenes"])]
    user = f"Measured habits:\n{teacher_notes(ls.teacher)}\n\nThe plan:\n{json.dumps({'cast': plan['cast'], 'pictures': plan['pictures'], 'scenes': sc}, indent=1)}"
    if ls.pace:
        user += "\n\nIn this lesson the questions have no picture: they are handwritten on the board under what was drawn before, so what is on the board counts as shown."
    got = json.loads(ask(ls.root, QUIZ_SYSTEM, user, model=JUDGE, schema=obj(problems=arr(obj(scene=INT, problem=STR, fix=STR, serious={"type": "boolean"}))), effort="high"))["problems"]
    return [p for p in got if 1 <= p["scene"] <= len(sc)]


def remark(p):
    return f"scene {p['scene']}: {p['problem']} Fix: {p['fix']}"


def mend_questions(ls, plan, seen, sents, text, n_cp):
    """A picture can still be put right when its scene is made; a question cannot, so faulty ones are rewritten one by one."""
    schema = plan_schema()["properties"]["scenes"]["items"]["properties"]["checkpoint"]["anyOf"][0]
    failed = {}
    for r in range(1, MAX_ROUNDS + 1):
        bad = sorted({p["scene"] for p in seen if plan["scenes"][p["scene"] - 1]["checkpoint"]})
        if not bad:
            break
        for n in bad:
            s = plan["scenes"][n - 1]
            before = text[:sents[s["first"] - 1][0]]
            user = (f"Said before this scene:\n{before}\n\nThis scene's narration:\n{text[sents[s['first'] - 1][0]:sents[s['last'] - 1][1]]}\n\nIts picture: {s['idea']}\n\nThe question now:\n"
                    f"{json.dumps(s['checkpoint'])}\n\nWhat is wrong with it:\n- " + "\n- ".join(remark(p) for p in seen if p["scene"] == n) + failed.get(n, "")
                    + (f"\n\nIn this lesson prompt and options have at most {QUESTION_WORDS} words together, `picture` stays \"\", and the pen needs time to write before the stop." if ls.pace else ""))
            got = json.loads(ask(ls.root, QUESTION_SYSTEM, user, schema=schema))
            new = {**s, "checkpoint": {**got, "picture": s["checkpoint"]["picture"]}}
            trial = {**plan, "scenes": [*plan["scenes"][:n - 1], new, *plan["scenes"][n:]]}
            issues = check_plan(trial, sents, text, n_cp, ls.pace)
            if issues:
                ls.log(f"question {n} round {r}: {issues[:3]}")
                failed[n] = f"\n\nYou already tried {json.dumps(got)}\nwhich breaks these rules:\n- " + "\n- ".join(issues)
            else:
                plan, failed[n] = trial, ""
        ideas = [p for p in seen if p["scene"] not in bad]
        seen = ideas + [p for p in judge_plan(ls, plan, sents, text) if plan["scenes"][p["scene"] - 1]["checkpoint"]]
        ls.log(f"questions round {r}: {[remark(p)[:200] for p in seen if p not in ideas]}")
        if not any(p["serious"] for p in seen if p not in ideas):
            break
    return plan, seen



def stage_plan(ls, text):
    sents = sentences(text)
    n_cp, system = plan_system(ls, text)
    user = "The narration, sentence by sentence:\n" + "\n".join(f"{i + 1}. {text[a:b]}" for i, (a, b) in enumerate(sents))
    note, good = "", None
    for r in range(1, MAX_ROUNDS + 1):
        plan = json.loads(ask(ls.root, system, user + note, schema=plan_schema()))
        issues = check_plan(plan, sents, text, n_cp, ls.pace)
        seen = [] if issues else judge_plan(ls, plan, sents, text)
        ls.log(f"plan round {r}: {len(plan['scenes'])} scenes, {len(issues)} rule issues {issues[:4]}, {len(seen)} from the judge")
        for x in seen:
            ls.log(f"    {'SERIOUS ' if x['serious'] else ''}{remark(x)[:260]}")
        if not issues and (good is None or len(seen) < len(good[1])):
            good = (plan, seen)
        if not issues and not any(p["serious"] and not plan["scenes"][p["scene"] - 1]["checkpoint"] for p in seen):
            break  # small remarks go along to the scene writer, faulty questions are mended below
        note = f"\n\nYour previous plan:\n{json.dumps(plan)}\nProblems to fix, keeping what was fine:\n- " + "\n- ".join(issues + [remark(p) for p in seen])
    if good is None:
        raise SystemExit(f"plan failed {MAX_ROUNDS} rounds: {issues}")
    plan, seen = mend_questions(ls, *good, sents, text, n_cp)
    for i, s in enumerate(plan["scenes"]):
        s["id"] = f"{ls.prefix}_{i + 1:02d}_{'stop' if s['checkpoint'] else 'scene'}"
        s["narration"] = text[sents[s["first"] - 1][0]:sents[s["last"] - 1][1]]
    return {**plan, "remarks": seen}  # those on pictures go to the scene writer; the picture judges see the result


# --------------------------------------------------------------------------- narration
def spec_of(ls, scenes):
    return {"title": ls.title, "style_pack": ls.pack, "scenes": scenes}


def tts_needed(ls, scenes):
    """Characters tts.ts will send: every scene whose stored audio was made from other words, at another speed or with the draft voice."""
    n = 0
    for s in scenes:
        f = ls.root / "assets" / "audio" / f"{s['id']}.json"
        m = jload(f) if f.exists() else {}
        if m.get("text") != s["narration"] or m.get("speed", 1.0) != ls.speed or m.get("voice_id") == DRAFT:
            n += len(s["narration"])
    return n


def stage_tts(ls, plan, draft=False):
    stub = [{"id": s["id"], "narration": s["narration"]} for s in plan["scenes"]]
    jdump(ls.root / "scenes" / f"_tts_{ls.prefix}.json", spec_of(ls, stub))
    why = "the voice of some scenes was made again"
    if draft:
        if any(tts_needed(ls, [s]) and not is_drafted(ls, s) for s in stub):
            supersede(ls, why)
        made = [s["id"] for s in stub if tts_needed(ls, [s]) and draft_audio(ls, s)]
        ls.log(f"DRAFT voice (macOS `say`) for {len(made)} scenes; run again without --draft-voice before anyone sees this")
        return
    with ledger(ls.root) as book:  # the lock is kept while recording: tts.ts keeps one counter per run
        n, before = tts_needed(ls, stub), book["tts_chars"]
        if (before + n) * TTS_USD_PER_CHAR > MAX_TTS_USD:
            raise SystemExit(f"voice cap ${MAX_TTS_USD}: {before} characters used, {n} more needed")
        book["tts_chars"] = before + n
        jdump(ls.root / "spend.json", book)  # written before the calls, so a crash cannot lose them
        try:
            r = node(ls, "scripts/tts.ts", "--run", ls.run, "--pack", f"_tts_{ls.prefix}", env={"LM_TTS_SPEED": str(ls.speed)})
        finally:
            book["tts_chars"] = before + n - tts_needed(ls, stub)  # a refused call costs nothing
            jdump(ls.root / "spend.json", book)
            if tts_needed(ls, stub) < n:  # not when every call was refused: then nothing has changed
                supersede(ls, why)
    ls.log(f"tts at speed {ls.speed}: " + r.stdout.strip().splitlines()[-1])


DRAFT = "draft-macos-say"


def is_drafted(ls, s, rate=155):
    f = ls.root / "assets" / "audio" / f"{s['id']}.json"
    return f.exists() and [audio(ls, s["id"]).get(k) for k in ("text", "voice_id", "model_id")] == [s["narration"], DRAFT, f"say {rate}"]


def draft_audio(ls, s, rate=155):
    """A stand-in narration for building the pictures while the real voice is not available: clause by clause, so its timings are known. Never for release."""
    d = ls.root / "assets" / "audio"
    d.mkdir(parents=True, exist_ok=True)
    text, starts, silences, t, parts = s["narration"], [], [], 0.0, []
    if is_drafted(ls, s, rate):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        for k, m in enumerate(re.finditer(r".+?(?:[,;:.?!]+(?=\s|$)|$)\s*", text, re.S)):
            clause = m.group()
            f = Path(tmp) / f"{k:03d}.wav"
            subprocess.run(["say", "-v", "Samantha", "-r", str(rate), "-o", str(f), "--data-format=LEI16@44100", clause.strip()], check=True)
            with wave.open(str(f)) as w:
                secs = w.getnframes() / w.getframerate()
            gap = 0.45 if clause.strip()[-1] in ".?!" else 0.12
            starts += [t + secs * i / len(clause) for i in range(len(clause))]
            silences.append([round(t + secs, 3), round(t + secs + gap, 3)])
            parts += [f"file '{f}'", f"file '{tmp}/gap{int(gap * 100)}.wav'"]
            t += secs + gap
        for gap in (45, 12):
            with wave.open(f"{tmp}/gap{gap}.wav", "wb") as w:
                w.setparams((1, 2, 44100, 0, "NONE", ""))
                w.writeframes(bytes(2 * int(441 * gap)))
        (Path(tmp) / "list.txt").write_text("\n".join(parts))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", f"{tmp}/list.txt", "-b:a", "128k", str(d / f"{s['id']}.mp3")], check=True)
    ends = [*starts[1:], silences[-1][0]]
    jdump(d / f"{s['id']}.json", {"text": text, "voice_id": DRAFT, "model_id": f"say {rate}", "speed": ls.speed, "character_cost": 0, "duration_s": round(t, 3), "silences": [x for x in silences if x[1] - x[0] > 0.2],
                                  "alignment": {"characters": list(text), "starts": starts, "ends": ends}})
    return True


def audio(ls, sid):
    return jload(ls.root / "assets" / "audio" / f"{sid}.json")


def timed_words(ls, sid):
    """'word@seconds' for every word of the scene, from the voice's own timestamps."""
    m = audio(ls, sid)
    return m["duration_s"], " ".join(f"{w.group()}@{m['alignment']['starts'][w.start()]:.1f}" for w in re.finditer(r"\S+", m["text"]))


# --------------------------------------------------------------------------- stage: what must be seen
SMALL = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 1)}
SMALL |= {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"dozen": 12, "thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}
FIXED = {"half": 0.5, "twice": 2, "thrice": 3, "\u00bd": 0.5, "\u00bc": 0.25, "\u00be": 0.75}


def number_at(toks, i, near):
    """(value, index after it) of the number that starts at token i, or None. `near(j)`: token j follows the one before it with only a space or a hyphen between."""
    def one(j):
        w = toks[j][0]
        return w[:-1] if w.endswith("s") and w[:-1] in SMALL | SCALES | {"hundred": 0} else w

    def big(j):
        return j < len(toks) and near(j) and (one(j) in SCALES or one(j) == "hundred")
    w, j, total, cur, room, below = one(i), i, 0, None, math.inf, math.inf
    if w in ("a", "an"):
        if not big(i + 1):
            return None
        cur, room, j = 1, 0, i + 1
    elif w in FIXED:
        k = i + 2 if i + 1 < len(toks) and near(i + 1) and toks[i + 1][0] == "a" else i + 1
        if w != "half" or not big(k):
            return FIXED[w], i + 1
        cur, room, j = 0.5, 0, k
    while j < len(toks) and (j == i or near(j)):
        w = one(j)
        if w[0].isdigit():
            if j != i:
                break
            cur, room = float(w.replace(",", "")), 0
        elif w in SMALL and SMALL[w] < room:
            cur, room = (cur or 0) + SMALL[w], 10 if SMALL[w] >= 20 else 0
        elif w == "hundred" and (cur is None or cur < 100):
            cur, room = (1 if cur is None else cur) * 100, 100
        elif w in SCALES and SCALES[w] < below:
            total, below = total + (1 if cur is None else cur) * SCALES[w], SCALES[w]
            cur, room, j = None, math.inf, j + 1
            if w == "dozen":
                break
            continue
        elif w == "and" and (room == 100 or (total and cur is None)) and j + 1 < len(toks) and near(j + 1) and one(j + 1) in SMALL and not big(j + 2):
            pass  # a hundred and five
        else:
            break
        j += 1
    return None if j == i else (total + (cur or 0), j)


def terms(text):
    """[(as compared, start, end, is a number)] of every word: lower case, and every number, spoken or written, as one figure ("sixty-five", "a million", "2.5 million")."""
    low = str(text).lower()
    toks = [(m.group(), m.start(), m.end()) for m in re.finditer(r"[a-z]+|\d[\d,.]*\d|\d|[\u00bc-\u00be]", low)]
    out, i = [], 0
    while i < len(toks):
        n = number_at(toks, i, lambda j: re.fullmatch(r"[\s\u2010\u2011-]+", low[toks[j - 1][2]:toks[j][1]]) is not None) if not re.search(r"\..*\.", toks[i][0]) else None
        if n:
            out.append((f"{n[0]:.6f}".rstrip("0").rstrip("."), toks[i][1], toks[n[1] - 1][2], True))
            i = n[1]
        else:
            out.append((*toks[i], False))
            i += 1
    return out


def numbers_in(text):
    """[(start, end, as spoken)] of every number that must be accounted for. A bare "one" is left out: it is nearly always "that one", not a count."""
    return [(a, b, text[a:b]) for _, a, b, n in terms(text) if n and text[a:b].lower() not in ("one", "ones")]


MUST_SYSTEM = """A narrated lesson is about to be drawn. For every ordinary scene you list what a viewer must see on screen when it is said. You get each scene's words,
the numbers found in them, and what the scene is planned to show.

For each scene give:
- an item for EVERY number listed (one item may cover several that belong together)
- an item for each of the 1 to 4 key things: what the scene is about, without which its picture would be unclear or about something else. Not asides.
In the first scene mark one item `subject`: the subject of the whole lesson as it is named there. It must be written.
Fields: `thing`: what it is. `words`: the piece of the narration that says it, copied verbatim, occurring once in the scene. `how`:
"written": the figure or word itself must be on screen; then `write` is exactly that, 1 to 3 words, as short as possible. Years and figures are written.
"drawn": a picture or a countable number of things shows it; a small count (2, then 4) may be drawn. `write` is "".
"skip": it need not be seen; `because` says why (it repeats what the picture already shows; it is only compared with). A skipped year or figure needs a real reason."""
MUST = obj(scenes=arr(obj(scene=INT, items=arr(obj(thing=STR, words=STR, how={"type": "string", "enum": ["written", "drawn", "skip"]}, write=STR, because=STR,
                                                   subject={"type": "boolean"})))))


def check_must(got, plan):
    by, issues = {s["scene"]: s["items"] for s in got["scenes"]}, []
    for i, s in enumerate(plan["scenes"], 1):
        if s["checkpoint"]:
            continue
        text, items = s["narration"], by.get(i, [])
        spans = []
        for it in items:
            if text.count(it["words"]) != 1 or not it["words"].strip():
                issues.append(f"scene {i}: `words` {it['words']!r} must occur exactly once")
                continue
            a = text.index(it["words"])
            spans.append((a, a + len(it["words"])))
            if it["how"] == "written" and not 1 <= len(it["write"].split()) <= 3:
                issues.append(f"scene {i}: {it['thing']!r} is to be written: `write` needs 1 to 3 words")
            if it["how"] == "skip" and not it["because"].strip():
                issues.append(f"scene {i}: {it['thing']!r} is skipped without a reason")
        issues += [f"scene {i}: no item covers the number {w!r}" for a, b, w in numbers_in(text) if not any(x <= a and b <= y for x, y in spans)]
        if i == 1 and not any(it["subject"] and it["how"] == "written" for it in items):
            issues.append("scene 1: the subject of the lesson must be an item and written")
        if not any(it["how"] != "skip" for it in items):
            issues.append(f"scene {i}: nothing must be seen")
    return issues


def stage_must(ls, plan):
    """{scene id: items}. Question scenes are left out: their slide shows only the question and its picture."""
    user = f"The lesson: {ls.title}\n" + "\n".join(f"\nScene {i}: {s['narration']}\nNumbers: {', '.join(w for _, _, w in numbers_in(s['narration'])) or 'none'}\nPlanned: {s['idea']}"
                                                  for i, s in enumerate(plan["scenes"], 1) if not s["checkpoint"])
    if ls.pace:
        room = lay_out(ls, plan, [timed_words(ls, s["id"])[0] for s in plan["scenes"]])
        user += ("\n\nThe pen is slow and mostly points at what is there already, and few words fit on the board. Words that may be written in each scene, all its items together: "
                 + ", ".join(f"scene {i}: {b['words']}" for i, (b, s) in enumerate(zip(room, plan["scenes"], strict=True), 1) if not s["checkpoint"])
                 + ". Write the figures and names that matter most, skip a number that is only repeated or is on the board from an earlier scene, and let the rest be drawn.")
    note = ""
    for _ in range(MAX_ROUNDS):
        raw = ask(ls.root, MUST_SYSTEM, user + note, schema=MUST, max_tokens=12000)
        got = json.loads(raw)
        issues = check_must(got, plan)
        if not issues:
            return {plan["scenes"][s["scene"] - 1]["id"]: s["items"] for s in got["scenes"] if not plan["scenes"][s["scene"] - 1]["checkpoint"]}
        ls.log(f"what must be seen: {issues[:5]}")
        note = again(raw, issues)
    raise SystemExit(f"no usable list of what must be seen after {MAX_ROUNDS} rounds: {issues[:3]}")


def said_at(ls, sid, words):
    m = audio(ls, sid)
    return m["alignment"]["starts"][m["text"].index(words)]


def must_text(ls, sid, items):
    if not items:
        return ""
    out = [f"- {'write ' + json.dumps(it['write']) if it['how'] == 'written' else 'show ' + it['thing']} (said at {said_at(ls, sid, it['words']):.1f} s)" for it in items if it["how"] != "skip"]
    return f"\n\nMust be on screen no later than {LATE_S:.0f} s after it is said (exact times are compared):\n" + "\n".join(out)


def plain(text):
    """For comparing what is written with what is said."""
    return " ".join(w for w, *_ in terms(text))


def in_sight(m):
    """On a long board, what has moved out of the picture is still there but cannot be seen."""
    return m["box"][3] > 0 and m["box"][1] < 1080


def shown_texts(sc, tl):
    """[(text, first second on the voice's clock, second it goes or None, new in this scene)] for every stretch in which words can be read, labels of parts included."""
    lead = tl["speech"][0] / FPS
    out = [(m["text"], (m["start"] or 0) / FPS - lead, None if m["erase"] is None else m["erase"] / FPS - lead, not m["carried"]) for m in tl["marks"] if m.get("text") and m["start"] is not None and in_sight(m)]
    states = {**{s["id"]: s for s in sc["props"].get("states", [])}, **(tl.get("known") or {})}  # `known`: every state of the object in full, earlier scenes included
    steps = [(-1e6, tl.get("start_state")), *sorted((e["frame"], e["target"]) for e in tl["events"] if e["action"] == "morph")]
    on = {}  # part -> (label, since frame)
    for f, name in steps:
        if name not in states:
            continue
        now = {k: str(p["label"]) for k, p in states[name].get("parts", {}).items() if p and p.get("label") and p.get("opacity", 1) > 0.3}
        for k in [k for k, (label, _) in on.items() if now.get(k) != label]:
            label, since = on.pop(k)
            out.append((label, since / FPS - lead, f / FPS - lead, since >= 0))
        for k, label in now.items():
            on.setdefault(k, (label, f))
    return out + [(label, since / FPS - lead, None, since >= 0) for label, since in on.values()]


def written_words(ls, sc, tl, items):
    """For each word that must be written: (item, word, second it is said, first second it is said anywhere in the scene, stretches in which it can be read).
    Word by word: "doses, boosters" may be two labels; each counts from when it is itself said, else from the end of the phrase."""
    texts = [(plain(t), a, gone, new) for t, a, gone, new in shown_texts(sc, tl)]
    starts, said_words = audio(ls, sc["id"])["alignment"]["starts"], terms(sc["narration"])
    for it in items:
        if it["how"] != "written":
            continue
        begin = sc["narration"].index(it["words"])
        spoken = terms(it["words"])
        for w in plain(it["write"]).split():
            own = [a for v, a, *_ in spoken if v == w]
            said = starts[begin + (own[0] if own else spoken[-1][1])]
            first = min([starts[a] for v, a, *_ in said_words if v == w] + [said])
            yield it, w, said, first, [(a, gone, new) for t, a, gone, new in texts if f" {w} " in f" {t} "]


def unwritten(ls, sc, tl, items):
    """Figures and words that must be readable when they are said, or at most LATE_S later, and are not. Compared with the compiled timeline, not with sampled frames."""
    worst = {}
    for it, _, said, _, at in written_words(ls, sc, tl, items):
        can_read = [a for a, gone, _ in at if gone is None or gone - max(a, said) >= READ_S]
        late = min(can_read) - said if can_read else math.inf
        if late > worst.get(id(it), (-math.inf,))[0]:
            worst[id(it)] = (late, said, it["write"], max((g for _, g, _ in at if g is not None), default=None))
    return [f"\"{what}\" is said at {said:.1f} s and must be written, but " + (f"was gone at {gone:.1f} s" if gone is not None else "never is") if late == math.inf else
            f"\"{what}\" is said at {said:.1f} s but written only at {said + late:.1f} s" for late, said, what, gone in worst.values() if late > LATE_S]


def early_texts(ls, sc, tl, items):
    """Words this scene writes more than EARLY_S before they are first said: they give away what is coming."""
    out = {}
    for it, _, said, first, at in written_words(ls, sc, tl, items):
        ok = [(a, new) for a, gone, new in at if gone is None or gone > said]
        if ok and all(new for _, new in ok) and first - min(a for a, _ in ok) > EARLY_S:
            a = min(a for a, _ in ok)
            out.setdefault(id(it), f"\"{it['write']}\" is written at {a:.1f} s but first said at {first:.1f} s; write it as it is said")
    return list(out.values())


# --------------------------------------------------------------------------- stage: pictures
BOX = {"wide": (1400, 900), "square": (1000, 1000), "tall": (700, 1000)}
QUESTION_BOX = (1000, 1083)
SVG_TAGS = {"svg", "g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon", "defs", "linearGradient", "radialGradient", "stop", "clipPath"}
NUM = r"-?\d+(?:\.\d+)?"


def check_svg(text, box=None):
    """Issues with a picture file: it must be static, self-contained, wordless and have a sane viewBox."""
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", text, re.I):
        return ["doctype, entity or stylesheet declarations are not allowed"]
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        return [f"does not parse as XML: {e}"]
    issues = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in SVG_TAGS:
            issues.append(f"<{tag}> is not allowed")
        for k, v in el.attrib.items():
            k = k.rsplit("}", 1)[-1].lower()
            if k in ("href", "src") or k.startswith("on"):
                issues.append(f"attribute {k} is not allowed")
            if re.search(r"url\(\s*['\"]?(?!#)|https?:|data:|javascript:", v, re.I):
                issues.append(f"external reference in {k}")
        if (el.text or "").strip():
            issues.append(f"text content in <{tag}>")
    vb = root.get("viewBox", "")
    m = re.fullmatch(r"0 0 (\d+) (\d+)", vb)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        issues.append("root is not <svg>")
    if not m or not all(100 <= int(x) <= 4000 for x in m.groups()):
        issues.append(f"viewBox \"{vb}\" must be \"0 0 W H\" with W and H from 100 to 4000")
    elif box and (int(m[1]), int(m[2])) != tuple(box):
        issues.append(f"viewBox must be 0 0 {box[0]} {box[1]}")
    return sorted(set(issues))


def check_strokes(sk, box):
    issues = []
    st = sk.get("strokes") or []
    if not 3 <= len(st) <= 40:
        issues.append(f"{len(st)} strokes; wanted 5 to 30")
    for i, s in enumerate(st):
        if set(s) != {"d", "color", "width"} or s["color"] not in ("ink", "cool", "warm", "accent", "support", "muted"):
            issues.append(f"stroke {i}: needs exactly d, color (a role) and width")
            continue
        if not re.fullmatch(rf"(?:\s*[MLCQZ](?:[\s,]*{NUM})*)+\s*", s["d"]) or not s["d"].lstrip().startswith("M"):
            issues.append(f"stroke {i}: only absolute M L C Q Z commands")
            continue
        for seg in re.finditer(rf"([MLCQZ])((?:[\s,]*{NUM})*)", s["d"]):
            n = len(re.findall(NUM, seg[2]))
            per = {"M": 2, "L": 2, "C": 6, "Q": 4, "Z": 0}[seg[1]]
            if (per == 0 and n) or (per and (n == 0 or n % per)):
                issues.append(f"stroke {i}: {seg[1]} has {n} numbers")
        xy = [float(x) for x in re.findall(NUM, s["d"])]
        if xy and (min(xy) < -5 or max(xy[0::2]) > box[0] + 5 or max(xy[1::2]) > box[1] + 5):
            issues.append(f"stroke {i}: leaves the {box[0]}x{box[1]} box")
    return issues


def strokes_svg(sk, box, colors):
    body = "".join(f'<path d="{s["d"]}" fill="none" stroke="{colors[s["color"]]}" stroke-width="{s["width"]}" stroke-linecap="round" stroke-linejoin="round"/>'
                   for s in sk["strokes"])
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{box[0]}" height="{box[1]}" viewBox="0 0 {box[0]} {box[1]}">{body}</svg>'


PIC_PEN = """You draw one subject as pen strokes for a teacher's board: a confident, simple line drawing that a viewer recognises at once.
Reply with JSON only: {{"strokes":[{{"d":"M 10 20 C ...","color":"ink","width":8}}, ...]}}
- Box {w} x {h}, origin top left. The subject fills it, 40 px clear of the edges. Coordinates are absolute; commands M L C Q Z only, always upper case.
- 4 to 16 strokes in the order a person would draw them: big outline first, then parts, then a few telling details. Outlines only; no filling, no
  hatching, no scribble. Lines meet where they should; nothing floats. Get the proportions right before the details.
- It is drawn live by a slow hand: all lines together at most {most} px long.
- Colours are pens, given as roles: ink (the main pen), cool, warm, accent, support, muted. One pen; a second only for the one thing being taught. Width 7 to 11.
- No letters, digits, words or symbols."""
PIC_SVG = """You make one illustration for a dark, clean explanatory animation: flat shapes, rounded, few details, recognised at once.
Reply with the SVG file only, starting with <svg and with xmlns, viewBox="0 0 {w} {h}", width="{w}" height="{h}".
- The canvas behind it is {bg} and must show through: no background rectangle, no frame, no glow over the whole picture. Nothing important may be darker than #3A4460.
- The subject fills the box, 40 px clear of the edges. Get the proportions right first, then add a few telling details; a lighter edge separates shapes.
- Palette: {palette}, plus lighter and darker versions of these.{watch}
- Allowed elements: svg g path circle ellipse rect line polyline polygon defs linearGradient radialGradient stop clipPath. No text, no style element, no filters,
  no href, no script, no animation. No letters, digits or symbols."""
PIC_JUDGE_SYSTEM = """You check illustrations for a lesson. First say what you see, as someone who has not been told. Then compare with the brief.
matches = a viewer would recognise the subject at once and nothing important is wrong, missing, detached or badly out of proportion (count things if the brief
gives a number). List only defects a viewer would notice."""
PIC_JUDGE = obj(seen=STR, matches={"type": "boolean"}, defects=arr(STR))


def pic_box(p):
    return QUESTION_BOX if p["use"] == "question" else BOX[p["shape"]]


def line_length(d):
    """Length in px of a path made of absolute M L C Q Z commands."""
    total, at, start = 0.0, (0.0, 0.0), (0.0, 0.0)
    for seg in re.finditer(rf"([MLCQZ])((?:[\s,]*{NUM})*)", d):
        v = [float(x) for x in re.findall(NUM, seg[2])]
        if seg[1] == "Z":
            total, at = total + math.dist(at, start), start
            continue
        size = {"M": 2, "L": 2, "C": 6, "Q": 4}[seg[1]]
        for i in range(0, len(v) - size + 1, size):
            p = [at, *zip(v[i:i + size:2], v[i + 1:i + size:2], strict=True)]
            if seg[1] == "M" and i == 0:
                start = p[-1]
            else:
                n = 1 if size == 2 else 12
                pts = [bezier(p, k / n) for k in range(n + 1)]
                total += sum(math.dist(a, b) for a, b in pairwise(pts))
            at = p[-1]
    return total


def bezier(p, t):
    while len(p) > 1:
        p = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in pairwise(p)]
    return p[0]


def pic_system(ls, box):
    colors = {c["role"]: c["hex"] for c in ls.look["canvas"]["palette"]}
    if ls.drawn:
        return PIC_PEN.format(w=box[0], h=box[1], most=8 * box[0])
    watch = f" {colors['watch']} is reserved and must not appear." if "watch" in colors else ""
    return PIC_SVG.format(w=box[0], h=box[1], bg=ls.look["canvas"]["background"], watch=watch, palette=", ".join(f"{r} {h}" for r, h in colors.items() if r != "watch"))


def stage_picture(ls, p, notes=()):
    """Draw, check, look at it, retry. A picture that never matched its brief is returned with `unresolved` and stops the run later."""
    box, system = pic_box(p), pic_system(ls, pic_box(p))
    colors = {c["role"]: c["hex"] for c in ls.look["canvas"]["palette"]}
    svg = ls.root / "assets" / "img" / f"{ls.prefix}_{p['name']}.svg"
    svg.parent.mkdir(parents=True, exist_ok=True)
    (ls.root / "state" / "raster").mkdir(parents=True, exist_ok=True)
    user = f"The subject: {p['shows']}" + "".join(f"\nA viewer said about an earlier version: {n}" for n in notes)
    note, best = "", None
    for r in range(1, MAX_ROUNDS + 1):
        raw, sk = ask(ls.root, system, user + note), {}
        try:
            if ls.drawn:
                sk = parse_json(raw)
                issues = check_strokes(sk, box)
                long = 0 if issues else sum(line_length(s["d"]) for s in sk["strokes"])
                if long > 9 * box[0]:
                    issues = [f"the lines are {long:.0f} px long in all; at most {8 * box[0]}. Fewer, simpler strokes"]
                text = "" if issues else strokes_svg(sk, box, colors)
            else:
                text, issues = raw[raw.index("<svg"):raw.rindex("</svg>") + 6], []
                if "watch" in colors and colors["watch"].lower() in text.lower():
                    issues = [f"{colors['watch']} is reserved and must not appear"]
            issues = issues or check_svg(text, box)
        except ValueError as e:
            issues, text = [f"unreadable reply: {e}"], ""
        if not issues:
            svg.write_text(text)
            tool(ls, "raster", f"{ls.root}/assets/{ls.look['canvas']['background']}", svg)
            png = ls.root / "state" / "raster" / f"{svg.stem}.png"
            v = json.loads(ask(ls.root, PIC_JUDGE_SYSTEM, f"The brief: {p['shows']}", model=JUDGE, schema=PIC_JUDGE, images=[png]))
            ls.log(f"picture {p['name']} round {r}: matches={v['matches']} saw: {v['seen'][:90]} {v['defects'][:2]}")
            score = (v["matches"], -len(v["defects"]))
            if best is None or score > best[0]:
                best = (score, text, sk, v)
            if v["matches"]:
                break
            issues = v["defects"] or [f"it looks like: {v['seen']}"]
        else:
            ls.log(f"picture {p['name']} round {r}: {issues[:3]}")
        note = f"\n\nYour previous drawing:\n{raw}\n\nProblems to fix (redraw freely):\n- " + "\n- ".join(issues)
    if best is None:
        raise SystemExit(f"picture {p['name']} failed {MAX_ROUNDS} rounds")
    svg.write_text(best[1])
    v = best[3]
    long = sum(line_length(s["d"]) for s in best[2].get("strokes") or []) / box[0]
    return {"name": p["name"], "key": svg.stem, "box": box, "use": p["use"], "shows": p["shows"], "strokes": best[2].get("strokes"), "px_per_width": round(long, 2), "judge": v,
            "unresolved": [] if v["matches"] else v["defects"] or [f"it looks like: {v['seen']}"]}


# --------------------------------------------------------------------------- stage: scenes
def mirror_svg(text):
    """The same picture facing the other way, so that a thing with a direction can point at its target from either side."""
    w = re.search(r'viewBox="0 0 (\d+) ', text)[1]
    a, b = text.index(">", text.index("<svg")) + 1, text.rindex("</svg>")
    return f'{text[:a]}<g transform="translate({w} 0) scale(-1 1)">{text[a:b]}</g></svg>'


def expand_sketches(marks, events, sketches):
    """{"kind":"sketch",id,name,x,y,w} -> one `path` mark per run of same-coloured strokes; events that name it follow."""
    out, parts = [], {}
    for m in marks:
        if m.get("kind") != "sketch":
            out.append(m)
            continue
        if set(m) - {"flip"} != {"id", "kind", "name", "x", "y", "w"}:
            raise ValueError(f"sketch {m.get('id')}: needs exactly id, kind, name, x, y, w and optionally flip")
        if m["name"] not in sketches:
            raise ValueError(f"sketch {m['id']}: no drawing called {m['name']}")
        sk = sketches[m["name"]]
        k = m["w"] / sk["box"][0]
        runs = []
        x0, kx = (m["x"] + m["w"], -k) if m.get("flip") else (m["x"], k)
        for s in sk["strokes"]:
            i = iter(range(10 ** 6))
            d = re.sub(NUM, lambda n, i=i, m=m, k=k, x0=x0, kx=kx: f"{float(n.group()) * kx + x0 if next(i) % 2 == 0 else float(n.group()) * k + m['y']:.1f}", s["d"])
            if runs and runs[-1]["color"] == s["color"]:
                runs[-1]["d"] += " " + d
            else:
                runs.append({"color": s["color"], "d": d})
        parts[m["id"]] = [f"{m['id']}_{j + 1}" for j in range(len(runs))]
        out += [{"id": f"{m['id']}_{j + 1}", "kind": "path", "d": r["d"], "color": r["color"], "width": 6} for j, r in enumerate(runs)]
    ev = [{**e, "target": t} for e in events for t in parts.get(e.get("target"), [e.get("target")])[:1 if e.get("action") == "point" else None]]
    for m in out:
        if m.get("on"):
            m["on"] = [t for o in m["on"] for t in parts.get(o, [o])]
    return out, ev, parts


def split_opening(marks, events, px=250):
    """The first drawing of a bare board becomes two marks where its line has run about `px`: same line, but a slow pen soon has more than one mark on screen."""
    first = next((e["target"] for e in events if e.get("action") == "draw"), None)
    k = next((k for k, m in enumerate(marks) if m.get("id") == first and m.get("kind") == "path"), None)
    if k is None or re.search(r"[^MLCQZ\d\s,.\-]", marks[k]["d"]):
        return marks, events
    segs = [(m[1], [float(x) for x in re.findall(NUM, m[2])]) for m in re.finditer(rf"([MLCQZ])((?:[\s,]*{NUM})*)", marks[k]["d"])]
    size = {"M": 2, "L": 2, "C": 6, "Q": 4}
    steps = [(c, v[i:i + size[c]]) for c, v in segs if c != "Z" for i in range(0, len(v), size[c])] if all(c != "Z" for c, _ in segs) else None
    if steps is None:  # closed shapes: write the closing line out
        steps, start = [], None
        for c, v in segs:
            if c == "Z":
                steps.append(("L", start))
                continue
            steps += [(c, v[i:i + size[c]]) for i in range(0, len(v), size[c])]
            start = v[:2] if c == "M" else start

    def text(part):
        return " ".join(f"{c} {' '.join(f'{x:g}' for x in v)}" for c, v in part)
    for n in range(2, len(steps)):
        if line_length(text(steps[:n])) >= px:
            head, rest = steps[:n], steps[n:]
            if rest[0][0] != "M":
                rest = [("M", head[-1][1][-2:]), *rest]
            m = marks[k]
            two = [{**m, "id": f"{first}_a", "d": text(head)}, {**m, "id": f"{first}_b", "d": text(rest)}]
            ids = [x["id"] for x in two]
            marks = [*marks[:k], *two, *marks[k + 1:]]
            marks = [{**q, "on": [z for o in q["on"] for z in (ids if o == first else [o])]} if q.get("on") else q for q in marks]
            return marks, [{**e, "target": z} for e in events for z in (ids[:1 if e.get("action") == "point" else None] if e.get("target") == first else [e.get("target")])]
    return marks, events


def expand(ls, rep, sketches):
    """The model's marks and events as the renderer gets them."""
    marks, events, _ = expand_sketches(rep["props"].get("marks", []), rep["events"], sketches)
    return split_opening(marks, events) if ls.hand and not rep["props"].get("continues") else (marks, events)


def unknown_props(value, schema, root=None, path="props"):
    """Every key the template's own JSON schema does not define. Runs before the gate, so nothing is silently dropped."""
    root = root or schema
    while "$ref" in schema:
        schema = root["$defs"][schema["$ref"].rsplit("/", 1)[-1]]
    alts = schema.get("oneOf") or schema.get("anyOf")
    if alts:
        kind = value.get("kind") if isinstance(value, dict) else None
        if kind is not None:
            alts = [a for a in alts if a.get("properties", {}).get("kind", {}).get("const") == kind]
            if not alts:
                return [f"{path}: unknown kind \"{kind}\""]
        return min((unknown_props(value, a, root, path) for a in alts), key=len)
    out = []
    if isinstance(value, dict) and "properties" in schema:
        out += [f"{path}.{k}: unknown prop" for k in value if k not in schema["properties"]]
        out += [f"{path}: missing \"{k}\"" for k in schema.get("required", []) if k not in value and "default" not in schema["properties"].get(k, {})]
        for k, v in value.items():
            if k in schema["properties"]:
                out += unknown_props(v, schema["properties"][k], root, f"{path}.{k}")
    elif isinstance(value, dict) and isinstance(schema.get("additionalProperties"), dict):
        for k, v in value.items():
            out += unknown_props(v, schema["additionalProperties"], root, f"{path}.{k}")
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            out += unknown_props(v, schema["items"], root, f"{path}[{i}]")
    return out


def check_anchors(events, narration, actions):
    issues = []
    for i, e in enumerate(events):
        extra = {"for_s", "how"} if e.get("action") == "point" and "point" in actions else set()
        if set(e) - extra != {"anchor_phrase", "action", "target"}:
            issues.append(f"event {i}: needs exactly anchor_phrase, action, target" + (" and, only for point, for_s and how" if "point" in actions else ""))
            continue
        if not isinstance(e.get("for_s", 2), int | float) or not 0.5 <= e.get("for_s", 2) <= 20:
            issues.append(f"event {i}: for_s must be a number of seconds from 0.5 to 20")
        if e.get("how", "trace") not in ("trace", "hold"):
            issues.append(f"event {i}: how must be \"trace\" or \"hold\"")
        issues += once(e["anchor_phrase"], narration, f"event {i} ({e['action']} {e['target']}) anchor_phrase")
        if e["action"] not in actions:
            issues.append(f"event {i}: action \"{e['action']}\" is not one of {list(actions)}")
    return issues


def offered(ls, sch):
    """The actions the model may use. The schema lists `point` for every drawn look, but the gate refuses it where there is no pointer; it belongs to the paced way of drawing."""
    return [a for a in sch["actions"][ls.template] if a != "point" or (ls.pace and ls.pointer)]


def merge(spans, gap):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def moves_of(sc):
    """Morph events of one timeline scene: (frame, adds something new, changes something already there)."""
    known, prev, out = sc.get("known") or {}, sc.get("start_state"), []
    for e in sorted((e for e in sc["events"] if e["action"] == "morph"), key=lambda e: e["frame"]):
        a, b = known.get(prev) if prev else None, known.get(e["target"])
        if not b:
            continue
        a = a or {"parts": {}, "links": {}}
        new = any(k not in a[g] for g in ("parts", "links") for k in b[g])
        moved = any(a[g][k] != b[g].get(k) for g in ("parts", "links") for k in a[g]) or any(p.get("from") or p.get("joins") for p in b["parts"].values())
        out.append((e["frame"], new, moved and bool(a["parts"])))
        prev = e["target"]
    return out


def flowing(sc):
    """Spans in which dots run along a link: the screen is alive without anything new."""
    known, at, prev, out = sc.get("known") or {}, 0, sc.get("start_state"), []
    for e in [*sorted((e for e in sc["events"] if e["action"] == "morph"), key=lambda e: e["frame"]), {"frame": sc.get("duration", 0), "target": None}]:
        if any(k["speed"] > 0 and k["opacity"] > 0.1 for k in (known.get(prev) or {}).get("links", {}).values()):
            out.append((at, e["frame"]))
        at, prev = e["frame"], e["target"]
    return out


def activity(sc):
    """Build spans and all visible-change spans of one scene, in frames."""
    build = [(m["start"], m["start"] + m["dur"]) for m in sc["marks"] if m["start"] is not None and m["start"] >= 0]
    mv = moves_of(sc)
    dur = sc.get("build") or 24
    build += [(f, f + dur) for f, new, _ in mv if new]
    other = [(f, f + dur) for f, _, _ in mv] + flowing(sc)
    length = {"emphasize": 20, "erase": 9, "swing": 8, "show": 45}
    other += [(e["frame"], e["frame"] + length[e["action"]]) for e in sc["events"] if e["action"] in length]
    other += [(e["frame"], e["frame"] + e.get("for_s", 2) * FPS) for e in sc["events"] if e["action"] == "point"]
    return build, build + other


def still_gaps(sc):
    """Stretches of speech longer than the limit in which nothing on screen changes: [(from_s, to_s)]."""
    a, b = sc["speech"]
    if sc["cp"]:
        b = sc["cp"]["pause"]  # after the stop the answer is marked and the voice is short
    spans, t, out = merge(activity(sc)[1], 0), a, []
    for s, e in [*spans, [b, b]]:
        if min(s, b) - t > MAX_STILL_S * FPS:
            out.append((round((t - a) / FPS, 1), round((min(s, b) - a) / FPS, 1)))
        t = max(t, e)
    return out



def runs_by_anchor(sc):
    """New drawn things of a scene: marks called for on the same frame, as one box and one line length."""
    out = {}
    for m in sc["marks"]:
        if not m["carried"] and m["start"] is not None and m["kind"] != "text" and not m["id"].startswith("ring_"):
            F = next((e["frame"] for e in sc["events"] if e["action"] == "draw" and e["target"] == m["id"]), m["start"])
            b = out.setdefault(F, list(m["box"]))
            out[F] = [min(b[0], m["box"][0]), min(b[1], m["box"][1]), max(b[2], m["box"][2]), max(b[3], m["box"][3])]
    return out


def scene_checks(ls, sc, want):
    """Numbers a layout gate cannot see: rate of new things and moves, pen time, size and use of the board."""
    out, secs = [], sc["duration"] / FPS
    if not ls.pointer:
        out += [f"nothing changes on screen from {a} s to {b} s while the voice goes on; emphasize what is being said, or let one move happen later"
                for a, b in still_gaps(sc)]
    build = activity({**sc, "marks": [m for m in sc["marks"] if not m["id"].startswith("ring_")]})[0]
    n = len(merge(build, 0.6 * FPS))
    if n < want[0]:
        out.append(f"only {n} new things appear; this scene needs {want[0]} to {want[2]}")
    if n > want[2]:
        out.append(f"{n} separate moments of new things; this teacher would have about {want[1]} here, at most {want[2]}. Join things on one anchor or drop some")
    drawn = [m for m in sc["marks"] if not m["carried"] and m["kind"] != "text"]
    if not drawn and not (sc.get("known") and any(e["action"] == "morph" for e in sc["events"])):
        out.append("the scene adds only words; draw something")
    if ls.drawn:
        big = [b for b in runs_by_anchor(sc).values() if max(b[2] - b[0], b[3] - b[1]) >= 300]
        if not big:
            out.append("the scene adds only small strokes; its main drawing should be at least 300 px across, better 500")
        live = [m["box"] for m in sc["marks"] if m["erase"] is None and not m["id"].startswith("ring_")]
        if live and secs > 12 and not ls.pace:  # paced scenes get a quarter of the screen each
            w, h = max(b[2] for b in live) - min(b[0] for b in live), max(b[3] for b in live) - min(b[1] for b in live)
            if w * h < 0.35 * 1920 * 1080:
                out.append(f"at the end the drawing covers a field of only {w}x{h} px of the 1920x1080 board; make it bigger or spread it out")
        if ls.hand:
            long = sum(m["len"] for m in sc["marks"] if not m["carried"] and not m.get("prepared") and m["start"] is not None and m["start"] >= 0)
            most = ls.hand * secs * 0.75
            if long > most:
                out.append(f"{long:.0f} px of line to draw in {secs:.0f} s; this teacher would draw about {ls.hand * secs * 0.4:.0f}, at most {most:.0f}. Draw fewer or simpler things")
            things = {re.sub(r"(_\d+)?(_[ab])?$", "", m["id"]) for m in sc["marks"] if not m["carried"] and not m["id"].startswith("ring_")}
            if len(things) > 2 + secs / 4:
                out.append(f"{len(things)} separate drawings and words in {secs:.0f} s; at most {2 + secs / 4:.0f}. Keep the few that matter, make them large, and point at them")
    else:
        moves = sum(m for _, _, m in moves_of(sc))
        if secs > 12 and not any(e["action"] == "morph" for e in sc["events"]):
            out.append("nothing moves or changes shape; use at least one morph")
        most = max(2, math.ceil(secs * ls.target["morphs_per_min"][2] / 60))
        if moves > most:
            out.append(f"{moves} separate moves or changes of existing things; at most {most} here. Combine them or use emphasize")
    for m in sc["marks"]:
        x0, y0, x1, y1 = m["box"]
        if not m["carried"] and (x0 < 20 or y0 < 20 or x1 > 1900 or y1 > 1060):
            out.append(f"{m['id']} [{x0},{y0},{x1},{y1}] leaves the canvas (keep to 60-1860 x 60-1020)")
    return out


def late_strokes(sc):
    """Things a slow pen begins more than LATE_S after the words that call for them, because too much hangs on the phrases before."""
    called = {e["target"]: e["frame"] for e in sc["events"] if e["action"] == "draw"}
    late = {}
    for m in sc["marks"]:  # a prepared drawing in several colours is one thing: what counts is when its first line starts
        if m["id"] in called and m["start"] is not None:
            i = re.sub(r"(_\d+)?(_[ab])?$", "", m["id"])
            late[i] = min(late.get(i, math.inf), (m["start"] - called[m["id"]]) / FPS)
    return [f"the pen starts {i} {s:.1f} s after its phrase: too much is called for just before. Hang fewer things on one phrase or drop some" for i, s in late.items() if s > LATE_S]


SCENE_SYSTEM = """You turn one scene of a narrated lesson into JSON for a fixed renderer. You choose what appears, where and on which spoken word. You
never write code. The narration is recorded already and cannot change.

THE LOOK
{look}

MEASURED IN THIS TEACHER'S OWN VIDEOS (follow it; it outranks your own taste)
{notes}

HOW EACH RECURRING THING LOOKS, the whole lesson through
{cast}

REPLY with one JSON object and nothing else:
{{"visual_idea": "...", "props": {{...}}, "events": [{{"anchor_phrase": "...", "action": "...", "target": "..."}}]}}
Template: `{template}`. Actions: {actions}.

THE EXACT PROP TYPES (strict: any key not listed here is an error)
{schema}

HOW IT BEHAVES
- Canvas 1920 x 1080, origin top left. Keep everything inside x 60-1860, y 60-1020. For text, y is the baseline.
- Every mark needs exactly one `draw` event. An `anchor_phrase` is copied verbatim from this scene's narration and must occur in it exactly once
  (lengthen it if the words repeat). The event fires when its FIRST word is spoken: choose the phrase where the thing is named.
- `emphasize` points at something already there; `erase` removes a mark.
{behaviour}

RULES A CHECKER ENFORCES
- The picture agrees with the words at every moment: right number, order, direction and state of things. What the words name is on screen within {late:.0f} s of being
  said; nothing shows up more than {late:.0f} s before it is mentioned. If the words say something stays, it is not changed or replaced.
- At most 10 words on screen at once, counting what is still there from before; 2 to 6 is typical. A label names the thing next to it in 1 to 3 words
  and makes sense to someone who joins now. No sentences, no labels without a thing. A number the voice dwells on is written when it is said.
- Words may not overlap other words, lines or shapes unless the label lists them in `on` and fits inside. Allow 60 px of air around words.
  Text is about {char} x size wide per character. Text size {tsize}.
- Something must appear within the first 0.5 s of a scene that starts on an empty canvas: anchor it to the very first words.
- The last new thing should be anchored at least 2 s before the narration ends.
- Things sit where they would be in the real world: parts inside or attached to what they belong to, at a believable size; instruments touch what they act on and
  do not cross anything else; whatever has a direction points at its target. Never cover the detail being talked about.

COMPOSITION
- Make it big: the main thing is 400-800 px tall and the picture as a whole uses the canvas. Tiny things in a corner fail, and so do many little scenes side by side.
- A lone line, a row of words or an empty box is not a scene.

A FINISHED SCENE FROM ANOTHER LESSON (format, not content or density)
{example}"""

BEHAVIOUR = {
    True: """- Marks are drawn by a pen, one after another, at about {px} px of line a second, so 1000 px of line take {per1000:.0f} s. The pen may lag the voice by 2 s, no more.
  This scene's lines, words included, may be at most about {px} x its seconds long. A letter costs about 2.5 x its size in line.
- A "thing" is a drawing with its label. Parts of one drawing may be anchored one after another, on the words that name them, as long as the pen goes straight on;
  that still counts as one thing. This teacher draws only a small part of the time: a few large, simple drawings, then pointing at them while talking. So aim for about
  {calm} px of line for every 10 s of speech, words included; use at most one drawing or word for every 4 s, and leave detail out.
- {pen}
- `continues`: "<scene id>" keeps everything on that board. Use it exactly when told to. Carried marks keep their ids; you may emphasize or erase them.
- When a scene starts on an empty canvas, a checker wants more than one lone mark on it after 1 s: open with a prepared drawing, or a `path` in absolute M L C Q Z commands, or
  with two marks on the first words of which the first is less than {start} px of line. Not with a word or a straight line.
- Prepared drawings: {{"id": "x1", "kind": "sketch", "name": "<drawing>", "x": 200, "y": 150, "w": 400}} places a drawing with its top left corner at x, y,
  scaled to width w (its height follows from its box). It is drawn stroke by stroke. It takes a draw event and can be emphasized or erased by its id, and a
  label may list it in `on`. "flip": true mirrors it left to right. "sketch" is an extra mark kind; use no other keys on it. Do not redraw by hand what a prepared drawing shows.
- `path` takes any SVG path, `ellipse` and `rect` simple shapes: use them for simple things. Several copies of a small shape can be one `path` with several M parts.
- `picture` marks and `hinge` are not used in this look.""",
    False: """- The object is a set of `parts` (rounded boxes centred on x, y; r = w/2 makes a circle, r = 0 a square) and `links` (paths with dots flowing along them). A `morph` event
  moves to a named state in {build} s. A state may `extends` an earlier one and list only what changes; null removes a part. A part with `from` splits out of
  a parent that is gone in this state; `joins` melts parts together. Parts that keep their id glide, resize and recolour. This is the main tool: things divide,
  travel (same id, new x, y), gather, one of many changes colour while the others dim (opacity).
- One state can change many parts at once: a whole field of parts appears in one morph. That counts as one new thing.
- A part can carry a short `label` that travels with it. The label may be a single geometric sign (\u25b2 \u25a0 \u25cf \u25c6 \u2605 \u271a) to show which kind the part is; it is
  drawn in the ink colour. Give it label_size about half the part's width. A sign on its own is a part with fill 0 and stroke 0.
- Fill 0.2-0.35 with a stroke for big things, fill 1 and stroke 0 for small dots.
- `continues`: "<scene id>" starts in that scene's final state. Use it exactly when told to. States and pictures carry over, with the labels whose `on`
  names the picture; all other marks (free text, arrows, lines) are gone when the next scene starts, so draw them again if they are still needed.
- Pictures: a mark {{"id": "x1", "kind": "picture", "image": "<image key>", "x": .., "y": .., "w": .., "h": ..}}; keep the ratio of its box. "<image key>_flip" is the same
  picture mirrored left to right. Pictures lie under everything, do not move and cannot be emphasized; parts travel over them. A label on or beside a picture
  lists it in `on` only if it sits inside it.
- `marks` ease in: text, arrows, braces, circles, lines. {watch}
- Never more than {still:.0f} s of speech without some change. A link with flowing dots counts as change; so does `emphasize`. Do not invent new things to fill time.""",
}


PACED_SCENE = """

THIS LESSON'S DRAWING PACE (where it differs from anything above, this holds; all of it is checked)
- The teacher draws little and points a lot. You get the phrases on which something may be drawn, with the seconds of pen for each; on every other phrase the pen points at what is
  already on the board. Silence of the pen is right: never fill it with more drawing.
- Pointing: {"anchor_phrase": "...", "action": "point", "target": "<id of a mark that is on the board by then>", "for_s": 2.5, "how": "trace"}. "trace" runs along the thing, "hold" stays on
  one spot; for_s is 0.5 to 20. It makes no new ink. Point at the thing the words are about, also at things from earlier scenes. No stretch of more than 4 s without drawing or pointing.
- Your new marks stay inside the part of the screen given below, words included; the rest is taken or kept free. It is about 860 x 460 px: one main drawing of 300 to 440 px and its label.
  The rule about filling the whole canvas does not hold here.
- People, animals and props are ready-made pictures: a mark {"id": "x1", "kind": "picture", "image": "<image key>", "x": .., "y": .., "w": .., "h": ..} that keeps the ratio of its box, has its
  own `draw` event, and has its id in `props.prepared`: ["x1"]. It appears at once and costs no pen time. A `sketch` is drawn line by line and costs its full time.
- Leave out `scroll`: the program moves the board. Boxes of what is on the board are given as they are after the move.
- `rest_at`, beside `props` and `events`: the id of the mark the pen rests on when the scene ends. Optional; the last scene of the lesson needs it, on the thing the lesson is about."""


def behaviour_text(ls):
    if ls.drawn:
        px = ls.hand or 1300
        pen = ("One pen colour at a time, chosen by the renderer, which changes pens about once a minute: `color` is ignored, so never let the meaning depend on colour." if ls.one_pen
               else "Mostly the ink pen; a second colour only for the one thing being taught.")
        pen += (" Between strokes the pen tip keeps moving by itself over what is being talked about; use 1 to 3 `emphasize` a scene to send it back to a thing. Now and then the "
                "renderer adds a ring or an underline there.") if ls.pointer else f" Never more than {MAX_STILL_S:.0f} s of speech without an event: `emphasize` what is being said."
        return BEHAVIOUR[True].format(px=px, per1000=1000 / px, pen=pen, calm=round(px * 4, -2), start=round(px * 0.85, -1))
    watch = any(c["role"] == "watch" for c in ls.look["canvas"]["palette"])
    return BEHAVIOUR[False].format(build=ls.build_s, still=MAX_STILL_S, watch="The colour role `watch` is reserved: `emphasize` turns its target to it, and nothing may be painted with it."
                                   if watch else "`accent` only for the one thing to watch.")


def wanted(ls, seconds):
    """(fewest, typical, most) new things for a scene of this length, from the teacher's measured median and range."""
    mid, lo, hi = ls.target["new_elements_per_min"]
    a = max(1, math.floor(seconds * lo / 60))
    return a, max(a, round(seconds * mid / 60)), max(a + 1, math.ceil(seconds * hi / 60))


def schema_text(template, paced=False):
    src = (REMOTION / "src/v3/schema.ts").read_text()
    a = src.index("// ---------- marks")
    b = src.index("export const DrawBoardProps")
    chunk = src[a:b]
    if template == "morph_object":
        c = src.index("/** A part of the persistent object")
        chunk += src[c:src.index("export type MorphObjectProps")]
    else:
        board = src[b:src.index("export type DrawBoardProps")]
        if not paced:  # the props of the long board are for looks that draw at the teacher's pace; the text is then what it was before they existed
            board = re.sub(r"\n(?:  /\*\*(?:[^*]|\*(?!/))*\*/\n)?  (?:scroll|prepared): [^\n]*", "", board).replace("\n  marks:", " marks:")
        chunk += board
    return chunk


def cast_text(plan):
    return "\n".join(f"- {c['thing']}: {c['appearance']}" for c in plan["cast"]) or "- nothing recurs"


def scene_system(ls, sch, plan):
    ex = jload(ls.example)["scenes"] if ls.example.exists() else []
    ex = next(({k: s[k] for k in ("visual_idea", "props", "narration", "events")} for s in ex if s["template"] == ls.template and len(s["events"]) > 5), "(none)")
    return SCENE_SYSTEM.format(
        look=LOOKS[ls.drawn], notes=teacher_notes(ls.teacher), cast=cast_text(plan), template=ls.template, actions=", ".join(offered(ls, sch)),
        schema=schema_text(ls.template, ls.pace), behaviour=behaviour_text(ls), late=LATE_S, char="0.5" if ls.drawn else "0.56",
        tsize="60 to 90" if ls.drawn else "46 to 80", example=json.dumps(ex)) + (PACED_SCENE if ls.pace else "")


def phrase_at(text, starts, t):
    """The shortest unique phrase whose first word is the last one spoken by second t."""
    ws = [w for w in re.finditer(r"\S+", text)]
    i = max([k for k, w in enumerate(ws) if starts[w.start()] <= t] or [0])
    for j in range(i + 1, len(ws)):
        if j - i >= 2 and text.count(text[ws[i].start():ws[j].end()]) == 1:
            return text[ws[i].start():ws[j].end()]
    return text[ws[i].start():]



def checkpoint_scene(ls, s, side):
    """The question template takes words only, so the plan already holds everything it needs. Question and options are pulled
    forward if waiting for the planned words would leave the picture alone on screen for too long."""
    c, first = dict(s["checkpoint"]), " ".join(s["narration"].split()[:3])
    al, text, last = audio(ls, s["id"])["alignment"]["starts"], s["narration"], 0.0
    room = MAX_STILL_S + 1 if not ls.drawn else 12.0  # a pen needs time to draw the picture first
    for k in ("prompt_anchor", "options_anchor"):
        if al[text.index(c[k])] - last > room:
            c[k] = phrase_at(text, al, last + room)
        last = al[text.index(c[k])]
    return {"id": s["id"], "purpose": s["purpose"], "visual_idea": s["idea"], "template": "checkpoint",
            "props": {"prompt": c["prompt"], "image": f"{ls.prefix}_{c['picture']}", "image_side": side}, "narration": s["narration"],
            "events": [{"anchor_phrase": first, "action": "show", "target": "image"},
                       {"anchor_phrase": c["prompt_anchor"], "action": "show", "target": "prompt"},
                       {"anchor_phrase": c["options_anchor"], "action": "show", "target": "options"}],
            "checkpoint": {"kind": "predict", "options": [{"id": o["id"], "text": o["text"], **({} if o["id"] == c["correct"] else {"why": o["why"]})} for o in c["options"]],
                           "correct": c["correct"], "resume_phrase": c["resume_phrase"], "think_s": 3.5, **({"write_s": WRITE_S} if ls.hand else {})}}


def question_s(cp):
    """Seconds the pen needs for a question on the board: (prompt, options), from what the compiler gives for a hand of 600 px a second: a little over 0.2 s
    a letter of the prompt, 0.12 s a letter of an option, and a ring for each option."""
    return 0.23 * len(cp["prompt"].replace(" ", "")), sum(0.12 * len(o["text"].replace(" ", "")) + 0.25 for o in cp["options"])


def board_question(ls, s):
    """The question written on the board of the scene before it. It starts early enough to be finished when the lesson stops."""
    sc = checkpoint_scene(ls, s, "left")
    text, al, c, spot = s["narration"], audio(ls, s["id"])["alignment"]["starts"], sc["checkpoint"], s["spot"]
    prompt, options = question_s(s["checkpoint"])
    stop = al[text.index(c["resume_phrase"])]
    planned = {k: al[text.index(s["checkpoint"][f"{k}_anchor"])] for k in ("prompt", "options")}
    wait = min(MAX_WRITE_S, max(WRITE_S, math.ceil(2 * (prompt + options + 0.5 - (stop - planned["prompt"]))) / 2))
    at = {"options": max(0.0, min(planned["options"], stop + wait - options - 0.5))}
    at["prompt"] = max(0.0, min(planned["prompt"], at["options"] - prompt))
    phrase = {k: s["checkpoint"][f"{k}_anchor"] if at[k] == planned[k] else phrase_at(text, al, at[k]) for k in at}
    begin = {k: al[text.index(p)] for k, p in phrase.items()}  # on a word, so a little earlier than asked: no more silence than is needed
    c["write_s"] = min(wait, max(WRITE_S, math.ceil(2 * (max(begin["prompt"] + prompt, begin["options"]) + options + 0.5 - stop)) / 2))
    return {**sc, "props": {"continues": s["continues"], **({"scroll": spot["scroll"]} if spot["scroll"] else {}), "prompt": sc["props"]["prompt"], "at": spot["at"], "width": 860},
            "events": [{"anchor_phrase": phrase[k], "action": "show", "target": k} for k in ("prompt", "options")]}


def question_scene(ls, s, side):
    return board_question(ls, s) if ls.pace else checkpoint_scene(ls, s, side)


def check_question(ls, done):
    """A question on the board is made by the program, so it is only compiled and put through the layout gate. Returns (timeline, faults)."""
    work = f"_work_{ls.prefix}"
    jdump(ls.root / "scenes" / f"{work}.json", spec_of(ls, [*chain_of(done, done[-1]), done[-1]]))
    tl = tool(ls, "timeline", ls.run, work, "video")
    if tl["issues"]:
        return None, tl["issues"]
    node(ls, "scripts/gate.ts", "--run", ls.run, "--pack", work, "--mode", "video", "--length", "0-9999", check=False)
    return with_start(tl["scenes"])[-1], [t for _, t in gate_issues(jload(ls.root / work / "gate_report.json")["exports"][0]["failures"], done[-1]["id"])]


def chain_of(scenes, sc):
    by, out, cur = {s["id"]: s for s in scenes}, [], sc
    while cur["props"].get("continues") in by:
        cur = by[cur["props"]["continues"]]
        out.insert(0, cur)
    return out



JUDGE_SYSTEM = """You watch a narrated lesson for the first time and check one scene's picture against its words. You get frames in time order, each with its time and
the words spoken up to then in this scene.

First fill `named`. If there is a checklist, give every item on it, with its number as `n`; then add, with n 0, any other concrete thing without which the picture could
not be understood or would be about something else (not abstractions, asides, background, or things only mentioned in passing or compared with: a teacher draws a few
things and just says the rest). For each: `said_s`, when it is said; `cue`, the number of the cue in the list of cues that brings it on screen, 0 if it was there from
the start, -1 if the frames never show it (something standing for it counts as showing it); `right`, whether what is shown fits what is said about it at that moment.

Then list `defects`, only what a viewer would really notice:
- a picture that contradicts the words: wrong number, order, direction, place or thing; something said to stay or to be the same that is changed or replaced;
  something said to be separate that touches, or to fit that does not
- something shown well before the words mention it, giving it away
- parts, instruments or places where they could not be in the real world: outside what they belong to, wrong size, pointing or passing the wrong way
- a label that makes no sense where it is, or names the wrong thing; marks or shapes that cannot be recognised; things that collide, are cut off or cover each other
- a scene that is effectively one line, an empty box or just words
Things from earlier scenes may still be on the board: that is intended. The style (plain canvas, simple drawings) is intended. Something pulsing, coloured for
emphasis, half drawn or in motion in one frame is intended, and so is a small pen tip. {look}
Do not ask for more detail or polish. `serious` = it would mislead or confuse a learner. `fix` says what to change in the picture. An empty list is a good answer."""
JUDGE_SCHEMA = obj(named=arr(obj(n=INT, thing=STR, said_s={"type": "number"}, cue=INT, right={"type": "boolean"})),
                   defects=arr(obj(what=STR, fix=STR, serious={"type": "boolean"})))


def look_text(ls):
    return ("In this look the teacher now and then changes pens, so the colour of a line means nothing: never report colours." if ls.one_pen
            else "In this look colour carries meaning.") + f" Measured habits of this teacher, all intended:\n{teacher_notes(ls.teacher)}\n"


def peek(ls, pack, shots):
    """Half-size frames of (scene id, fraction) pairs."""
    d = ls.state / "peek"
    r = node(ls, "scripts/render.ts", "--run", ls.run, "--pack", pack, "--peek", ",".join(f"{i}@{f}" for i, f in shots), "--out", d, check=False)
    pics = [d / f"{pack}_{i}_{f}.jpg" for i, f in shots]
    if r.returncode or not all(p.exists() for p in pics):
        raise RuntimeError(f"frames do not render: {r.stderr[-300:]}")
    return pics


def cue_list(sc, tl):
    """[(second on the voice's clock, description)] of everything that comes on screen, moves or is pointed at, with its exact time."""
    lead, marks, states = tl["speech"][0] / FPS, {m["id"]: m for m in tl["marks"]}, {s["id"]: s for s in sc["props"].get("states", [])}
    out = []
    for e in tl["events"]:
        m = marks.get(e["target"], {})
        f = m["start"] if e["action"] == "draw" and m.get("start") is not None else e["frame"]
        parts = {k: p for k, p in states.get(e["target"], {}).get("parts", {}).items() if p}
        what = json.dumps(m["text"], ensure_ascii=False) if m.get("text") else m.get("kind", "") if e["action"] != "morph" else f"{len(parts)} parts: {', '.join(list(parts)[:6])}"
        out.append((f / FPS - lead, f"{e['action']} {e['target']} {what}".strip()))
    return out


def late_things(named, cues, must=()):
    """What the words name but the screen lacks. `cues`: seconds of each cue; `must`: [(number, thing, second it is said)] that have to be answered for."""
    out, seen, said = [], {n["n"] for n in named}, {k: s for k, _, s in must}
    out += [f"\"{thing}\" is said at {s:.1f} s and must be seen, but the viewer did not report it" for k, thing, s in must if k not in seen]
    for n in named:
        s = said.get(n["n"], n["said_s"])
        if not 0 <= n["cue"] <= len(cues):
            out.append(f"the words name \"{n['thing']}\" at {s:.1f} s but it never appears")
        elif n["cue"] and cues[n["cue"] - 1] - s > LATE_S:
            out.append(f"\"{n['thing']}\" is said at {s:.1f} s but comes on screen only at {cues[n['cue'] - 1]:.1f} s")
        elif not n["right"]:
            out.append(f"what is shown for \"{n['thing']}\" does not fit what is said about it at {s:.1f} s")
    return out


def judge_scene(ls, sc, tl, work, meant="", items=()):
    secs = tl["duration"] / FPS
    n = min(10, max(5, round(secs / 2)))
    fr = [round((k + 0.6) / n, 3) for k in range(n - 1)] + [0.985]
    pics = peek(ls, work, [(sc["id"], f) for f in fr])
    al, lead = audio(ls, sc["id"])["alignment"]["starts"], tl["speech"][0] / FPS
    user = "\n".join(f"Frame {i + 1}, {f * secs - lead:.1f} s: \"...{sc['narration'][:sum(t + lead <= f * secs for t in al)][-200:]}\"" for i, f in enumerate(fr))
    user += f"\n\nThe whole scene, each word with the second it starts:\n{timed_words(ls, sc['id'])[1]}"
    cues = cue_list(sc, tl)
    user += "\n\nCues (number, second, what happens):\n" + "\n".join(f"{i}. {t:.1f} {what}" for i, (t, what) in enumerate(cues, 1))
    must = [(k, it["thing"], said_at(ls, sc["id"], it["words"])) for k, it in enumerate([it for it in items if it["how"] == "drawn"], 1)]
    if must:
        user += "\n\nChecklist:\n" + "\n".join(f"{k}. {thing} (said at {s:.1f} s)" for k, thing, s in must)
    user += meant
    v = json.loads(ask(ls.root, JUDGE_SYSTEM.format(look=look_text(ls)), user, model=JUDGE, schema=JUDGE_SCHEMA, images=pics, max_tokens=4000))
    return [(SERIOUS, f"a viewer noticed: {t}") for t in late_things(v["named"], [t for t, _ in cues], must)] + [
        (SERIOUS if d["serious"] else 1, f"a viewer noticed: {d['what']} Fix: {d['fix']}") for d in v["defects"]]


SIGN = re.compile(r'"[^\w"]"')


def gate_issues(failures, sid):
    """The layout gate's failures for one scene, the same fault on many things or frames told once."""
    by = {}
    for f in failures:
        if f["scene"] in (sid, "*"):
            by.setdefault(f["check"], {}).setdefault(f["detail"], (f["frame"] or 0) / FPS)
    out = []
    for check, found in by.items():
        some = [f"at {s:.1f} s: {d}" for d, s in list(found.items())[:4]]
        more = f" (and {len(found) - 4} more like this)" if len(found) > 4 else ""
        hint = " A sign that belongs to a part must be that part's own `label`, not a second part laid over it. Parts with a sign must also never touch or pass through each other while they move: keep them 20 px apart on every frame, or fade out the extra ones where they are instead of moving them." if check == "overlap" and SIGN.search(" ".join(found)) else ""
        if check == "overflow" and SIGN.search(" ".join(found)):
            hint = " While a part grows in, its sign must already fit: `label_size` at most 0.48 of the part's width and height (52 needs 108 px). Enlarge the part, shrink the sign or draw it without one."
        out += [(6, f"[{check}] {t}") for t in some[:-1]] + [(6, f"[{check}] {some[-1]}{more}{hint}")]
    return out


def try_scene(ls, sch, sketches, done, s, raw):
    """Everything that can be wrong with one reply, cheapest check first. Returns (scene, issues, timeline)."""
    try:
        rep = parse_json(raw)
        marks, events = expand(ls, rep, sketches)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return None, [(10, f"unreadable reply: {type(e).__name__} {e}")], None
    sc = build_scene(ls, s, rep, marks, events)
    issues = unknown_props(sc["props"], sch["props"][ls.template]) + check_anchors(events, s["narration"], offered(ls, sch)) + board_props(ls, s, rep, marks)
    if ls.drawn:
        issues += [x for m in marks if m.get("kind") == "text" for x in unwritable(str(m.get("text")))]
    if rep["props"].get("continues") != s.get("continues"):
        issues.append(f"`continues` must be {json.dumps(s.get('continues'))}")
    if issues:
        return sc, [(10, i) for i in issues], None
    work = f"_work_{ls.prefix}"
    part = [*chain_of(done, sc), sc]
    jdump(ls.root / "scenes" / f"{work}.json", spec_of(ls, part))
    tl = tool(ls, "timeline", ls.run, work, "video")
    if tl["issues"]:
        return sc, [(10, i) for i in tl["issues"]], None
    me = with_start(tl["scenes"])[-1]
    items = s.get("must", [])
    issues = [(3, i) for i in scene_checks(ls, me, s["want"])] + [(SERIOUS, i) for i in late_strokes(me) + unwritten(ls, sc, me, items)] + [(1, i) for i in early_texts(ls, sc, me, items)]
    if ls.pace:
        issues += [(SERIOUS, i) for i in pace_issues(ls, pace(ls, sc["narration"], me)) + spot_issues(s, me)] + [(3, i) for i in idle_pen(ls, me)]
    node(ls, "scripts/gate.ts", "--run", ls.run, "--pack", work, "--mode", "video", "--length", "0-9999", check=False)
    issues += gate_issues(jload(ls.root / work / "gate_report.json")["exports"][0]["failures"], s["id"])
    issues = list(dict.fromkeys(issues))
    if len([1 for w, _ in issues if w >= 6]) < 4:
        issues += judge_scene(ls, sc, me, work, s.get("meant", ""), items)
    return sc, issues, me


def build_scene(ls, s, rep, marks, events):
    scroll, rest = (s.get("spot") or {}).get("scroll"), rep.get("rest_at") if ls.pace else None
    if rest and not any(m.get("id") == rest for m in marks):  # a drawing in several lines
        rest = next((m["id"] for m in marks if re.fullmatch(rf"{re.escape(str(rest))}_(\d+|a)", str(m.get("id")))), rest)
    return {"id": s["id"], "purpose": s["purpose"], "visual_idea": str(rep.get("visual_idea") or s["idea"]), "template": ls.template,
            "props": {**rep["props"], **({"scroll": scroll} if scroll else {}), "marks": marks}, "narration": s["narration"], "events": events, **({"rest_at": rest} if rest else {})}


def board_props(ls, s, rep, marks):
    """The props of the long board: only in paced lessons, and only as the board plan and the renderer allow."""
    props = rep["props"]
    if not ls.pace:
        return [f"props.{k}: unknown prop" for k in ("scroll", "prepared") if k in props]
    out = ["leave out `scroll`; the program moves the board"] if "scroll" in props else []
    ready, pics = props.get("prepared", []), {m.get("id"): m for m in marks if m.get("kind") == "picture"}
    out += [f"`prepared` names {i}, which is not a picture mark of this scene" for i in ready if i not in pics]
    for i, m in pics.items():
        box = s.get("images", {}).get(m.get("image"))
        if i not in ready:
            out.append(f"picture {i} must be in `prepared`")
        if not box:
            out.append(f"picture {i}: there is no image \"{m.get('image')}\"; use one of {sorted(s.get('images', {}))}")
        elif abs(m["w"] / m["h"] / (box[0] / box[1]) - 1) > 0.1:
            out.append(f"picture {i}: {m['w']}x{m['h']} does not keep the ratio of its box {box[0]}x{box[1]}")
    if s.get("closing") and not rep.get("rest_at"):
        out.append("this is the last scene: `rest_at` must name the mark the pen rests on")
    return out


def accepted(issues, r):
    """A serious defect is never accepted. Small remarks get one more round, then they may stay. Round 0 is a scene that was accepted before."""
    return all(w < SERIOUS for w, _ in issues) and (r == 0 or sum(w for w, _ in issues) <= (SMALL_OK if r == 1 else 3))


def rank(issues):
    """Lower is better: first the serious ones, then the rest."""
    return sum(w for w, _ in issues if w >= SERIOUS), sum(w for w, _ in issues)


def with_start(scenes):
    """Give each timeline scene the state its object starts in."""
    last = {}
    for sc in scenes:
        cont = next((c for c in reversed(scenes[:scenes.index(sc)]) if sc.get("known") and c.get("known") and set(c["known"]) <= set(sc["known"])), None)
        sc["start_state"] = last.get(cont["id"]) if cont and sc.get("continued", True) else None
        last[sc["id"]] = (sc["last"] or {}).get("id") if sc.get("last") else None
    return scenes


def board_text(ls, me, scroll=0):
    """What the next scene finds on the canvas, after the board has moved up by `scroll`."""
    if me is None:
        return "The canvas is empty."
    live = [m for m in me["marks"] if m["erase"] is None]
    if scroll or ls.pace:
        live = [m for m in ({**m, "box": [m["box"][0], m["box"][1] - scroll, m["box"][2], m["box"][3] - scroll]} for m in live) if in_sight(m)]
    if ls.drawn:
        return "Already on the board (id, kind, box x0,y0,x1,y1):\n" + "\n".join(
            f"- {m['id']} {m['kind']}{' ' + json.dumps(m['text']) if m.get('text') else ''} {m['color']} {m['box']}" for m in live)
    pics = [m for m in live if m["kind"] == "picture"]
    text = [m for m in live if m["kind"] == "text"]
    return ("The object is in state " + json.dumps(me["last"]) + "\nPictures that stay: " + json.dumps([[m["id"], m["box"]] for m in pics])
            + "\nLabels (stay only if they sit on a picture): " + json.dumps([[m["id"], m["text"], m["box"]] for m in text]))



def scene_user(ls, plan, i, pics):
    """The scene's own brief: everything except what earlier scenes left behind."""
    s = plan["scenes"][i]
    use = [p for p in pics.values() if p["use"] == "board"]
    cost = {p["name"]: f", {p['px_per_width'] * 500 / ls.hand:.0f} s to draw at w 500" if ls.hand and p.get("px_per_width") else "" for p in use}
    key = {p["name"]: f", image key {p['key']}" if ls.pace else "" for p in use}
    what = "\n".join(f"- {p['name'] if ls.drawn else p['key']}{key[p['name']]} (box {p['box'][0]}x{p['box'][1]}{cost[p['name']]}): {p['shows'][:200]}" for p in use) or "- none"
    story = "\n".join(f"{k + 1}. {q['idea']}" for k, q in enumerate(plan["scenes"]))
    said = "".join(f"\nA reader of this plan remarked: {p['problem']} Suggested: {p['fix']}" for p in plan.get("remarks", []) if p["scene"] == i + 1)
    return f"""{'Drawings' if ls.drawn else 'Pictures'} you may place:
{what}

The whole lesson, scene by scene:
{story}

THIS SCENE is number {i + 1}.
Purpose: {s['purpose']}
Idea: {s['idea']}
Placement: {s['placement']}
Suggested drawings: {', '.join(s['pictures']) or 'none'}{said}
`continues`: {json.dumps(s['continues']) if s['continues'] else 'leave it out; the canvas starts empty'}

Ids of new marks{'' if ls.drawn else ', states and parts'} start with "{s['id'].rsplit('_', 1)[0]}_" unless they continue an existing one."""


def situation(ls, tls, s, done, secs, timed):
    """What a scene finds when it starts: the board, and how the voice says its words. A change here alone does not throw the scene away."""
    colours = ", ".join(dict.fromkeys(f"{m['text']} = {m.get('color', 'ink')}" for d in done for m in d["props"].get("marks", []) if m["kind"] == "text")) or "none"
    return board_text(ls, tls.get(s["continues"]), (s.get("spot") or {}).get("scroll", 0)) + ("" if ls.one_pen else f"\nLabel colours used so far (keep one colour per thing): {colours}") + f"""

Narration ({secs:.1f} s, each word with the second it starts):
{timed}

In {secs:.0f} s this scene should have about {s['want'][1]} new things (at least {s['want'][0]}, at most {s['want'][2]})."""


def again(raw, issues):
    return f"\n\nYour previous answer:\n{raw}\n\nWhat was wrong with it (fix these, keep what worked):\n- " + "\n- ".join(issues)


def make_scene(ls, sch, sketches, done, s, system, user, board, notes, old):
    """Up to MAX_ROUNDS tries at one scene. `old`: the saved answer when only its surroundings or the remarks on it have changed."""
    best, note, first = None, "", 1
    if old and old["notes"] == notes:  # an earlier scene or the voice changed: see whether this one still works as it is
        first = 0
    elif old:
        note = again(old["raw"], notes)
    elif notes:
        note = "\n\nA viewer of an earlier version said:\n- " + "\n- ".join(notes)
    for r in range(first, MAX_ROUNDS + 1):
        raw = old["raw"] if r == 0 else ask(ls.root, system, f"{user}\n\n{board}{note}", effort="low", max_tokens=14000)  # the brief is detailed and every fault comes back in words
        sc, issues, me = try_scene(ls, sch, sketches, done, s, raw)
        ls.log(f"{s['id']} round {r}: {rank(issues)}, {len(issues)} issues (${spent(ls.root):.2f})")
        for w, t in issues:
            ls.log(f"    {w} {t[:260]}")
        jdump(ls.state / "attempts" / f"{s['id']}_{digest(board, notes)[:4]}_r{r}.json", {"rank": rank(issues), "issues": issues, "scene": sc, "raw": raw})
        if me and (best is None or rank(issues) < rank(best["issues"])):
            best = {"issues": issues, "scene": sc, "timeline": me, "round": r, "raw": raw}
        if accepted(issues, r):
            break
        note = again(raw, [*notes, *[t for _, t in issues]])  # remarks on the whole lesson hold in every round
    if best is None:
        raise SystemExit(f"{s['id']}: no usable scene after {MAX_ROUNDS} rounds")
    return {**best, "unresolved": [t for w, t in best["issues"] if w >= SERIOUS]}


def scene_key(system, user, pics):
    """What a scene is made from. A new question picture is no reason to redo scenes: they cannot use it."""
    return digest(system, user, WRITER, [p.get("strokes") for p in pics.values() if p["use"] == "board"])


NOT_CHECKS = {"ask", "node", "tool", "jload", "jdump", "audio", "digest", "Lesson"}  # plumbing: a change there does not change a verdict


def check_sources(*names):
    """{name: what it says} of these functions and of everything in this file they use, however deep. Comments and docstrings do not count, prompts and limits do."""
    here, out, todo = globals(), {}, list(names)
    while todo:
        n = todo.pop()
        if n in out or n in NOT_CHECKS or n not in here:
            continue
        v = here[n]
        if not inspect.isfunction(v):
            if not inspect.ismodule(v) and not callable(v) and not isinstance(v, Path):
                out[n] = repr(v)
            continue
        if v.__module__ != __name__:
            continue
        tree = ast.parse(textwrap.dedent(inspect.getsource(v)))
        for d in ast.walk(tree):
            if isinstance(d, ast.FunctionDef) and ast.get_docstring(d) is not None:
                d.body = d.body[1:] or [ast.Pass()]
        out[n] = ast.dump(tree)
        todo += sorted({x.id for x in ast.walk(tree) if isinstance(x, ast.Name)})
    return out


def checks_version(pace=False):
    """Changes when the checks in this file, the judge or the renderer change: saved scenes are then checked again, and only rewritten if they fail."""
    src = REMOTION / "src"
    files = [*src.glob("v3/*"), *src.glob("templates/*"), src / "motion.ts", *(REMOTION / "scripts" / f"{n}.ts" for n in ("gate", "lib", "remotion"))]
    return digest(check_sources("try_scene", "rank", "TOOL_TS"), pace, {str(f.relative_to(REMOTION)): f.read_text() for f in sorted(files) if f.is_file()})


def stage_scenes(ls, plan, pics, remarks=None):
    """Every scene in order. Returns (scenes, defects that survived every round). `remarks`: {scene id: what a later look at the lesson found}."""
    remarks, checks = remarks or {}, checks_version(ls.pace)
    ls.process.pop("trusted_saved_judgements", None)
    must = stage(ls.state / "must.json", digest([s["narration"] for s in plan["scenes"]], [s["idea"] for s in plan["scenes"]], MUST_SYSTEM, WRITER, *(["paced"] if ls.pace else [])), lambda: stage_must(ls, plan))
    sch = tool(ls, "schema")
    system = scene_system(ls, sch, plan)
    sketches = {p["name"]: p for p in pics.values() if p.get("strokes")}
    for p in pics.values():
        if p["use"] == "board" and not ls.drawn:
            f = ls.root / "assets" / "img" / f"{p['key']}.svg"
            f.with_name(f"{p['key']}_flip.svg").write_text(mirror_svg(f.read_text()))
    done, tls, last_on, side = [], {}, {}, "left"
    defects = [{"scene": plan["scenes"][p["scene"] - 1]["id"], "stage": "question", "what": p["problem"]} for p in plan.get("remarks", [])
               if p["serious"] and plan["scenes"][p["scene"] - 1]["checkpoint"]]
    if ls.pace:
        for s, spot in zip(plan["scenes"], lay_out(ls, plan, [timed_words(ls, s["id"])[0] for s in plan["scenes"]], must), strict=True):
            s["spot"], s["images"], s["closing"] = spot, {p["key"]: p["box"] for p in pics.values() if p["use"] == "board"}, s is plan["scenes"][-1]
    for i, s in enumerate(plan["scenes"]):
        board_no = s["spot"]["board"] if ls.pace else s.get("board")
        if s["checkpoint"]:
            s["continues"] = last_on.get(board_no)
            done.append(question_scene(ls, s, side))
            side = "right" if side == "left" else "left"
            if ls.pace:
                tls[s["id"]], faults = check_question(ls, done)
                last_on[board_no] = s["id"]
                defects += [{"scene": s["id"], "stage": "question", "what": t} for t in faults]
                for t in faults:
                    ls.log(f"{s['id']}: {t[:260]}")
            continue
        f = ls.state / "scenes" / f"{s['id']}.json"
        secs, timed = timed_words(ls, s["id"])
        s["continues"], s["want"] = last_on.get(board_no), wanted(ls, secs)
        user, board, notes = scene_user(ls, plan, i, pics), situation(ls, tls, s, done, secs, timed), remarks.get(s["id"], [])
        s["meant"] = f"\n\nHow recurring things are drawn in this lesson; that is settled, so do not object to it:\n{cast_text(plan)}" + (
            "\n\nA look at the whole lesson asked for this. Report it as serious if it is not done:\n- " + "\n- ".join(notes) if notes else "") + (
            "\n\nIn this lesson the pen mostly points at what is on the board already, and that counts as showing it. Do not ask for more drawing where it is there." if ls.pace else "")
        s["must"] = must.get(s["id"], [])
        board += must_text(ls, s["id"], s["must"]) + (pace_text(ls, s["spot"]) if ls.pace else "")
        base = scene_key(system, user, pics)
        b = jload(f) if f.exists() else {}
        old = b if b.get("base") == base else None
        if not old or old["board"] != board or old["notes"] != notes or (old.get("checks") != checks and not ls.trust):
            supersede(ls, f"{s['id']} is being {'checked again' if old and old['notes'] == notes else 'made'}")
            b = {**make_scene(ls, sch, sketches, done, s, system, user, board, notes, old), "base": base, "board": board, "notes": notes, "checks": checks}
            jdump(f, b)
        elif old.get("checks") != checks:
            ls.process.setdefault("trusted_saved_judgements", {"why": ls.trust, "scenes": []})["scenes"].append(s["id"])
        done.append(b["scene"])
        tls[s["id"]], last_on[board_no] = b["timeline"], s["id"]
        defects += [{"scene": s["id"], "stage": "scenes", "what": t} for t in b["unresolved"]]
    if "trusted_saved_judgements" in ls.process:
        ls.log(f"--trust-saved-judgements ({ls.trust}): not checked again although the checks or the renderer changed: {', '.join(ls.process['trusted_saved_judgements']['scenes'])}")
    return done, defects


# --------------------------------------------------------------------------- stage: consistency
CONSISTENCY_SYSTEM = """You check a finished narrated lesson as a whole. You get two frames of every scene, middle and end, in order, with each scene's number and words, and
the list of how each recurring thing is meant to look. Report only faults a viewer would notice when watching from start to end:
- the same thing drawn with another shape or proportions, or with another colour, in different scenes; two different things that look the same
- a count, position, state or label that contradicts an earlier or later scene
- something the words of a scene name and need that its frames do not show, or a picture that contradicts its words
- parts, instruments or places where they could not be in the real world: outside what they belong to, wrong size, pointing the wrong way
- a question screen that gives its answer away before the stop (its first frame), or whose picture does not match how the things look elsewhere
{look}
Do not ask for more detail or polish. `scene` is the number of the scene to change (the odd one out), `serious` = it would mislead or confuse a learner. An empty
list is a good answer."""


def consistency(ls, plan, scenes):
    """One look at the whole lesson. Returns [{scene, what, fix, serious}] with scene ids."""
    pack = f"_work_{ls.prefix}"
    jdump(ls.root / "scenes" / f"{pack}.json", spec_of(ls, scenes))
    pics = peek(ls, pack, [(s["id"], f) for s in scenes for f in (0.5, 0.985)])
    user = f"How recurring things are meant to look:\n{cast_text(plan)}\n\n" + "\n".join(
        f"Images {2 * i + 1} and {2 * i + 2}: scene {i + 1}{' (question)' if s['template'] == 'checkpoint' else ''}: {s['narration']}" for i, s in enumerate(scenes))
    user += ("\n\nOn a question scene only the small picture beside the options can be redrawn, and it must not give the answer away. If something is missing from the drawing "
             "that goes on after a question, report it for the first ordinary scene after that question.") if not ls.pace else (
             "\n\nThe questions are handwritten on the board and cannot be redrawn; what is wrong there is reported for the ordinary scene before it. The board moves up when it is full. "
             "The pen mostly points at what is there already; do not ask for more drawing where it is.")
    schema = obj(defects=arr(obj(scene=INT, what=STR, fix=STR, serious={"type": "boolean"})))
    got = json.loads(ask(ls.root, CONSISTENCY_SYSTEM.format(look=look_text(ls)), user, model=JUDGE, schema=schema, images=pics, effort="high"))["defects"]
    return [{**d, "scene": scenes[d["scene"] - 1]["id"]} for d in got if 1 <= d["scene"] <= len(scenes)]


def stage_pictures(ls, plan, remarks=None):
    """Remarks on a question scene are remarks on its picture: the template draws the rest."""
    said = {s["checkpoint"]["picture"]: (remarks or {}).get(s["id"], []) for s in plan["scenes"] if s["checkpoint"]}
    out = {}
    for p in plan["pictures"]:
        notes = said.get(p["name"], [])
        colors = [c["hex"] for c in ls.look["canvas"]["palette"]]
        out[p["name"]] = stage(ls.state / "pictures" / f"{p['name']}.json", digest(p, notes, pic_system(ls, pic_box(p)), PIC_JUDGE_SYSTEM, colors, WRITER, JUDGE),
                               anew(ls, f"picture {p['name']} is being drawn again", lambda p=p, notes=notes: stage_picture(ls, p, notes)))
    return share(ls, out, plan.get("shared", []))


def moved(d, k, dx, dy):
    i = iter(range(10 ** 6))
    return re.sub(NUM, lambda n: f"{float(n.group()) * k + (dx if next(i) % 2 == 0 else dy):.1f}", d)


def extent(strokes):
    n = [float(m.group()) for s in strokes for m in re.finditer(NUM, s["d"])]
    return min(n[::2]), min(n[1::2]), max(n[::2]), max(n[1::2])


def share(ls, pics, shared):
    """One drawing for a thing that comes back: cut out of the picture that drew it (`from`, `strokes`), offered to the boards under its own `name`,
    and put in place of the version other pictures drew (`in`: picture, strokes, scale). No model call."""
    colors = {c["role"]: c["hex"] for c in ls.look["canvas"]["palette"]}
    for x in shared:
        src = pics[x["from"]]
        thing = [{**src["strokes"][i], "color": x["color"]} for i in x["strokes"]]
        x0, y0, x1, y1 = extent(thing)
        pad = 10
        cut = [{**s, "d": moved(s["d"], 1, pad - x0, pad - y0)} for s in thing]
        box = [round(x1 - x0 + 2 * pad), round(y1 - y0 + 2 * pad)]
        pics[x["name"]] = {"name": x["name"], "key": f"{ls.prefix}_{x['name']}", "box": box, "use": "board", "shows": x["shows"], "strokes": cut,
                           "px_per_width": round(sum(line_length(s["d"]) for s in cut) / box[0], 2), "judge": None, "unresolved": []}
        pics[x["from"]] = {**src, "strokes": [thing[x["strokes"].index(i)] if i in x["strokes"] else s for i, s in enumerate(src["strokes"])]}
        changed = [x["name"], x["from"]]
        for into in x["in"]:
            q = pics[into["picture"]]
            a0, _, a1, a3 = extent([q["strokes"][i] for i in into["strokes"]])
            k = into["scale"]
            new = [{**s, "d": moved(s["d"], k, (a0 + a1) / 2 - k * (x0 + x1) / 2, a3 - k * y1)} for s in thing]  # same middle, same lowest point
            pics[into["picture"]] = {**q, "strokes": new + [s for i, s in enumerate(q["strokes"]) if i not in into["strokes"]]}
            changed.append(into["picture"])
        for n in changed:
            (ls.root / "assets" / "img" / f"{pics[n]['key']}.svg").write_text(strokes_svg({"strokes": pics[n]["strokes"]}, pics[n]["box"], colors))
    return pics


def make_lesson(ls, plan, look=True):
    """Pictures, scenes and the look at the whole, repeated until nothing serious is left. Returns (pictures, scenes, defects)."""
    f = ls.state / "remarks.json"
    key = digest(plan, CONSISTENCY_SYSTEM, JUDGE)
    book = jload(f) if f.exists() and jload(f).get("inputs") == key else {"inputs": key, "remarks": {}, "looks": 0, "last": []}
    while True:
        pics = stage_pictures(ls, plan, book["remarks"])
        scenes, defects = stage_scenes(ls, plan, pics, book["remarks"])
        defects += [{"scene": p["name"], "stage": "pictures", "what": f"picture does not match its brief: {t}"} for p in pics.values() for t in p["unresolved"]]
        if ls.pace:
            jdump(ls.root / "scenes" / f"_work_{ls.prefix}.json", spec_of(ls, scenes))
            got = tool(ls, "pace", ls.run, f"_work_{ls.prefix}", "video")
            off = got["issues"] or pace_off(ls, got["like_measure_look"])
            ls.log(f"drawing pace of the whole lesson: {got.get('like_measure_look')}; {off or 'within the teacher range'}")
            if off:  # not worth a paid look before this is right
                ls.process["whole_lesson_look"] = {"done_on_this_version": False, "why": "the drawing pace was out of range", "earlier_looks_that_led_to_changes": book["looks"]}
                return pics, scenes, defects + [{"scene": "whole lesson", "stage": "drawing pace", "what": t} for t in off]
        if not look:
            ls.log("the look at the whole lesson was left out (--skip-look)")
            ls.process["whole_lesson_look"] = {"done_on_this_version": False, "why": "--skip-look", "earlier_looks_that_led_to_changes": book["looks"]}
            return pics, scenes, defects
        found = consistency(ls, plan, scenes)
        jdump(ls.state / "last_look.json", {"at": fingerprints(ls, scenes), "found": found})
        ls.process["whole_lesson_look"] = {"done_on_this_version": True, "earlier_looks_that_led_to_changes": book["looks"]}
        for d in found:
            ls.log(f"whole lesson, look {book['looks'] + 1}: {'SERIOUS ' if d['serious'] else ''}{d['scene']}: {d['what'][:240]}")
        bad = [d for d in found if d["serious"]]
        if not bad or book["looks"] >= MAX_ROUNDS - 1:
            return pics, scenes, defects + [{"scene": d["scene"], "stage": "consistency", "what": d["what"]} for d in bad]
        for d in bad:
            book["remarks"].setdefault(d["scene"], []).append(f"{d['what']} Fix: {d['fix']}")
        book["looks"] += 1
        jdump(f, book)


# --------------------------------------------------------------------------- drawing pace (off unless asked for)
PACE_SHARE = 0.25  # share of a scene with the pen down to aim for; the limit is the top of the teacher's range
MARK_GAP_S = 0.8  # strokes closer than this look like one (as in the profiler)
GATE_TS = (REMOTION / "scripts" / "gate.ts").read_text()
GATE_WORDS, GATE_QUESTION_WORDS = (int(re.search(rf"\b{k}: (\d+)", GATE_TS)[1]) for k in ("max_words", "max_question_words"))  # most teaching words in view; most words of a question on the board, counted apart
QUESTION_WORDS = GATE_QUESTION_WORDS - 3  # prompt and options: "Think" is counted too, and two words are left as a margin
SCENE_WORDS = 6  # one scene writes no more than this, however empty the board is
MAX_WRITE_S = 5.0  # longest silence the renderer allows for writing a question
COLUMNS, ROWS_Y = ((60, 930), (990, 1860)), ((60, 520), (560, 1020))
CLEARED = 0.4  # a board with less than this share of its ink left in view counts as a new one


def phrases_of(narration, starts):
    """[{text, at}]: the narration cut at commas and full stops, with the second each piece begins."""
    return [{"text": m.group().strip(), "at": starts[m.start()]} for m in re.finditer(r"\S.*?(?:[,;:.?!]+(?=\s|$)|$)", narration, re.S)]


def pace(ls, narration, sc):
    """How busy the pen is in one compiled scene. A line belongs to the phrase that calls for it, even if the pen gets to it later. Prepared pictures cost no pen time."""
    lead = sc["speech"][0]
    phrases = [{**p, "pen_s": 0.0, "things": set()} for p in phrases_of(narration, audio(ls, sc["id"])["alignment"]["starts"])]
    called = {e["target"]: e["frame"] for e in sc["events"] if e["action"] == "draw"}
    own = [m for m in sc["marks"] if not m["carried"] and not m.get("prepared") and m["start"] is not None and m["start"] >= 0]
    for m in own:
        t = (called.get(m["id"], m["start"]) - lead) / FPS
        p = [q for q in phrases if q["at"] <= t + 0.05] or phrases[:1]
        p[-1]["pen_s"] += m["dur"] / FPS
        p[-1]["things"].add(re.sub(r"(_\d+)?(_[ab])?$", "", m["id"]) if not m["id"].startswith("ring_") else m["id"])
    spans = [(m["start"], m["start"] + m["dur"]) for m in own]
    down = merge(spans, 0)
    ends = [0, *[b for _, b in down]]
    rests = [a - b for (a, _), b in zip([*down, (sc["duration"], 0)], ends, strict=True)]
    secs = sc["duration"] / FPS
    return {"id": sc["id"], "seconds": round(secs, 1), "pen_down_s": round(sum(b - a for a, b in down) / FPS, 1), "share": round(sum(b - a for a, b in down) / sc["duration"], 2),
            "marks": len(own), "ink_px": round(sum(m["len"] for m in own)), "longest_rest_s": round(max(rests) / FPS, 1),
            "longest_mark_s": round(max((b - a for a, b in merge(spans, MARK_GAP_S * FPS)), default=0) / FPS, 1),
            "phrases": [{**p, "things": len(p["things"]), "pen_s": round(p["pen_s"], 1)} for p in phrases]}


def most_share(ls):
    return round(ls.pace_target.get("build_time_fraction", (0, 0, 0.31))[2], 2)


def pace_issues(ls, r):
    most = ls.target["element_build_s"][2]
    out = [f"the pen draws for {p['pen_s']} s on the phrase \"{p['text'][:60]}\"; at most {most} s: draw less there, or point at what stands there already" for p in r["phrases"] if p["pen_s"] > most]
    if not out and r["longest_mark_s"] > most + PACE_ROWS["element_build_s_median"][1]:
        out.append(f"the pen goes on for {r['longest_mark_s']} s without a break; let it rest for a second between things, or draw less")
    return out + ([f"the pen is down for {r['share']:.0%} of the scene; at most {most_share(ls):.0%}. Let it rest and point"] if r["share"] > most_share(ls) else [])


def pace_off(ls, like):
    """The whole lesson against the teacher: `like` is the gate's `pace.like_measure_look`, an estimate, so its known error is allowed on both sides."""
    out = []
    for k, (_, slack) in PACE_ROWS.items():
        if k in ls.pace_target and like.get(k) is not None:
            lo, hi = ls.pace_target[k][1:]
            if not lo - slack <= like[k] <= hi + slack:
                out.append(f"{k.replace('_', ' ')}: {like[k]}, the teacher's range is {lo} to {hi}")
    return out


def idle_pen(ls, sc):
    """Stretches of speech without new ink are how this teacher talks, as long as the pen points at something and not for longer than was measured."""
    a, b = sc["speech"]
    ink = merge([(m["start"], m["start"] + m["dur"]) for m in sc["marks"] if not m["carried"] and m["start"] is not None], 0)
    points = [(e["frame"], e["frame"] + (e.get("for_s", 2) if e["action"] == "point" else 1) * FPS) for e in sc["events"] if e["action"] in ("point", "emphasize")]
    most, out, t = ls.pace_target.get("no_new_content_hold_p95_s", (MAX_STILL_S,))[0], [], a
    for s, e in [*ink, [b, b]]:
        if s - t > most * FPS:
            out.append(f"nothing new is drawn from {(t - a) / FPS:.1f} s to {(s - a) / FPS:.1f} s; this teacher goes at most {most:.0f} s")
        else:
            u = t
            for x, y in [*sorted(p for p in points if t <= p[0] < s), (s, s)]:
                if x - u > MAX_STILL_S * FPS:
                    out.append(f"the pen neither draws nor points from {(u - a) / FPS:.1f} s to {(x - a) / FPS:.1f} s; point at what is being said")
                u = max(u, y)
        t = max(t, e)
    return out


def spot_issues(s, sc):
    """New marks keep to the scene's own part of the board and to its share of the words, or the question and the scenes after it have no room."""
    spot = s.get("spot")
    if not spot:
        return []
    (x0, y0, x1, y1), own = spot["area"], [m for m in sc["marks"] if not m["carried"] and not m["id"].startswith("ring_")]
    out = [f"{m['id']} {m['box']} leaves this scene's part of the board, x {x0}-{x1}, y {y0}-{y1}" for m in own if m["box"][0] < x0 - 30 or m["box"][1] < y0 - 30 or m["box"][2] > x1 + 30 or m["box"][3] > y1 + 30]
    n = sum(len(words(m["text"])) for m in own if m.get("text") and m["erase"] is None)
    return out + ([f"{n} written words stay on the board; this scene has room for {spot['words']}. Erase one that is no longer needed, or leave it out"] if n > spot["words"] else [])


# ---- the board plan: which scenes share a board, where each one goes, how long the pen may draw
def boards_for(seconds):
    """Two or three boards for a lesson of three minutes."""
    return max(1, round(seconds / 75))


def share_boards(numbers, secs, questions, n):
    """Board of each scene: the plan's own boards, neighbours joined until about `n` are left, as even in length as they can be. A question never opens a board."""
    cuts = [i for i in range(1, len(numbers)) if numbers[i] != numbers[i - 1] and not questions[i]]
    want = sum(secs) / n
    best = min(itertools.combinations(cuts, min(n - 1, len(cuts))), key=lambda c: sum((sum(secs[a:b]) - want) ** 2 for a, b in pairwise([0, *c, len(numbers)])))
    return [sum(i >= c for c in best) + 1 for i in range(len(numbers))]


def lay_out(ls, plan, secs, must=None):
    """For every scene: board, scroll, its part of the screen, words it may leave there, and which phrases are drawn or pointed. The same plan gives the same answer; no model."""
    scenes, qs = plan["scenes"], [bool(s["checkpoint"]) for s in plan["scenes"]]
    boards = share_boards([s["board"] for s in scenes], secs, qs, boards_for(sum(secs)))
    out, row, col = [], 0, 0
    for i, q in enumerate(qs):
        if i == 0 or boards[i] != boards[i - 1]:
            row, col = 0, 0
        elif q or qs[i - 1] or col == 1 or (i > 1 and qs[i - 2]):  # a question has a row to itself, and the scene after it the whole width below
            row, col = row + 1, 0
        else:
            col = 1
        low = min(row, 1)
        alone = row > 0 and qs[i - 1]
        (x0, x1), (y0, y1) = (COLUMNS[0][0], COLUMNS[1][1]) if alone else COLUMNS[col], ROWS_Y[low]
        out.append({"board": boards[i], "row": row, "scroll": 540 if row > 1 and col == 0 else 0, "area": [x0, y0, x1, y1], "where": f"{('upper', 'lower')[low]} {'half' if alone else ('left', 'right')[col]}",
                    **({"at": [110, (40, 540)[low]]} if q else {})})
    for i, b in enumerate(out):  # teaching words: every view of two rows has to stay under the gate's limit; questions are counted apart
        views = [[k for k, c in enumerate(out) if c["board"] == b["board"] and c["row"] in (r - 1, r)] for r in (b["row"], b["row"] + 1)]
        b["words"] = QUESTION_WORDS if qs[i] else min(SCENE_WORDS, *(GATE_WORDS // sum(not qs[k] for k in v) for v in views))
    writing = [sum(question_s(s["checkpoint"])) if s["checkpoint"] else 0 for s in scenes]
    free = sum(x for x, q in zip(secs, qs, strict=True) if not q)
    share = max(0.1, min(PACE_SHARE, (0.28 * sum(secs) - sum(writing)) / free))  # what the questions take is taken from the scenes
    for i, (s, b) in enumerate(zip(scenes, out, strict=True)):
        b["seconds"], b["pen_s"] = round(secs[i], 1), round(writing[i] if qs[i] else secs[i] * share, 1)
        if not qs[i]:
            b["phrases"] = ink_budget(ls, s, b["pen_s"], secs[i], (must or {}).get(s["id"], []))
    return out


def ink_budget(ls, s, pen_s, secs, items):
    """The scene's phrases, each marked `draw` with its seconds of pen, or `point`. Phrases that name what must be seen come first, then the opening one."""
    ph, aim = phrases_of(s["narration"], audio(ls, s["id"])["alignment"]["starts"]), ls.target["element_build_s"][0]
    n = min(len(ph), max(1, round(pen_s / aim)))
    for p, q in zip(ph, [*ph[1:], {"at": secs}], strict=True):
        p["secs"] = round(q["at"] - p["at"], 1)
    said = [(said_at(ls, s["id"], it["words"]), it) for it in items if it["how"] != "skip"]
    for k, p in enumerate(ph):
        mine = [it for t, it in said if p["at"] <= t < p["at"] + p["secs"]]
        p["names"] = [it["write"] or it["thing"] for it in mine]
        p["weight"] = (sum(3 if it["how"] == "written" else 2 for it in mine), k == 0, p["secs"])
    draw, order = [], sorted(range(len(ph)), key=lambda k: ph[k]["weight"], reverse=True)
    for k in order:  # not two in a row while there is a choice: they would look like one long stroke
        if len(draw) < n and not any(abs(ph[k]["at"] - ph[d]["at"]) < aim + MARK_GAP_S for d in draw):
            draw.append(k)
    each = round(min(aim, pen_s / max(1, len(draw))), 1)
    return [{"text": p["text"], "at": round(p["at"], 1), "secs": p["secs"], "do": "draw" if k in draw else "point", "pen_s": each if k in draw else 0, "names": p["names"]} for k, p in enumerate(ph)]


def new_boards_at(ls, plan, spots):
    """Seconds at which the profiler would see a cleared board, from the planned ink: a new board, or a move that leaves too little of the old one in view."""
    t, out, ink = 0.0, [], [b["pen_s"] for b in spots]
    for i, b in enumerate(spots):
        def view(row, b=b, i=i):
            return sum(ink[k] for k in range(i) if spots[k]["board"] == b["board"] and spots[k]["row"] in (row - 1, row))
        if i and (b["board"] != spots[i - 1]["board"] or (b["scroll"] and sum(ink[k] for k in range(i) if spots[k]["board"] == b["board"] and spots[k]["row"] == b["row"] - 1) < CLEARED * view(b["row"] - 1))):
            out.append(round(t, 1))
        t += b["seconds"]
    return out


def pace_text(ls, spot):
    (x0, y0, x1, y1), aim = spot["area"], ls.target["element_build_s"][0]
    return (f"\n\nBOARD AND PEN, checked: this scene's part of the screen is the {spot['where']}: x {x0}-{x1}, y {y0}-{y1}. At most {spot['words']} written words may stay there. "
            f"The pen may be down for about {spot['pen_s']} s in all (never over {most_share(ls):.0%} of the scene), about {aim} s on one phrase. A suggestion, phrase by phrase; you may draw on another "
            "phrase if the words call for it there, within the same total:\n"
            + "\n".join(f"- {p['at']:.1f} s \"{p['text']}\": " + (f"draw, {p['pen_s']} s of pen" if p["do"] == "draw" else "point") + (f" (named here: {', '.join(p['names'])})" if p["names"] else "") for p in spot["phrases"]))


def board_report(ls):
    """What the planner would ask for, from the saved plan and voice of a lesson. Only its fixed rules: no model calls, nothing is written into the lesson."""
    plan, f = jload(ls.state / "plan.json")["result"], ls.state / "must.json"
    must = jload(f)["result"] if f.exists() else {}
    secs = [timed_words(ls, s["id"])[0] for s in plan["scenes"]]
    spots = lay_out(ls, plan, secs, must)
    total, pen = sum(secs), sum(b["pen_s"] for b in spots)
    for n in sorted({b["board"] for b in spots}):
        mine = [(s, b) for s, b in zip(plan["scenes"], spots, strict=True) if b["board"] == n]
        print(f"\nBOARD {n}: {len(mine)} scenes, {sum(b['seconds'] for _, b in mine):.0f} s")
        for s, b in mine:
            move = f", the board first moves up {b['scroll']} px" if b["scroll"] else ""
            print(f"  {s['id']} ({b['seconds']} s) {b['where']}{move}")
            if s["checkpoint"]:
                n_words = sum(len(words(x)) for x in [s["checkpoint"]["prompt"], *[o["text"] for o in s["checkpoint"]["options"]]])
                print(f"    question written on the board, about {b['pen_s']} s of pen, {n_words} words of at most {QUESTION_WORDS}" + (": would be shortened" if n_words > QUESTION_WORDS else ""))
                continue
            n_must = sum(len(words(it["write"])) for it in must.get(s["id"], []) if it["how"] == "written")
            ready = [p for p in s["pictures"] if any(q["name"] == p and q["use"] == "board" for q in plan["pictures"])]
            print(f"    pen {b['pen_s']} s; room for {b['words']} written words" + (f" (the saved list wants {n_must})" if n_must > b["words"] else "") + (f"; ready-made: {', '.join(ready)}" if ready else ""))
            for p in b["phrases"]:
                print(f"    {p['at']:5.1f} s  {'DRAW ' + str(p['pen_s']) + ' s' if p['do'] == 'draw' else 'point     '}  {p['text'][:70]}" + (f"   <- {', '.join(p['names'])}" if p["names"] else ""))
    at = new_boards_at(ls, plan, spots)
    gaps = sorted(b - a for a, b in pairwise([0, *at, total]))
    print(f"\nWHOLE LESSON, {total:.0f} s: {spots[-1]['board']} boards; pen down {pen:.0f} s = {pen / total:.0%} (teacher {ls.pace_target.get('build_time_fraction')}); "
          f"{sum(p['do'] == 'draw' for b in spots for p in b.get('phrases', []))} things drawn, {sum(p['do'] == 'point' for b in spots for p in b.get('phrases', []))} phrases pointed; "
          f"boards seen as new at {at} s, median {statistics.median(gaps):.0f} s apart (teacher {ls.pace_target.get('seconds_between_clears')})")
    print("The pen rests on the main thing of the last scene (rest_at). What exactly is drawn comes from the model and is not shown here.")
    return spots


def pace_report(ls):
    """What the finished lesson would score, from its compiled timeline. Changes nothing that is finished and costs nothing. Question scenes are not counted: their handwriting is not in the timeline."""
    words_ = {s["id"]: s["narration"] for s in jload(ls.out / "scene_spec.json")["scenes"]}
    rows = [pace(ls, words_[s["id"]], s) for s in with_start(tool(ls, "timeline", ls.run, ls.pack, "video")["scenes"]) if s["template"] != "checkpoint"]
    most = ls.target["element_build_s"][0]
    for r in rows:
        print(f"{r['id']}: pen down {r['pen_down_s']} of {r['seconds']} s ({r['share']:.0%}), {r['marks']} marks, {r['ink_px']} px, longest rest {r['longest_rest_s']} s, "
              f"{sum(p['pen_s'] > most for p in r['phrases'])} of {len(r['phrases'])} phrases over {most} s (most: {max(p['pen_s'] for p in r['phrases'])} s)")
    secs, ph = sum(r["seconds"] for r in rows), [p for r in rows for p in r["phrases"]]
    print(f"all: pen down {sum(r['pen_down_s'] for r in rows) / secs:.0%} (limit {PACE_SHARE:.0%} a scene), {sum(r['marks'] for r in rows) / secs * 60:.1f} marks and {sum(r['ink_px'] for r in rows) / secs * 60:.0f} px a minute; "
          f"{sum(r['share'] > PACE_SHARE for r in rows)} of {len(rows)} scenes and {sum(p['pen_s'] > most for p in ph)} of {len(ph)} phrases over the limit")
    return rows


# --------------------------------------------------------------------------- final
def fingerprints(ls, scenes):
    """{scene id: digest of what is seen in it}, to tell whether a remark is about the scene as it is now."""
    img = ls.root / "assets" / "img"
    pics = {f.stem: f.read_text() for f in sorted(img.glob("*.svg"))}
    return {s["id"]: digest(s, [svg for k, svg in pics.items() if f'"{k}"' in json.dumps(s)]) for s in scenes}


def weak_points(ls, plan, scenes):
    """What was seen in this version and left: measured rates and sizes out of range, and every remark that was not serious. They do not stop a lesson, but they are told.
    Remarks on the plan came before anything was drawn, and remarks of a look on a scene that has changed since may be dealt with: both are reported apart, never as weak points."""
    out = []
    for s in plan["scenes"]:
        f = ls.state / "scenes" / f"{s['id']}.json"
        for w, t in jload(f)["issues"] if not s["checkpoint"] and f.exists() else []:
            if w < SERIOUS:
                out.append({"scene": s["id"], "stage": "measured style" if w == 3 else "scenes", "what": t})
    f, now = ls.state / "last_look.json", fingerprints(ls, scenes)
    look = jload(f) if f.exists() else {"at": {}, "found": []}
    if isinstance(look, list):  # written before versions were kept
        look = {"at": {}, "found": look}
    small = [d for d in look["found"] if not d["serious"]]
    current = [d for d in small if d["scene"] in now and look["at"].get(d["scene"]) == now[d["scene"]]]
    out += [{"scene": d["scene"], "stage": "whole lesson", "what": d["what"]} for d in current]
    ls.process["remarks_on_earlier_versions"] = len(small) - len(current)
    ls.process["remarks_on_the_plan"] = [{"scene": plan["scenes"][p["scene"] - 1]["id"], "what": remark_text(p)} for p in plan.get("remarks", [])
                                         if not (p["serious"] and plan["scenes"][p["scene"] - 1]["checkpoint"])]
    return list({(d["scene"], d["what"]): d for d in out}.values())


def remark_text(p):
    return f"{p['problem']} Suggested: {p['fix']}"


def process_lines(ls):
    """For CHANGES.md: what was left out or taken on trust in this build."""
    look, trust = ls.process.get("whole_lesson_look"), ls.process.get("trusted_saved_judgements")
    out = ["How this version was checked:"]
    if look:
        state = "done on this version" if look["done_on_this_version"] else f"LEFT OUT on this version ({look['why']})"
        out.append(f"- Look at the whole lesson by the judge: {state}; looks at earlier versions that led to changes: {look['earlier_looks_that_led_to_changes']}.")
    if trust:
        out.append(f"- Saved judgements were trusted although the checks or the renderer had changed since (--trust-saved-judgements). Why: {trust['why']}. Scenes: {', '.join(trust['scenes'])}.")
    if ls.process.get("remarks_on_earlier_versions"):
        out.append(f"- {ls.process['remarks_on_earlier_versions']} small remarks from an earlier look are about scenes that have changed since. They may or may not be dealt with and are not counted below.")
    if ls.process.get("pace_checks"):
        out.append("- Drawing pace was checked (--pace-checks).")
    return [*out, ""] if len(out) > 1 else []


def rates(tl):
    """Counted the way the source videos were measured: new ink grouped into episodes with gaps up to 0.6 s; morphs separately."""
    minutes = sum(s["duration"] for s in tl["scenes"]) / FPS / 60
    new = moved = 0
    active, durs, order = 0, [], []
    for s in with_start(tl["scenes"]):
        build, every = activity(s)
        ep = merge(build, 0.6 * FPS)
        new += len(ep)
        durs += [(b - a) / FPS for a, b in ep]
        moved += sum(m for _, _, m in moves_of(s))
        active += sum(b - a for a, b in merge(every, 0))
        order += [m["color"] for m in sorted((m for m in s["marks"] if m["start"] is not None and m["start"] >= 0), key=lambda m: m["start"])]
    durs.sort()
    return {"minutes": round(minutes, 2), "new_elements_per_min": round(new / minutes, 1), "morphs_per_min": round(moved / minutes, 1),
            "element_build_s": round(durs[len(durs) // 2], 2) if durs else None, "motion_fraction": round(active / FPS / 60 / minutes, 2),
            "pen_switches_per_min": round(sum(a != b for a, b in pairwise(order)) / minutes, 1), "wpm": tl["stats"]["wpm"]}


def rate_table(ls, r):
    """Rendered against measured, with whether it falls inside the teacher's own range."""
    return {k: {"rendered": r[k], "teacher_median": t[0], "teacher_range": t[1:], "in_range": r[k] is not None and t[1] <= r[k] <= t[2]}
            for k, t in ls.target.items() if k != "pen_switches_per_min" or ls.drawn}


def loudness(f):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(f), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    return json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])


def normalise(ls):
    """render.ts masters the MP4 itself since 27 Dec; this only steps in if the result is off target."""
    raw, out = ls.out / "lesson_raw.mp4", ls.out / "lesson.mp4"
    m = loudness(out)
    if abs(float(m["input_i"]) + 16) <= 0.7 and float(m["input_tp"]) <= -1:
        return {"by": "render.ts", "after": [m["input_i"], m["input_tp"]]}
    shutil.move(out, raw)
    af = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
          f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-c:v", "copy", "-af", af, "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)], check=True)
    a = loudness(out)
    return {"by": "loudnorm here", "before": [m["input_i"], m["input_tp"]], "after": [a["input_i"], a["input_tp"]]}



def hand_edits(ls, plan, pics, scenes):
    """Scenes that are not exactly what the model answered (after expansion) or, for a question, what the plan says. Replies are looked up in the cache."""
    replies = {jload(f)["text"] for f in (ls.root / "cache").glob("*.json")}
    sketches = {p["name"]: p for p in pics.values() if p.get("strokes")}
    side, out = "left", []
    for s, sc in zip(plan["scenes"], scenes, strict=True):
        if s["checkpoint"]:
            same = question_scene(ls, s, side) == sc
            side = "right" if side == "left" else "left"
        else:
            raw = jload(ls.state / "scenes" / f"{s['id']}.json")["raw"]
            rep = parse_json(raw)
            marks, events = expand(ls, rep, sketches)
            same = raw in replies and build_scene(ls, s, rep, marks, events) == sc
        if not same:
            out.append(s["id"])
    return out


def write_changes(ls, facts, script, notes, edited, defects, weak=(), must=None):
    lines = [f"# Changes to the writer's text ({ls.title})", "", f"Source: `{script['path']}`, written by `{script['model'] or 'unknown'}`, narrated whole.", "",
             f"Factual edits: {len(facts['edits'])}.", ""]
    for e in facts["edits"]:
        lines += [f"- Before: {e['quote']}", f"  After: {e['replacement']}", f"  Why: {e['problem']}", f"  Source: {e['source']}", ""]
    if notes:
        lines += ["Notes supplied from outside and put to the checker one by one:", *[f"- ({n['source']}) {n['note']}" for n in notes], ""]
    lines += [f"Stumbles removed for the synthetic voice (fixed rule; captions show the spoken text): {len(facts['smoothed'])}.",
              *[f"- \"...{c['before']}...\" -> \"...{c['after']}...\"" for c in facts["smoothed"]], "",
              f"Character replacements for the voice: {facts['characters'] or 'none'}.", ""]
    if edited is None:
        lines += ["**Not finished: the scenes have not all been made and checked, so there is no video and no verdict yet.**", ""]
    else:
        lines += [f"Hand edits to the scene spec (final spec compared with the stored replies): {len(edited)}{' in ' + ', '.join(edited) if edited else ''}.",
                  "This covers the scenes' JSON only, not directions given to the model or changes to the saved state; those are listed next.", ""]
        f = ls.root / "manual_changes.json"
        by_hand = jload(f).get(ls.state.name, []) if f.exists() else []
        lines += [f"Done by a person or agent outside the program: {len(by_hand)}.", *[f"- {x}" for x in by_hand], ""]
        lines += process_lines(ls)
        lines += [f"Unresolved defects: {len(defects)}.", *[f"- {d['scene']} ({d['stage']}): {d['what']}" for d in defects], ""]
        lines += [f"Known weak points, left open: {len(weak)}.", *[f"- {d['scene']} ({d['stage']}): {d['what']}" for d in weak], ""]
        skipped = [(k, it) for k, items in (must or {}).items() for it in items if it["how"] == "skip"]
        lines += [f"Said but on purpose not shown: {len(skipped)}.", *[f"- {k}: {it['thing']}: {it['because']}" for k, it in skipped], ""]
        said = ls.process.get("remarks_on_the_plan") or []
        lines += [f"Remarks on the plan, made before anything was drawn and passed to the scene writer: {len(said)}. Nobody checked one by one whether the drawing follows them.",
                  *[f"- {d['scene']}: {d['what']}" for d in said], ""]
    (ls.out / "CHANGES.md").write_text("\n".join(lines))


def report_defects(ls, defects, weak=()):
    """Put what is still wrong into gate_report.json; a lesson with a serious defect does not pass."""
    f = ls.out / "gate_report.json"
    rep = jload(f) if f.exists() else {"exports": []}
    jdump(f, {**rep, "pass": bool(rep.get("pass")) and not defects, "unresolved_defects": defects, "weak_points": list(weak), "how_checked": ls.process})


def stage_final(ls, scenes, length, defects=(), allow=False, weak=()):
    """Refuses a lesson with unresolved serious defects unless told otherwise, then gate, web page and MP4."""
    supersede(ls, "a new version is being built")
    if defects and not allow:
        (ls.out / "gate_report.json").unlink(missing_ok=True)
        report_defects(ls, list(defects), weak)
        raise SystemExit(f"{len(defects)} serious defects survived every round (see {ls.out / 'CHANGES.md'}):\n" + "\n".join(f"- {d['scene']}: {d['what'][:300]}" for d in defects))
    jdump(ls.root / "style_packs" / f"{ls.pack}.json", ls.look)
    jdump(ls.root / "scenes" / f"{ls.pack}.json", spec_of(ls, scenes))
    r = node(ls, "scripts/gate.ts", "--run", ls.run, "--pack", ls.pack, "--length", length, check=False)
    if not (ls.out / "gate_report.json").exists():
        raise RuntimeError(r.stdout[-1000:] + r.stderr[-1000:])
    rep = jload(ls.out / "gate_report.json")
    ls.log("gate: " + r.stdout.strip()[:1500])
    passed = rep["pass"]
    if ls.pace:
        known = {d["what"] for d in defects}
        slow = [{"scene": "whole lesson", "stage": "drawing pace", "what": t} for t in pace_off(ls, rep["exports"][0]["pace"]["like_measure_look"]) if t not in known]
        defects = [*defects, *slow]
        if slow and not allow:
            report_defects(ls, defects, weak)
            raise SystemExit("the drawing pace is not the teacher's:\n" + "\n".join(f"- {d['what']}" for d in slow))
    report_defects(ls, list(defects), weak)
    if not passed:
        bad = sorted({f["scene"] for e in rep["exports"] for f in e["failures"]})
        raise SystemExit(f"gate fails in {bad}; see {ls.out / 'gate_report.json'}")
    node(ls, "scripts/loudness.ts", "--run", ls.run)
    node(ls, "scripts/build_web.ts", "--run", ls.run, "--pack", ls.pack)
    r = node(ls, "scripts/render.ts", "--run", ls.run, "--pack", ls.pack)
    ls.log(r.stdout.strip().splitlines()[-1])
    loud = normalise(ls)
    if is_draft(ls, scenes):
        mark_draft(ls)
    got = rates(tool(ls, "timeline", ls.run, ls.pack, "video"))
    planned, draft, measured = rate_table(ls, got), is_draft(ls, scenes), measure(ls)
    stats = {**({"DRAFT_VOICE": "rates, pace and timings are provisional until the real voice is recorded"} if draft else {}), "planned_rates": planned,
             "planned_rates_are": "counted from the compiled timeline; the numbers to quote are those in measured.json, measured on the MP4 like the teacher's own videos",
             "planned_motion_fraction": got["motion_fraction"], "voice_speed": ls.speed, "loudness": loud, "seconds": rep["exports"][0]["seconds"]}
    jdump(ls.out / "stats.json", stats)
    off = out_of_range(measured, planned)
    report_defects(ls, list(defects), [*weak, *off])
    if (ls.out / "CHANGES.md").exists():
        with open(ls.out / "CHANGES.md", "a") as f:
            f.write(style_text(measured, off))
    ls.log(json.dumps(stats))
    return stats


def measure(ls):
    """The finished MP4 measured with the code that measured the teacher's videos: the rows of measured.json, or None if that did not work."""
    film, link = next(iter(sorted(ls.out.glob("lesson*.mp4"))), None), ls.out / "lesson.mp4"
    (ls.out / "measured.json").unlink(missing_ok=True)  # the last one was about another file
    if not film:
        return None
    if film != link:
        link.symlink_to(film.name)
    try:
        native = ["--python", "cpython-3.12-macos-aarch64-none"] if sys.platform == "darwin" else []
        r = subprocess.run(["uv", "run", "--no-sync", *native, "remotion/scripts/measure_look.py", "--run", ls.run, "--pack", ls.out.name, "--teacher", ls.teacher],
                           cwd=ROOT, capture_output=True, text=True, timeout=900)
        if r.returncode == 0:
            return jload(ls.out / "measured.json")["rows"]
        ls.log(f"the MP4 could not be measured: {r.stderr.strip()[-300:]}")
    except (OSError, subprocess.TimeoutExpired) as e:
        ls.log(f"the MP4 could not be measured: {e}")
    finally:
        if film != link:
            link.unlink(missing_ok=True)
    return None


def out_of_range(measured, planned):
    stage_ = "measured on the MP4" if measured else "planned, from the timeline"
    return [{"scene": "whole lesson", "stage": stage_, "what": f"{k.replace('_', ' ')}: {v['rendered']}, the teacher's range is {v['teacher_range'][0]} to {v['teacher_range'][1]}"}
            for k, v in (measured or planned).items() if v["in_range"] is False]


def style_text(measured, off):
    how = "measured on the MP4 (measured.json)" if measured else "PLANNED, counted from the timeline: the MP4 has not been measured"
    return f"\nStyle numbers out of the teacher's range, {how}: {len(off)}.\n" + "".join(f"- {d['what']}\n" for d in off)


def is_draft(ls, scenes):
    return any(audio(ls, s["id"]).get("voice_id") == DRAFT for s in scenes)


def mark_draft(ls):
    """A lesson with the stand-in voice says so in its file names and on its picture. The final build writes lesson.mp4 and lesson.html again."""
    for f in ls.out.glob("lesson_DRAFT_VOICE.*"):
        f.unlink()
    (ls.root / "state" / "raster").mkdir(parents=True, exist_ok=True)
    label = ls.root / "assets" / "img" / "draft_label.svg"
    label.parent.mkdir(parents=True, exist_ok=True)
    label.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 36"><text x="14" y="26" font-family="sans-serif" font-weight="700" font-size="22" fill="#ffffff">DRAFT VOICE</text></svg>')
    tool(ls, "raster", f"{ls.root}/assets/#cc0000", label)  # this ffmpeg build cannot write text itself
    label.unlink()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ls.out / "lesson.mp4"), "-i", str(ls.root / "state" / "raster" / "draft_label.png"),
                    "-filter_complex", "overlay=0:H-h", "-crf", "18", "-c:a", "copy", str(ls.out / "lesson_DRAFT_VOICE.mp4")], check=True)
    (ls.out / "lesson.mp4").unlink()
    page = ls.out / "lesson.html"
    label = '<div style="position:fixed;left:0;bottom:0;z-index:9999;background:#c00;color:#fff;font:700 13px sans-serif;padding:4px 10px">DRAFT VOICE</div>'
    (ls.out / "lesson_DRAFT_VOICE.html").write_text(re.sub(r"(<body[^>]*>)", lambda m: m[1] + label, page.read_text(), count=1))
    page.unlink()


def rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def blend(front, back, opacity):
    return "#" + "".join(f"{round(a * opacity + b * (1 - opacity)):02x}" for a, b in zip(rgb(front), rgb(back), strict=True))


def contrast(a, b):
    def lum(h):
        v = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb(h)]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def deepen(look):
    """The whole question slide is in the current pen's colour, and wrong options are shown at 83%: a palette made without that in mind may be too pale.
    Moves such a colour away from the background until it can be read. Returns {role: [before, after]}."""
    bg, out = look["canvas"]["background"], {}
    away = "#000000" if contrast(bg, "#000000") > contrast(bg, "#ffffff") else "#ffffff"
    for c in look["canvas"]["palette"]:
        was = c["hex"]
        while contrast(blend(c["hex"], bg, 0.83), bg) < 4.6 and c["role"] != "muted" and c["hex"] != away:
            c["hex"] = blend(c["hex"], away, 0.97)
        if c["hex"] != was:
            out[c["role"]] = [was, c["hex"]]
    return out


def reskin(ls, name, canvas, pics, scenes):
    """The same words, scenes and measured behaviour on another canvas. No model calls. Returns the new lesson and its scenes."""
    alt = Lesson(ls.run, name, ls.teacher, ls.title, ls.look_path, canvas=canvas, speed=ls.speed, ids=ls.prefix)
    alt.log(f"palette colours deepened to stay readable: {deepen(alt.look) or 'none'}")
    img = alt.pack.replace("-", "_")  # a hyphen in a picture key means "minus" to the renderer
    colors = {c["role"]: c["hex"] for c in alt.look["canvas"]["palette"]}
    for p in pics.values():
        (alt.root / "assets" / "img" / f"{img}_{p['name']}.svg").write_text(strokes_svg({"strokes": p["strokes"]}, p["box"], colors))
    scenes = json.loads(json.dumps(scenes))
    for s in scenes:
        for m in s["props"].get("marks", []):
            if m["kind"] == "picture":
                m["image"] = f"{img}_" + m["image"].removeprefix(f"{ls.prefix}_")
        if s["template"] == "checkpoint" and "image" in s["props"]:
            s["props"]["image"] = f"{img}_" + s["props"]["image"].removeprefix(f"{ls.prefix}_")
    return alt, scenes


STAGES = ("facts", "plan", "pictures", "tts", "final")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="folder under runs/; the spend caps are per run")
    ap.add_argument("--name", required=True, help="this lesson's folder in the run")
    ap.add_argument("--script", required=True, type=Path)
    ap.add_argument("--teacher", required=True, help="folder under profiles/ with the measurements to follow")
    ap.add_argument("--look", required=True, type=Path, help="style pack JSON")
    ap.add_argument("--title", required=True)
    ap.add_argument("--speed", type=float, default=1.0, help="voice speed, 0.7 to 1.2")
    ap.add_argument("--draft-voice", action="store_true", help="macOS stand-in voice for scenes not recorded yet; for building only")
    ap.add_argument("--until", default="final", choices=STAGES)
    ap.add_argument("--length", default="120-300", help="accepted MP4 length in seconds")
    ap.add_argument("--reskin", help="after the lesson is made, render it again under this name on the --canvas palette (drawn looks only)")
    ap.add_argument("--canvas", type=Path, help="style pack whose canvas --reskin takes")
    ap.add_argument("--skip-look", action="store_true", help="leave out the paid look at the whole lesson; say so wherever the result is described")
    ap.add_argument("--trust-saved-judgements", metavar="WHY", default="", help="reuse saved scenes although the checks or the renderer changed; the reason is written into the reports")
    ap.add_argument("--pace-checks", action="store_true", help="looks with a hand, a pointer and a scrolling board: plan and check the teacher's drawing pace (few boards, little ink, pointing, questions on the board)")
    ap.add_argument("--board-report", action="store_true", help="only print the board plan and ink budgets --pace-checks would ask for, from the saved plan; no model calls, builds nothing")
    ap.add_argument("--pace-report", action="store_true", help="only print how the finished lesson scores on the drawing pace; no model calls, builds nothing")
    ap.add_argument("--allow-defects", action="store_true", help="finish even if a serious defect is unresolved; it is still listed")
    args = ap.parse_args()
    if WRITER == JUDGE:
        ap.error("LM_WRITER_MODEL and LM_JUDGE_MODEL must differ")
    if bool(args.reskin) != bool(args.canvas):
        ap.error("--reskin and --canvas go together")
    if not 0.7 <= args.speed <= 1.2:
        ap.error("--speed must be from 0.7 to 1.2")
    ls = Lesson(args.run, args.name, args.teacher, args.title, args.look.resolve(), speed=args.speed)
    if (args.pace_checks or args.board_report) and not ls.can_pace:
        ap.error("the drawing pace needs a look with a hand, a pointer and a scrolling board")
    if args.pace_report or args.board_report:
        (pace_report if args.pace_report else board_report)(ls)
        return
    ls.trust, ls.pace = args.trust_saved_judgements.strip(), args.pace_checks
    if ls.pace:
        ls.process["pace_checks"] = True
    if args.reskin:
        jdump(ls.state / "twins.json", [args.reskin])
    runmeta.start(ls.root, args, {"storyboard": WRITER, "judge": JUDGE})
    stop = STAGES.index(args.until)
    script = {**read_script(args.script), "path": str(args.script)}
    known = ls.root / "known_issues.json"
    notes = jload(known).get(args.name, []) if known.exists() else []
    facts = stage(ls.state / "facts.json", digest(script["text"], script["facts"], script["model"], notes, FACTS_SYSTEM, WRITER, JUDGE), anew(ls, "the script or its fact check changed", lambda: stage_facts(ls, script, notes)))
    rep = ls.out / "gate_report.json"
    if not rep.exists() or "superseded" in jload(rep):
        write_changes(ls, facts, script, notes, None, [])
    jdump(ls.root / "style_packs" / f"{ls.pack}.json", ls.look)
    if stop < 1:
        return
    plan = stage(ls.state / "plan.json", digest(facts["text"], plan_system(ls, facts["text"]), QUIZ_SYSTEM, WRITER, JUDGE), anew(ls, "the plan is being made again", lambda: stage_plan(ls, facts["text"])))
    if stop < 2:
        return
    if stop < 4:
        stage_pictures(ls, plan)
    if stop < 3:
        return
    stage_tts(ls, plan, args.draft_voice)
    if stop < 4:
        return
    pics, scenes, defects = make_lesson(ls, plan, not args.skip_look)
    edited, weak = hand_edits(ls, plan, pics, scenes), weak_points(ls, plan, scenes)
    must = jload(ls.state / "must.json")["result"]
    write_changes(ls, facts, script, notes, edited, defects, weak, must)
    stage_final(ls, scenes, args.length, defects, args.allow_defects, weak)
    if args.reskin and ls.drawn:
        alt, scenes = reskin(ls, args.reskin, args.canvas, pics, scenes)
        alt.process = ls.process
        write_changes(alt, facts, script, notes, edited, defects, weak, must)
        stage_final(alt, scenes, args.length, defects, args.allow_defects, weak)


if __name__ == "__main__":
    sys.exit(main())
