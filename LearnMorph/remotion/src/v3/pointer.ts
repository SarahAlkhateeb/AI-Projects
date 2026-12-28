/**
 * The resting pen: where it is on every frame of a scene when it is not drawing. Used only by packs with `behaviour.pointer`.
 * It rides to whatever is being talked about (the mark an event targets, or the written word being spoken), traces it, and
 * waits at the start of the next stroke. Driven by the compiled anchor frames and word timings; nothing is authored per lesson.
 */
import { getPointAtLength } from "@remotion/paths";
import type { Mark } from "./schema";
import type { Geo, MarkTL, TimedEvent } from "./kit";
import { inSight } from "./board";

export type PointerMeta = { /** Pen position on the first and last frame, so it never jumps between scenes. */ enter: [number, number]; exit: [number, number]; /** The scene names the mark it ends on (`rest_at`): go there early enough to be seen resting. */ settle?: boolean; words: { frame: number; text: string }[] };
type Pt = [number, number];

const LOOK_AHEAD = 14, /** frames before the cut */ SETTLE = 30, ARRIVE_EARLY = 8, CYCLE = 150, /** longest rest in frames: the gate allows 2 s */ MAX_REST = 45, /** frames a rest needs before it is seen as one */ LAG = 12, /** closer than this to where it is going, the pen has arrived */ NEAR = 60, TEXT_PX_S = 260, SHAPE_PX_S = 420, HOLD_PX_S = 60, GAIN = 0.24, MAX_STEP = 75;
const STOP = new Set("the and for you your its this that then there with from into what why how one two has have some both each".split(" "));
export const stem = (w: string) => w.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "").replace(/(?<=\w{3})s$/, "");

/** Where a pen would start on a mark, from its props alone (the compiler has no lettering geometry). */
export function markStart(m: Mark): Pt {
  switch (m.kind) {
    case "text": { const w = m.text.length * m.size * 0.5; return [m.anchor === "middle" ? m.x - w / 2 : m.anchor === "end" ? m.x - w : m.x, m.y]; }
    case "path": { const n = m.d.match(/-?\d+(\.\d+)?/g) ?? []; return [Number(n[0] ?? 960), Number(n[1] ?? 540)]; }
    case "ellipse": return [m.cx - m.rx, m.cy];
    case "hinge": return m.at as Pt;
    case "line": case "arrow": case "brace": return m.from as Pt;
    default: return [m.x, m.y];
  }
}
/** Where the pen ends a scene that names a mark to rest at. */
export const restPoint = (m: Mark): Pt => (m.kind === "picture" ? [m.x + m.w / 2, m.y + m.h / 2] : markStart(m));
const tip = (g: Geo, end: boolean): Pt | null => { const s = g.strokes[end ? g.strokes.length - 1 : 0]; const q = s && getPointAtLength(s.d, end ? s.len : 0); return q ? [q.x, q.y] : null; };

/** The line the pen follows while pointing at a mark: under a word, along a shape. */
function trace(m: Mark, g: Geo, textWidth: (m: Extract<Mark, { kind: "text" }>) => number): Pt[] {
  if (m.kind === "text") { const w = textWidth(m); const x0 = m.anchor === "middle" ? m.x - w / 2 : m.anchor === "end" ? m.x - w : m.x; const y = m.y + m.size * 0.16; return [[x0, y], [x0 + w, y]]; }
  if (m.kind === "picture") return [[m.x + m.w * 0.3, m.y + m.h * 0.5], [m.x + m.w * 0.7, m.y + m.h * 0.5]];
  const outline = g.strokes.filter((s) => s.opacity === 1); const step = Math.max(40, outline.reduce((n, s) => n + s.len, 0) / 80); const out: Pt[] = [];
  for (const s of outline) for (let l = 0; l <= s.len; l += step) { const q = getPointAtLength(s.d, l); if (q) out.push([q.x, q.y]); }
  return out.length ? out : [markStart(m)];
}
/** One spot on a mark, with just enough play that the hand is alive. */
function spot(m: Mark, pts: Pt[]): Pt[] { const [x, y] = m.kind === "text" || m.kind === "picture" ? [(pts[0][0] + pts[1][0]) / 2, pts[0][1]] : pts[0]; return [[x, y], [x + 30, y + 8]]; }
/** Default length of a `point` event, in seconds. */
export const POINT_S = 2;
/** Point `a` px along the polyline, going back and forth. */
function along(pts: Pt[], a: number): Pt {
  const seg = pts.slice(1).map((p, i) => Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1])); const L = seg.reduce((x, y) => x + y, 0); if (L < 1) return pts[0];
  let r = a % (2 * L); if (r > L) r = 2 * L - r;
  for (let i = 0; i < seg.length; i++) { if (r <= seg[i]) { const u = seg[i] ? r / seg[i] : 0; return [pts[i][0] + (pts[i + 1][0] - pts[i][0]) * u, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * u]; } r -= seg[i]; }
  return pts[pts.length - 1];
}

export function pointerTrack(a: { from: number; duration: number; fps: number; share: number; meta: PointerMeta; /** A question is open until this frame: the pen must not drift towards anything that comes after it. */ secretUntil?: number; marks: Mark[]; geos: Record<string, Geo>; tl: Record<string, MarkTL>; events: TimedEvent[]; penDrawn: (m: Mark) => boolean; textWidth: (m: Extract<Mark, { kind: "text" }>) => number; /** Filled with the frames the pen is on its mark, per `point` event (in order). */ pointed?: number[] }) {
  const { marks, tl, geos, duration, fps, meta } = a; const byId = new Map(marks.map((m) => [m.id, m]));
  const spans = marks.filter((m) => a.penDrawn(m) && tl[m.id] && tl[m.id].start >= 0).map((m) => ({ id: m.id, start: tl[m.id].start, end: tl[m.id].start + tl[m.id].dur })).sort((x, y) => x.start - y.start);
  const targets: { frame: number; id: string }[] = spans.map((s) => ({ frame: s.end, id: s.id })); const seen: Record<string, number> = {};
  for (const e of a.events) if ((e.action === "emphasize" || e.action === "swing") && byId.has(e.target)) { const k = `${e.action}${e.frame}`; const i = seen[k] ?? 0; seen[k] = i + 1; if (i < 3) targets.push({ frame: e.frame + i * 24, id: e.target }); }
  const written = marks.flatMap((m) => (m.kind === "text" ? [{ id: m.id, words: m.text.split(/\s+/).map(stem).filter((w) => w.length > 2 && !STOP.has(w)) }] : []));
  for (const w of meta.words) { const s = stem(w.text); for (const t of written) if (t.words.includes(s)) targets.push({ frame: w.frame, id: t.id }); }
  const points = a.events.filter((e) => e.action === "point" && byId.has(e.target)); a.pointed?.push(...points.map(() => 0));
  for (const e of points) targets.push({ frame: e.frame, id: e.target });
  targets.sort((x, y) => x.frame - y.frame);
  const visible = (id: string, f: number) => { const t = tl[id]; return !!t && inSight(byId.get(id)!) && f >= t.start + t.dur && (t.erase === undefined || f < t.erase || (a.secretUntil !== undefined && f <= a.secretUntil && t.erase > a.secretUntil - 12)); }; // stay by the "Think" hint as it goes, instead of crossing the options
  const traces: Record<string, Pt[]> = {}; const rest = a.share >= 1 ? 0 : Math.min(MAX_REST, Math.round(CYCLE * (1 - a.share)) + LAG);
  const cycle = rest < MAX_REST ? CYCLE : Math.round((MAX_REST - LAG) / (1 - a.share)); const move = cycle - rest; const out: Pt[] = [];
  let p: Pt = [...meta.enter]; let run = 0; let cur = "";
  /** The point event in force: the latest one called for, until its time is up. */
  const pointAt = (f: number) => { let k = -1; points.forEach((e, i) => { if (f >= e.frame - ARRIVE_EARLY && f < e.frame + (e.for_s ?? POINT_S) * fps && visible(e.target, f) && !(a.secretUntil !== undefined && f <= a.secretUntil && e.frame >= a.secretUntil)) k = i; }); return k; };
  for (let f = 0; f < duration; f++) {
    const now = spans.find((s) => f >= s.start && f < s.end);
    if (now) { p = tip(geos[now.id], true) ?? p; cur = ""; out.push(p); continue; }
    const secret = (frame: number) => a.secretUntil !== undefined && f <= a.secretUntil && frame >= a.secretUntil; // <=: the web lesson stops on this very frame
    const next = spans.find((s) => s.start > f && s.start - f <= LOOK_AHEAD && !secret(s.start)); let goal: Pt = p;
    if (next) goal = tip(geos[next.id], false) ?? markStart(byId.get(next.id)!);
    else if (f >= duration - (meta.settle ? SETTLE : LOOK_AHEAD)) goal = meta.exit;
    else {
      let t: { id: string } | undefined; for (const c of targets) if (c.frame - ARRIVE_EARLY <= f && !secret(c.frame) && visible(c.id, f)) t = c;
      const k = pointAt(f); const hold = k >= 0 && points[k].how === "hold"; const id = k >= 0 ? points[k].target : t?.id ?? ""; const key = k >= 0 ? `${k}>${id}` : id; if (key !== cur) { cur = key; run = 0; }
      const m = byId.get(id); let pts: Pt[] = m ? (traces[id] ??= trace(m, geos[id], a.textWidth)) : [[meta.enter[0], meta.enter[1]], [meta.enter[0] + 90, meta.enter[1] + 24]];
      if (m && hold) pts = spot(m, pts);
      const moving = (a.from + f) % cycle < move; if (moving) run += (hold ? HOLD_PX_S : m && m.kind !== "text" ? SHAPE_PX_S : TEXT_PX_S) / fps;
      goal = along(pts, run); if (!moving && Math.hypot(goal[0] - p[0], goal[1] - p[1]) < NEAR) goal = p; // a hand stops dead
      if (k >= 0 && a.pointed && Math.hypot(goal[0] - p[0], goal[1] - p[1]) < NEAR + 30) a.pointed[k]++;
    }
    const d: Pt = [(goal[0] - p[0]) * GAIN, (goal[1] - p[1]) * GAIN]; const n = Math.hypot(...d); const k = n > MAX_STEP ? MAX_STEP / n : 1;
    p = [p[0] + d[0] * k, p[1] + d[1] * k];
    const u = Math.max(0, Math.min(1, (f - (duration - 11)) / 10)); const w = u * u * (3 - 2 * u);
    out.push(w > 0 ? [p[0] + (meta.exit[0] - p[0]) * w, p[1] + (meta.exit[1] - p[1]) * w] : p);
  }
  return out;
}
