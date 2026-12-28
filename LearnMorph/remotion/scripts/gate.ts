/**
 * Deterministic layout gate. No model calls, no network: same spec + audio in, same report out.
 *   npx tsx scripts/gate.ts --run proto1                       # every pack in runs/<run>/scenes, both exports
 *   npx tsx scripts/gate.ts --run proto1 --pack digital-blackboard --mode video --debug /tmp/frames
 * It renders two frames per second of every scene (plus the last one) with the real composition, reads back what is on screen (boxes, sizes, colours,
 * sampled stroke points) and the pixels behind every word, and fails on:
 *   off_canvas   text outside the safe area, or a box/stroke outside the canvas
 *   cut          a picture whose drawing is cut off by its box (a crop, a zoom or a rounded corner); photos and filled panels may be cropped
 *   overflow     a label that does not fit inside the shape it sits on
 *   overlap      text over text, over a picture/block, or crossed by a line it is not declared "on"
 *   contrast     below 4.5:1, any size, against the actual pixels behind it
 *   font         under 28 px at 1080p (handwriting is measured by cap height, scaled to the same optical size)
 *   words        more than 12 words on screen; a question written on the board is counted apart from them, up to 16 (prompt, options and "Think")
 *   no_picture   words on screen with no picture, shape or line
 *   empty        nothing on screen for more than 0.7 s at the start of a scene
 *   thin         more than 1 s into a scene, the only thing on screen is one line, or words alone
 *   frozen       more than 4 s of narration during which the picture does not change
 *   unfinished   something still being drawn when the scene ends or a question pauses
 *   anchor       an anchor phrase that is not verbatim (exactly once) in the narration
 *   spec         any schema error, unknown prop, missing asset or dangling target (nothing is rendered until these are fixed)
 *   sync         a visual event more than 0.3 s from its spoken anchor
 *   lag          packs with behaviour.hand: the pen finishes something more than 2.2 s after the next thing is called for
 *   length       MP4 outside the target length (--length 120-180 by default; the short cut used 60-90)
 * Packs with behaviour.hand also get `pace` (drawing pace, from the compiled timeline; see src/v3/pace.ts). It is a measurement: nothing fails on it.
 * On a long board, what has scrolled out of sight is not checked; a word must be wholly in or wholly out of the picture.
 * Exit code 1 if anything fails. Report: runs/<run>/<pack>/gate_report.json
 */
import fs from "node:fs";
import path from "node:path";
import { PNG } from "pngjs";
import { HEAD_S, imageKeys, wordsOf, type Compiled, type CompiledScene } from "../src/v3/compile";
import { isQuestionWord } from "../src/v3/board";
import { SCROLL_AT } from "../src/v3/kit";
import { drawingPace } from "../src/v3/pace";
import { args, assetsDir, compileRun, loadSpec, runDir, writeJson } from "./lib";
import { openSession, type Session } from "./remotion";

export const LIMITS = {
  safe_margin_px: 40, min_font_px: 28, contrast: 4.5, max_words: 12, /** a question written on the board, on its own */ max_question_words: 16, max_event_offset_s: 0.3, max_empty_s: 0.7, min_s: 120, max_s: 180, samples_per_s: 2,
  max_still_s: 4, /** share of the canvas that must differ between two samples to count as a visual change */ min_change: 0.0008, thin_after_s: 1, /** how far a drawing may reach past the edge of its box: antialiasing only */ max_cut_px: 1,
  /** packs with behaviour.hand: the pen may run 2 s behind; a little more is rounding */ max_hand_lag_s: 2.2,
  /** packs with behaviour.pointer: the pen never stops for longer than this, think pauses included; the pen is tiny, so the bar for "changed" is lower */ pointer_max_still_s: 2, pointer_min_change: 0.00005,
};
const W = 1920, H = 1080, SCALE = 0.5;

type El = { scene?: string; kind: "text" | "stroke" | "block" | "image" | "pen"; id: string; shape?: string; words?: string; color?: string; size?: number; p: number; anim: boolean; on: string[]; dim: number; bleed: boolean; /** The board has scrolled since it was drawn. */ moved?: boolean; /** hand packs: frames it starts after its anchor, frames it ends after the next anchor */ lag?: [number, number]; /** pictures: px of the drawing beyond its box, percent of it lost */ cut?: { px: number; share: number }; rect: [number, number, number, number]; opacity: number; pts?: number[] };
type Failure = { scene: string; frame: number | null; check: string; detail: string };
type Rect = [number, number, number, number];

const lin = (c: number) => { const s = c / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
const lum = (r: number, g: number, b: number) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
const hexRgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const ratio = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
const inter = (a: Rect, b: Rect) => ({ w: Math.min(a[0] + a[2], b[0] + b[2]) - Math.max(a[0], b[0]), h: Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1]) });
const overlaps = (a: Rect, b: Rect) => { const i = inter(a, b); return i.w > 2 && i.h > 2; };
const inside = (a: Rect, b: Rect, tol = 2) => a[0] >= b[0] - tol && a[1] >= b[1] - tol && a[0] + a[2] <= b[0] + b[2] + tol && a[1] + a[3] <= b[1] + b[3] + tol;
const R = (r: Rect) => `[${r.join(",")}]`;

/** Local frames: two per second, plus the finished scene and, at a checkpoint, the frame it stops on. */
export function sampleFrames(s: CompiledScene, fps: number, scrolls = false): number[] {
  const step = Math.floor(fps / LIMITS.samples_per_s); const end = s.duration - (scrolls && (s.fadeOut || s.scrollOut) ? SCROLL_AT + 1 : 10); /* a page that scrolls away is finished when it starts to move */ const out = new Set<number>([end]);
  for (let f = Math.round(step / 2); f < end; f += step) out.add(f);
  if (s.cp) out.add(s.cp.pauseFrame - 1);
  return [...out].sort((a, b) => a - b);
}
/** Share of pixels that differ clearly between two frames of the same size. */
function changed(a: PNG, b: PNG) {
  let n = 0; for (let i = 0; i < a.data.length; i += 4) if (Math.abs(a.data[i] - b.data[i]) + Math.abs(a.data[i + 1] - b.data[i + 1]) + Math.abs(a.data[i + 2] - b.data[i + 2]) > 60) n++;
  return n / (a.data.length / 4);
}
/** Run `job` over items, a few at a time (each still opens its own tab in one browser). */
async function pool<T, U>(items: T[], n: number, job: (t: T) => Promise<U>): Promise<U[]> {
  const out: U[] = new Array(items.length); let k = 0;
  await Promise.all(Array.from({ length: n }, async () => { while (k < items.length) { const i = k++; out[i] = await job(items[i]); } })); return out;
}

/** Checks that need no rendering. */
function staticChecks(run: string, pack: string, compiled: Compiled): Failure[] {
  const out: Failure[] = []; const { raw } = loadSpec(run, pack);
  for (const sc of raw.scenes) for (const e of sc.events ?? []) if (!String(sc.narration).includes(e.anchor_phrase)) out.push({ scene: sc.id, frame: null, check: "anchor", detail: `anchor phrase "${e.anchor_phrase}" is not in the narration` });
  for (const s of compiled.scenes) for (const e of s.events) {
    const hold = s.cp && e.frame >= s.cp.resumeFrame ? s.cp.holdFrames + (compiled.pack.behaviour?.hand ? Math.round((s.cp.write_s ?? 0) * compiled.fps) : 0) : 0; const off = (e.frame - hold) / compiled.fps - HEAD_S - e.t_anchor;
    if (Math.abs(off) > LIMITS.max_event_offset_s + 1e-6) out.push({ scene: s.id, frame: e.frame, check: "sync", detail: `${e.action} ${e.target} is ${off.toFixed(2)} s from "${e.anchor_phrase}"` });
  }
  // a scene that opens on a bare canvas (not a full-bleed picture, not a continued drawing) must put something on it at once
  for (const s of compiled.scenes) {
    if (s.template === "illustration" || (s.props as { continues?: string }).continues) continue;
    const first = Math.min(...s.events.filter((e) => ["draw", "morph", "show"].includes(e.action)).map((e) => e.frame)) / compiled.fps;
    if (first > LIMITS.max_empty_s) out.push({ scene: s.id, frame: 0, check: "empty", detail: `screen is empty for ${first.toFixed(2)} s before the first picture; anchor it to earlier words` });
  }
  const secs = compiled.durationInFrames / compiled.fps;
  if (compiled.mode === "video" && (secs < LIMITS.min_s || secs > LIMITS.max_s)) out.push({ scene: "*", frame: null, check: "length", detail: `MP4 is ${secs.toFixed(1)} s; wanted ${LIMITS.min_s}-${LIMITS.max_s} s` });
  return out;
}

function checkFrame(s: CompiledScene, frame: number, all: El[], png: PNG, isLast: boolean, fps: number, questions: CompiledScene[]) {
  const penBox = all.find((e) => e.scene === s.id && e.kind === "pen")?.rect; // the resting pen is not content, and its own pixels are not a word's background
  const els = all.filter((e) => e.scene === s.id && e.kind !== "pen"); // the previous scene is still dissolving during the first half second
  const fails: Failure[] = []; const fail = (check: string, detail: string) => fails.push({ scene: s.id, frame, check, detail });
  const away = (e: El) => !!e.moved && (e.rect[1] >= H || e.rect[1] + e.rect[3] <= 0);
  const shown = els.filter((e) => !away(e) && e.opacity >= 0.05 && e.p > 0.02 && e.rect[2] > 0 && e.rect[3] > 0);
  const solid = shown.filter((e) => e.opacity >= 0.5);
  const texts = shown.filter((e) => e.kind === "text"); const pics = shown.filter((e) => e.kind !== "text");
  const M = LIMITS.safe_margin_px; let minContrast = Infinity; let minFont = Infinity;

  const count = (l: El[]) => l.reduce((n, t) => n + wordsOf(t.words ?? "").length, 0); const list = (l: El[]) => l.map((t) => `"${t.words}"`).join(" ");
  const asked = questions.map((q) => texts.filter((t) => isQuestionWord(q.id, q.cp!.options.map((o) => o.id), t.id))); // it may still be in view in later scenes
  for (const l of asked) if (count(l) > LIMITS.max_question_words) fail("words", `${count(l)} words in the question on the board; at most ${LIMITS.max_question_words}: ${list(l)}`);
  const rest = texts.filter((t) => !asked.some((l) => l.includes(t))); const words = count(rest); const questionWords = count(asked.flat());
  if (words > LIMITS.max_words) fail("words", `${words} words on screen: ${list(rest)}`);
  if (texts.length && !pics.length) fail("no_picture", `text only: ${texts.map((t) => `"${t.words}"`).join(" ")}`);
  if (frame > LIMITS.thin_after_s * fps && !els.some((e) => e.bleed) && pics.filter((e) => e.opacity >= 0.3).length < 2 && !pics.some((e) => e.kind === "image" || e.kind === "block" || !["line", "arrow", "hinge"].includes(e.shape ?? "") && e.rect[2] * e.rect[3] > 60000))
    fail("thin", `only ${[...pics, ...texts].map((e) => e.id).join(", ") || "nothing"} on screen ${(frame / fps).toFixed(1)} s into the scene`);
  for (const e of pics) if (!e.bleed && !e.moved && !inside(e.rect, [0, 0, W, H])) fail("off_canvas", `${e.kind} ${e.id} ${R(e.rect)} leaves the canvas`);
  for (const e of pics) if (e.cut && e.cut.px > LIMITS.max_cut_px) fail("cut", `${e.id} is cut off by its box: the drawing reaches ${e.cut.px} px past the edge (${e.cut.share}% of it is lost)`);
  if (s.cp && frame === s.cp.pauseFrame - 1) for (const e of shown) if (e.anim && e.p < 0.999) fail("unfinished", `${e.kind} ${e.id} is still being drawn (${Math.round(e.p * 100)}%) when the question pauses`); // the web lesson freezes here
  if (isLast) for (const e of shown) if (e.anim && e.p < 0.999) fail("unfinished", `${e.kind} ${e.id} is still being drawn (${Math.round(e.p * 100)}%) when the scene ends`);

  for (const t of texts) {
    const name = `"${t.words}" (${t.id})`;
    if (t.moved ? !inside(t.rect, [0, 0, W, H], 0) : false) fail("off_canvas", `${name} ${R(t.rect)} is cut by the edge of the board; scroll it wholly in or wholly out`);
    if (!t.moved && !inside(t.rect, [M, M, W - 2 * M, H - 2 * M], 0)) fail("off_canvas", `${name} ${R(t.rect)} is outside the ${M} px safe area`);
    const size = t.size ?? 0; minFont = Math.min(minFont, size);
    if (size < LIMITS.min_font_px - 0.01) fail("font", `${name} is ${size.toFixed(1)} px; minimum ${LIMITS.min_font_px}`);
    // a label declared "on" a closed shape must fit inside it
    for (const o of t.on) {
      const c = shown.find((e) => e.id === o && e.kind !== "text"); if (!c) continue;
      if (c.shape === "ellipse") {
        const [cx, cy, rx, ry] = [c.rect[0] + c.rect[2] / 2, c.rect[1] + c.rect[3] / 2, c.rect[2] / 2, c.rect[3] / 2];
        const corners = [[t.rect[0], t.rect[1]], [t.rect[0] + t.rect[2], t.rect[1]], [t.rect[0], t.rect[1] + t.rect[3]], [t.rect[0] + t.rect[2], t.rect[1] + t.rect[3]]];
        if (corners.some(([x, y]) => ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 > 1.02)) fail("overflow", `${name} does not fit inside ellipse ${c.id}`);
      } else if (c.kind === "image" && !overlaps(t.rect, c.rect)) continue; // a caption beside its picture
      else if ((c.kind === "block" || c.shape === "rect" || c.kind === "image") && !inside(t.rect, c.rect)) fail("overflow", `${name} ${R(t.rect)} does not fit inside ${c.id} ${R(c.rect)}`);
    }
    if (t.opacity >= 0.5) {
      for (const u of solid) {
        if (u === t || t.on.includes(u.id)) continue;
        if (u.kind === "text") { if (u.id > t.id && overlaps(t.rect, u.rect)) fail("overlap", `${name} overlaps "${u.words}" (${u.id})`); }
        else if (u.kind === "stroke") {
          const [x0, y0, x1, y1] = [t.rect[0] + 4, t.rect[1] + 4, t.rect[0] + t.rect[2] - 4, t.rect[1] + t.rect[3] - 4]; const p = u.pts ?? []; let n = 0;
          for (let i = 0; i < p.length; i += 2) if (p[i] > x0 && p[i] < x1 && p[i + 1] > y0 && p[i + 1] < y1) n++;
          if (n > 0) fail("overlap", `${name} is crossed by line ${u.id}`);
        } else if (!u.bleed && overlaps(t.rect, u.rect)) fail("overlap", `${name} overlaps ${u.kind} ${u.id}`);
      }
    }
    // contrast against the pixels actually behind the word (this frame was rendered with the words hidden)
    if (!t.anim && t.color) {
      const fg = hexRgb(t.color); const a = Math.min(1, t.opacity); const rs: number[] = [];
      const x0 = Math.max(0, t.rect[0]), x1 = Math.min(W - 1, t.rect[0] + t.rect[2]), y0 = Math.max(0, t.rect[1]), y1 = Math.min(H - 1, t.rect[1] + t.rect[3]);
      for (let y = y0; y <= y1; y += 4) for (let x = x0; x <= x1; x += 4) {
        if (penBox && x >= penBox[0] - 4 && x <= penBox[0] + penBox[2] + 4 && y >= penBox[1] - 4 && y <= penBox[1] + penBox[3] + 4) continue;
        const i = (Math.min(png.height - 1, Math.floor(y * SCALE)) * png.width + Math.min(png.width - 1, Math.floor(x * SCALE))) * 4;
        const bg = [png.data[i], png.data[i + 1], png.data[i + 2]]; const mix = fg.map((c, k) => c * a + bg[k] * (1 - a));
        rs.push(ratio(lum(mix[0], mix[1], mix[2]), lum(bg[0], bg[1], bg[2])));
      }
      if (rs.length) {
        rs.sort((p, q) => p - q); const c = rs[Math.floor(rs.length * 0.05)]; minContrast = Math.min(minContrast, c); // 5th percentile: ignores stray pixels, not a busy background
        const need = LIMITS.contrast;
        if (c < need) fail("contrast", `${name} is ${c.toFixed(2)}:1 against its background; needs ${need}:1 at ${size.toFixed(0)} px`);
      }
    }
  }
  return { fails, summary: { frame, t_s: +(frame / 30).toFixed(2), words, ...(questionWords ? { question_words: questionWords } : {}), texts: texts.map((t) => t.words), pictures: pics.length, min_contrast: Number.isFinite(minContrast) ? +minContrast.toFixed(2) : null, min_font_px: Number.isFinite(minFont) ? +minFont.toFixed(1) : null } };
}

async function gateMode(sess: Session, run: string, pack: string, mode: "video" | "web", debug?: string) {
  const { compiled, issues } = compileRun(run, pack, mode);
  if (!compiled) return { mode, pass: false, failures: issues.map((d) => ({ scene: "*", frame: null, check: /anchor_phrase|resume_phrase/.test(d) ? "anchor" : "spec", detail: d })) as Failure[], scenes: [] as unknown[] };
  const failures = staticChecks(run, pack, compiled); const scenes: unknown[] = [];
  const questions = compiled.scenes.filter((s) => s.cp && (s.props as { continues?: string }).continues);
  const comp = await sess.comp("SceneLesson", { lesson: compiled });
  const jobs = compiled.scenes.flatMap((s) => sampleFrames(s, compiled.fps, compiled.pack.behaviour?.board === "scroll").map((lf, k, l) => ({ s, lf, k, last: k === l.length - 1 })));
  const shots = await pool(jobs, 6, async ({ s, lf, k, last }) => {
      const frame = s.from + lf;
      // web export: before the pause nobody has answered; afterwards gate the busiest state (a wrong answer shows tick and cross)
      const wrong = s.cp?.options.find((o) => o.id !== s.cp!.correct)?.id;
      const before = Object.fromEntries(compiled.scenes.filter((q) => q.cp && q.from < s.from).map((q) => [q.id, q.cp!.options.find((o) => o.id !== q.cp!.correct)?.id])); // a verdict on the board stays there
      const interactive = mode === "web" ? { answers: { ...before, ...(s.cp && lf > s.cp.pauseFrame ? { [s.id]: wrong } : {}) } } : undefined;
      const { buffer, logs } = await sess.still(comp, { lesson: compiled, gate: { probe: true, hideText: true }, interactive }, frame, undefined, "png", SCALE);
      const line = logs.find((l) => l.startsWith("LMGATE ")); if (!line || !buffer) throw new Error(`${s.id} frame ${frame}: no probe output`);
      const els = (JSON.parse(line.slice(7)).els as El[]);
      if (debug) { fs.mkdirSync(debug, { recursive: true }); fs.writeFileSync(path.join(debug, `${pack}_${mode}_${s.id}_${k}.png`), buffer); }
      const png = PNG.sync.read(buffer); const sig = els.filter((e) => e.kind === "text").map((e) => `${e.id}:${e.p}:${e.opacity}:${e.color}`).join("|");
      return { s, lf, frame, png, sig, lags: els.filter((e) => e.scene === s.id && e.lag).map((e) => ({ id: e.id, start: e.lag![0], end: e.lag![1] })), ...checkFrame(s, lf, els, png, last, compiled.fps, questions) };
  });
  // stillness: how long the picture stays the same while someone is talking (the silent think-pause does not count)
  let stillFrom = 0; let longest = { s: 0, scene: "", at_s: 0 }; const reported = new Set<number>();
  const pen = !!compiled.pack.behaviour?.pointer; const maxStill = pen ? LIMITS.pointer_max_still_s : LIMITS.max_still_s; const minChange = pen ? LIMITS.pointer_min_change : LIMITS.min_change;
  shots.forEach((q, i) => {
    const p = shots[i - 1]; const silent = !pen && q.s.cp && q.lf >= q.s.cp.pauseFrame && q.lf <= q.s.cp.resumeFrame;
    if (!p || silent || p.sig !== q.sig || changed(p.png, q.png) >= minChange) { stillFrom = q.frame; return; }
    const secs = (q.frame - stillFrom) / compiled.fps; if (secs > longest.s) longest = { s: +secs.toFixed(1), scene: q.s.id, at_s: +(stillFrom / compiled.fps).toFixed(1) };
    if (secs > maxStill && !reported.has(stillFrom)) { reported.add(stillFrom); failures.push({ scene: q.s.id, frame: q.lf, check: "frozen", detail: `nothing has moved since ${(stillFrom / compiled.fps).toFixed(1)} s` }); }
  });
  const seen = new Set<string>(); // the same fault on neighbouring samples is one failure
  for (const q of shots) for (const f of q.fails) { const key = `${f.scene}|${f.check}|${f.detail.replace(/[\d.]+(:1|%| s| px past)|\[[^\]]*\]/g, "")}`; if (!seen.has(key)) { seen.add(key); failures.push(f); } }
  /** Hand packs: the worst delays of a scene, in seconds. `finish`: past the next anchor; `start`: past its own. */
  const handLag = (id: string) => {
    const all = shots.filter((q) => q.s.id === id).flatMap((q) => q.lags); if (!all.length) return undefined;
    const worst = (k: "start" | "end") => { const w = all.reduce((a, b) => (b[k] > a[k] ? b : a)); return { s: +(w[k] / compiled.fps).toFixed(2), id: w.id }; }; return { finish: worst("end"), start: worst("start") };
  };
  let lag = { s: 0, scene: "", id: "" };
  for (const s of compiled.scenes) {
    const l = handLag(s.id); if (!l) continue; if (l.finish.s > lag.s) lag = { s: l.finish.s, scene: s.id, id: l.finish.id };
    if (l.finish.s > LIMITS.max_hand_lag_s) failures.push({ scene: s.id, frame: null, check: "lag", detail: `${l.finish.id} is finished ${l.finish.s} s after the next anchor; allowed ${LIMITS.max_hand_lag_s} s` });
  }
  for (const s of compiled.scenes) scenes.push({ id: s.id, template: s.template, frames: s.duration, ...(compiled.pack.behaviour?.hand ? { hand_lag: handLag(s.id) ?? null } : {}), samples: shots.filter((q) => q.s.id === s.id).map((q) => q.summary) });
  return { mode, pass: failures.length === 0, frames_checked: shots.length, longest_still: longest, ...(compiled.pack.behaviour?.hand ? { max_hand_lag: lag, pace: drawingPace(compiled) } : {}), seconds: +(compiled.durationInFrames / compiled.fps).toFixed(1), stats: compiled.stats, checkpoints: compiled.scenes.filter((s) => s.cp).length, images_used: [...new Set(compiled.scenes.flatMap((s) => imageKeys(s.props)))], failures, scenes };
}

async function main() {
  const a = args(); const run = a.run ?? "proto1";
  const packs = a.pack ? a.pack.split(",") : fs.readdirSync(path.join(runDir(run), "scenes")).filter((f) => f.endsWith(".json")).map((f) => f.replace(/\.json$/, ""));
  if (a.length) [LIMITS.min_s, LIMITS.max_s] = a.length.split("-").map(Number);
  const modes = (a.mode ? a.mode.split(",") : ["video", "web"]) as ("video" | "web")[];
  const sess = await openSession(assetsDir(run)); let bad = 0;
  for (const pack of packs) {
    const exports = []; for (const mode of modes) exports.push(await gateMode(sess, run, pack, mode, a.debug));
    const pass = exports.every((e) => e.pass); if (!pass) bad++;
    const frames = exports.reduce((n, e) => n + ((e as { frames_checked?: number }).frames_checked ?? 0), 0);
    writeJson(path.join(runDir(run), pack, "gate_report.json"), { run, pack, pass, limits: LIMITS, frames_checked: frames, exports });
    console.log(`${pass ? "PASS" : "FAIL"}  ${pack}  (${frames} frames, ${exports.map((e) => `${e.mode}: ${e.failures.length} failures`).join(", ")})`);
    for (const e of exports) for (const f of e.failures) console.log(`  ${e.mode} ${f.scene}${f.frame === null ? "" : ` @${f.frame}`} [${f.check}] ${f.detail}`);
  }
  await sess.close(); process.exit(bad ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
