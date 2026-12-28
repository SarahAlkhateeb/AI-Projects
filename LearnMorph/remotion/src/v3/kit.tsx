/**
 * Shared drawing kit for the v3 templates. One vocabulary of "marks" (text, strokes, sketch shapes, braces, arrows)
 * rendered in the style pack's build mode:
 *   drawn_live -> Rough.js geometry + single-stroke lettering, revealed along its length with a pen cursor
 *   morphed / revealed -> clean geometry and a loaded webfont, eased in as pre-built motion
 * Everything that reaches the screen carries data-lm-* attributes so the layout gate can measure it.
 */
import React, { createContext, useContext, useMemo } from "react";
import { Easing, Img, interpolate, interpolateColors, useCurrentFrame } from "remotion";
import { evolvePath, getLength, getPointAtLength, getSubpaths } from "@remotion/paths";
import rough from "roughjs";
import strokeFont from "./strokeFont.json";
import type { Mark, Role, StylePack } from "./schema";
import { FONT_CLEAN } from "./fonts";
import { pointerTrack, type PointerMeta } from "./pointer";
import type { BoardMark } from "./board";

// ---------- kit (style pack -> rendering decisions)
export type Kit = { pack: StylePack; hex: (r: Role) => string; bg: string; drawn: boolean; fontFamily: string; hideText: boolean; fps: number; assetUrl: (key: string) => string; /** The reserved emphasis colour, if the pack has one. */ watch?: string; /** Frames one element takes to appear, if the pack says so. */ buildFrames?: number; /** Pen speed and thickness, for packs that draw everything by hand. */ hand?: { px_per_s: number; stroke_px: number }; /** The lines of a picture, for packs that draw them. `a&b`: lines both pictures share; `a-b`: lines only the first has. */ drawing: (key: string) => Drawing | undefined };
/** A picture asset as pen lines, in its own coordinates. */
export type Drawing = { w: number; h: number; lines: { d: string; color: string; width: number; opacity: number; fill?: string }[] };
function findDrawing(all: Record<string, Drawing>, key: string): Drawing | undefined {
  const m = key.match(/^(\w+)([&-])(\w+)$/); if (!m) return all[key]; const a = all[m[1]], b = all[m[3]]; if (!a || !b) return undefined;
  const id = (l: Drawing["lines"][number]) => `${l.d}|${l.color}`; const has = new Set(b.lines.map(id)); return { ...a, lines: a.lines.filter((l) => has.has(id(l)) === (m[2] === "&")) };
}
export const KitCtx = createContext<Kit>(null as unknown as Kit);
export const useKit = () => useContext(KitCtx);
export function makeKit(pack: StylePack, fps: number, hideText = false, assetUrl: (key: string) => string = (k) => k, drawings: Record<string, Drawing> = {}): Kit {
  const map = Object.fromEntries(pack.canvas.palette.map((p) => [p.role, p.hex])) as Record<Role, string>;
  return { pack, hex: (r) => map[r] ?? map.ink, bg: pack.canvas.background, drawn: pack.build.mode === "drawn_live", fontFamily: FONT_CLEAN, hideText, fps, assetUrl, watch: map.watch, buildFrames: pack.behaviour?.element_build_s ? Math.round(pack.behaviour.element_build_s * fps) : undefined, hand: pack.build.mode === "drawn_live" ? pack.behaviour?.hand : undefined, drawing: (key) => findDrawing(drawings, key) };
}
/** Where the scene sits in the lesson: needed by the resting pen, and by a board that is being scrolled (`dy`) under it. */
export type SceneInfo = { from: number; pointer?: PointerMeta; secretUntil?: number; dy: number; penHidden: boolean };
export const SceneInfoCtx = createContext<SceneInfo>({ from: 0, dy: 0, penHidden: false });

export const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
export const smooth = (u: number) => { const t = clamp01(u); return t * t * (3 - 2 * t); };
const easeOut = Easing.out(Easing.cubic);
const hash = (s: string) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return ((h >>> 0) % 2147483646) + 1; };
const r1 = (n: number) => Math.round(n * 10) / 10;

// ---------- single-stroke lettering
type Glyph = { adv: number; d: string };
const FONT = strokeFont as unknown as { unitsPerEm: number; capHeight: number; glyphs: Record<string, Glyph> };
/** A stroke font's em is mostly air; this is the size a normal font would need for the same capital height. */
export const strokeEffectivePx = (size: number) => (size * FONT.capHeight) / FONT.unitsPerEm / 0.7;
export function strokeTextWidth(text: string, size: number) {
  let w = 0; for (const ch of text) w += (FONT.glyphs[ch] ?? FONT.glyphs["?"]).adv; return (w * size) / FONT.unitsPerEm;
}
function strokeTextPaths(text: string, x: number, y: number, size: number, anchor: "start" | "middle" | "end") {
  const s = size / FONT.unitsPerEm; const w = strokeTextWidth(text, size);
  let pen = anchor === "middle" ? x - w / 2 : anchor === "end" ? x - w : x; const out: string[] = [];
  for (const ch of text) {
    const g = FONT.glyphs[ch] ?? FONT.glyphs["?"]; const ox = pen; let i = 0;
    if (g.d) out.push(...getSubpaths(g.d.replace(/-?\d*\.?\d+(?:e-?\d+)?/gi, (n) => String(i++ % 2 === 0 ? r1(ox + Number(n) * s) : r1(y - Number(n) * s)))));
    pen += g.adv * s;
  }
  return out;
}

// ---------- geometry
/** `cost` is pen time in px-equivalents: shading lines are scribbled about four times faster than outlines. */
export type Stroke = { d: string; color: string; width: number; len: number; cost: number; opacity: number; fill?: string };
export type Geo = { strokes: Stroke[]; total: number; fill?: { d: string; color: string } };
const gen = rough.generator();

function roughStrokes(drawable: ReturnType<typeof gen.path>, color: string, width: number, fillColor?: string): Stroke[] {
  const out: Stroke[] = [];
  const sets = [...drawable.sets].sort((a, b) => (a.type === "path" ? 0 : 1) - (b.type === "path" ? 0 : 1));
  for (const set of sets) {
    if (set.type === "fillPath") continue; const outline = set.type === "path";
    for (const sub of getSubpaths(gen.opsToPath(set, 1))) {
      const len = getLength(sub); if (len < 1) continue;
      out.push({ d: sub, color: outline ? color : fillColor ?? color, width: outline ? width : Math.max(2.5, width * 0.5), len, cost: outline ? len : len / 4, opacity: outline ? 1 : 0.75 });
    }
  }
  return out;
}
const sub = (a: number[], b: number[]) => [a[0] - b[0], a[1] - b[1]]; const add = (a: number[], b: number[], k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k];
const unit = (v: number[]) => { const l = Math.hypot(v[0], v[1]) || 1; return [v[0] / l, v[1] / l]; };
const P = (p: number[]) => `${r1(p[0])} ${r1(p[1])}`;

function bracePath(from: number[], to: number[], depth: number) {
  const u = unit(sub(to, from)); const n = [u[1], -u[0]]; const L = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const h = depth / 2; const w = Math.min(Math.abs(depth), L / 4); const mid = add(add(from, to), [0, 0]).map((v) => v / 2);
  const a1 = add(add(from, n, h), u, w), m0 = add(add(mid, n, h), u, -w), tip = add(mid, n, depth), m1 = add(add(mid, n, h), u, w), b1 = add(add(to, n, h), u, -w);
  return `M ${P(from)} Q ${P(add(from, n, h))} ${P(a1)} L ${P(m0)} Q ${P(add(mid, n, h))} ${P(tip)} Q ${P(add(mid, n, h))} ${P(m1)} L ${P(b1)} Q ${P(add(to, n, h))} ${P(to)}`;
}
function arrowParts(from: number[], to: number[], bend: number, width: number) {
  const u = unit(sub(to, from)); const n = [u[1], -u[0]]; const ctrl = add(add(from, to).map((v) => v / 2), n, bend);
  const t = unit(sub(to, ctrl)); const size = 16 + width * 2.2; const rot = (v: number[], a: number) => [v[0] * Math.cos(a) - v[1] * Math.sin(a), v[0] * Math.sin(a) + v[1] * Math.cos(a)];
  const l = add(to, rot(t, Math.PI - 0.5), size), r = add(to, rot(t, Math.PI + 0.5), size);
  return { shaft: `M ${P(from)} Q ${P(ctrl)} ${P(to)}`, head: `M ${P(l)} L ${P(to)} L ${P(r)}` };
}
const rectPath = (x: number, y: number, w: number, h: number, r: number) => `M ${x + r} ${y} L ${x + w - r} ${y} Q ${x + w} ${y} ${x + w} ${y + r} L ${x + w} ${y + h - r} Q ${x + w} ${y + h} ${x + w - r} ${y + h} L ${x + r} ${y + h} Q ${x} ${y + h} ${x} ${y + h - r} L ${x} ${y + r} Q ${x} ${y} ${x + r} ${y} Z`;
const ellipsePath = (cx: number, cy: number, rx: number, ry: number) => `M ${cx - rx} ${cy} A ${rx} ${ry} 0 1 1 ${cx + rx} ${cy} A ${rx} ${ry} 0 1 1 ${cx - rx} ${cy} Z`;
const plain = (d: string, color: string, width: number): Stroke[] => getSubpaths(d).map((s) => { const len = getLength(s); return { d: s, color, width, len, cost: len, opacity: 1 }; });

/** Turn one mark into strokes. Deterministic: Rough.js is seeded from the mark id. */
export function markGeometry(m: Mark, kit: Kit, colorOverride?: string): Geo {
  if (!kit.hand) return geometry(m, kit, colorOverride);
  const g = geometry(m, kit, colorOverride); const thin = kit.hand.stroke_px; // one pen thickness (a line meant to be a slab stays one); shading costs what it takes
  const strokes = g.strokes.map((s) => ({ ...s, width: m.kind !== "picture" && s.width > 12 ? s.width : Math.min(s.width, thin), cost: s.width ? s.len : 1 })); return { ...g, strokes, total: strokes.reduce((n, s) => n + s.cost, 0) };
}
const nums = (d: string, f: (n: number, i: number) => number) => { let i = 0; return d.replace(/-?\d*\.?\d+(?:e-?\d+)?/gi, (n) => String(r1(f(Number(n), i++)))); };
/** A picture's lines, fitted into the mark's box. The pack's ink, and any colour the pack does not have, becomes the pen's. */
function pictureStrokes(m: Extract<Mark, { kind: "picture" }>, kit: Kit, color: string): Stroke[] {
  const pic = kit.drawing(m.image); if (!pic) return []; const k = Math.min(m.w / pic.w, m.h / pic.h); const ox = m.x + (m.w - pic.w * k) / 2, oy = m.y + (m.h - pic.h * k) / 2;
  const own = new Set([kit.bg, ...kit.pack.canvas.palette.map((p) => p.hex)].map((c) => c.toLowerCase())); const ink = (c: string) => (own.has(c.toLowerCase()) && c.toLowerCase() !== kit.hex("ink").toLowerCase() ? c : color);
  // a patch (filled, no outline) is what hides the lines behind a shape: it is laid down whole and costs the pen nothing
  return pic.lines.flatMap((l) => (l.width ? getSubpaths : (d: string) => [d])(nums(l.d, (n, i) => (i % 2 ? oy : ox) + n * k)).map((d) => { const len = getLength(d); return { d, color: ink(l.color), width: l.width && Math.max(3, l.width * k), len, cost: len, opacity: l.opacity, ...(l.fill ? { fill: ink(l.fill) } : {}) }; })).filter((s) => s.len >= 1);
}
function geometry(m: Mark, kit: Kit, colorOverride?: string): Geo {
  const color = colorOverride ?? kit.hex(m.color); let strokes: Stroke[] = []; let fill: Geo["fill"];
  if (m.kind === "picture" && kit.hand && !(m as BoardMark).prepared) strokes = pictureStrokes(m, kit, color);
  if (m.kind === "picture") return { strokes, total: 1100 }; // wiped in, about as long as a short label takes to write
  if (m.kind === "hinge") { const a = ((m.start === "open" ? m.open : m.shut) * Math.PI) / 180; return markGeometry({ id: m.id, kind: "line", color: m.color, width: m.width, from: m.at, to: [m.at[0] + Math.cos(a) * m.length, m.at[1] + Math.sin(a) * m.length] }, kit, colorOverride); }
  if (m.kind === "text") {
    if (kit.drawn) strokes = strokeTextPaths(m.text, m.x, m.y, m.size, m.anchor).map((d) => { const len = getLength(d); return { d, color, width: Math.max(3.5, Math.min(9, m.size * 0.07)), len, cost: len, opacity: 1 }; });
  } else if (kit.drawn) {
    const o = { seed: hash(m.id), roughness: 0.9, bowing: 0.8, disableMultiStroke: true, disableMultiStrokeFill: true, preserveVertices: false };
    if (m.kind === "path") strokes = roughStrokes(gen.path(m.d, { ...o, roughness: 0.45, simplification: 0 }), color, m.width);
    else if (m.kind === "line") strokes = roughStrokes(gen.line(m.from[0], m.from[1], m.to[0], m.to[1], o), color, m.width);
    else if (m.kind === "arrow") { const a = arrowParts(m.from, m.to, m.bend, m.width); strokes = [...roughStrokes(gen.path(a.shaft, { ...o, roughness: 0.5 }), color, m.width), ...roughStrokes(gen.path(a.head, { ...o, roughness: 0.3, preserveVertices: true }), color, m.width)]; }
    else if (m.kind === "brace") strokes = roughStrokes(gen.path(bracePath(m.from, m.to, m.depth), { ...o, roughness: 0.4 }), color, m.width);
    else {
      const f = m.fill ? { fill: kit.hex(m.fill), fillStyle: "hachure", hachureGap: kit.hand ? 40 : 17, hachureAngle: -41, fillWeight: 3 } : {};
      const d = m.kind === "rect" ? gen.rectangle(m.x, m.y, m.w, m.h, { ...o, ...f }) : gen.ellipse(m.cx, m.cy, m.rx * 2, m.ry * 2, { ...o, ...f, roughness: 0.6 });
      strokes = roughStrokes(d, color, m.width, m.fill ? kit.hex(m.fill) : undefined);
    }
  } else {
    if (m.kind === "path") strokes = plain(m.d, color, m.width);
    else if (m.kind === "line") strokes = plain(`M ${P(m.from)} L ${P(m.to)}`, color, m.width);
    else if (m.kind === "arrow") { const a = arrowParts(m.from, m.to, m.bend, m.width); strokes = [...plain(a.shaft, color, m.width), ...plain(a.head, color, m.width)]; }
    else if (m.kind === "brace") strokes = plain(bracePath(m.from, m.to, m.depth), color, m.width);
    else { const d = m.kind === "rect" ? rectPath(m.x, m.y, m.w, m.h, Math.min(22, m.w / 2, m.h / 2)) : ellipsePath(m.cx, m.cy, m.rx, m.ry); strokes = plain(d, color, m.width); if (m.fill) fill = { d, color: kit.hex(m.fill) }; }
  }
  return { strokes, total: strokes.reduce((n, s) => n + s.cost, 0), fill };
}

// ---------- timeline: when each mark starts and how long its build takes
/** `until`: the build must be finished by this frame (used before a checkpoint pause). */
export type TimedEvent = { action: string; target: string; frame: number; until?: number; for_s?: number; how?: "trace" | "hold" };
export type MarkTL = { start: number; dur: number; erase?: number; emph: number[]; swings?: number[]; /** Hand packs: frames it starts after its own anchor, and finishes after the next one. */ lag?: [number, number] };
const PEN_PX_PER_S = 1500; const WRITE_PX_PER_S = 1150; const CLEAN_FRAMES = 12; const DONE = -1e6;
/** The pen is down at least this long before a scene ends, so the finished drawing is seen at rest. */
const REST_FRAMES = 15;
/** A scrolling board moves on from SCROLL_AT to SCROLL_END frames before the cut. */
export const SCROLL_AT = 24, SCROLL_END = 12;

/** How far a hand may fall behind the voice, in frames, before it has to hurry. */
const LATE = 60;
/** Hand pace: marks are drawn one after another in the order they are called for, never faster than needed to stay within LATE. */
function handTimeline(groups: { frame: number; items: { id: string; until: number }[] }[], duration: number, kit: Kit, geos: Record<string, Geo>, tl: Record<string, MarkTL>) {
  const last = duration - (kit.pack.behaviour?.board === "scroll" ? SCROLL_AT + 2 : REST_FRAMES); const base = kit.hand!.px_per_s / kit.fps; let at = -Infinity;
  const q = groups.flatMap((g, gi) => g.items.map((it, k) => ({ id: it.id, F: g.frame, first: k === 0, group: gi, len: Math.max(20, geos[it.id].total), due: Math.max(g.frame + 6, Math.min(it.until, last, (groups[gi + 1]?.frame ?? Infinity) + LATE)) })));
  let stretch = 1;
  q.forEach((it, i) => {
    at = Math.max(at, it.F); let v = base; let sum = 0; for (let j = i; j < q.length; j++) { sum += q[j].len; v = Math.max(v, sum / Math.max(4, q[j].due - at)); }
    if (it.first) { // a short element is written calmly when there is time for it
      const T = q.filter((o) => o.group === it.group).reduce((n, o) => n + o.len, 0) / v; const room = Math.min((groups[it.group + 1]?.frame ?? Infinity) - 2, ...q.filter((o) => o.group === it.group).map((o) => o.due)) - at;
      stretch = Math.max(1, Math.min(2.5, (kit.buildFrames ?? 0) / T, room / T));
    }
    const s0 = Math.round(at); const after = q.slice(i + 1).filter((o) => o.due <= it.due).length; // when hurried, every stroke still gets a frame before the deadline
    const d = Math.max(1, Math.min(Math.max(v > 2 * base ? 1 : 3, Math.floor((it.len / v) * stretch)), it.due - s0 - after)); tl[it.id] = { start: s0, dur: d, emph: [], lag: [s0 - it.F, Math.max(0, s0 + d - (groups[it.group + 1]?.frame ?? Infinity))] }; at = s0 + d;
  });
}

/** Marks that cost the pen no time: what the template names, and pictures made beforehand. */
export const quickOf = (marks: BoardMark[], quick: string[] = []) => new Set([...quick, ...marks.filter((m) => m.prepared).map((m) => m.id)]);
export function buildTimeline(marks: Mark[], carried: Mark[], events: TimedEvent[], duration: number, kit: Kit, geos: Record<string, Geo>, quick: Set<string> = new Set()): Record<string, MarkTL> {
  const tl: Record<string, MarkTL> = {}; for (const m of carried) tl[m.id] = { start: DONE, dur: 1, emph: [] };
  const draws = events.filter((e) => e.action === "draw" && marks.some((m) => m.id === e.target));
  const frames = [...new Set(draws.map((e) => e.frame))].sort((a, b) => a - b);
  const erasedAt = (id: string) => Math.min(Infinity, ...events.filter((e) => e.action === "erase" && e.target === id).map((e) => e.frame - 2));
  if (kit.hand) {
    for (const e of draws) if (e.frame <= DONE / 2) tl[e.target] = { start: DONE, dur: 1, emph: [] }; else if (quick.has(e.target)) tl[e.target] = { start: e.frame, dur: 8, emph: [] };
    handTimeline(frames.filter((F) => F > DONE / 2).map((F) => ({ frame: F, items: draws.filter((e) => e.frame === F && !quick.has(e.target)).map((e) => ({ id: e.target, until: Math.min(e.until ?? Infinity, erasedAt(e.target)) })) })).filter((g) => g.items.length), duration, kit, geos, tl);
  } else frames.forEach((F, gi) => {
    const group = draws.filter((e) => e.frame === F);
    if (F <= DONE / 2) { for (const e of group) tl[e.target] = { start: DONE, dur: 1, emph: [] }; return; }
    const room = Math.min(frames[gi + 1] !== undefined ? frames[gi + 1] - 2 : Infinity, duration - REST_FRAMES) - F;
    if (!kit.drawn && kit.buildFrames) { group.forEach((e, k) => { tl[e.target] = { start: F + k * 3, dur: Math.max(8, Math.min(kit.buildFrames!, room - k * 3, (e.until ?? Infinity) - F - k * 3)), emph: [] }; }); return; }
    if (!kit.drawn) { group.forEach((e, k) => { tl[e.target] = { start: F + k * 3, dur: CLEAN_FRAMES, emph: [] }; }); return; }
    for (const e of group) if (quick.has(e.target)) tl[e.target] = { start: F, dur: 8, emph: [] };
    const pen = group.filter((e) => !quick.has(e.target)); if (!pen.length) return;
    const natural = pen.map((e) => { const m = marks.find((q) => q.id === e.target)!; return Math.max(6, Math.round((geos[m.id].total / (m.kind === "text" ? WRITE_PX_PER_S : PEN_PX_PER_S)) * kit.fps)); });
    const until = Math.min(...pen.map((e) => e.until ?? Infinity));
    const avail = Math.max(8, Math.min(frames[gi + 1] !== undefined ? frames[gi + 1] - 2 : Infinity, duration - REST_FRAMES, until) - F);
    const sum = natural.reduce((a, b) => a + b, 0); // a pack with a measured build time slows or hurries the hand towards it, within reason
    const want = kit.buildFrames ? Math.max(sum * 0.7, Math.min(sum * 3, kit.buildFrames)) : sum; const k = Math.min(want, avail) / sum; let at = F;
    pen.forEach((e, i) => { const d = Math.max(3, Math.round(natural[i] * k)); tl[e.target] = { start: at, dur: d, emph: [] }; at += d; });
  });
  for (const e of events) { const t = tl[e.target]; if (!t) continue; if (e.action === "erase") t.erase = e.frame; if (e.action === "emphasize") t.emph.push(e.frame); if (e.action === "swing") (t.swings ??= []).push(e.frame); }
  return tl;
}

export type MarkOverride = { color?: string; opacity?: number };
const ERASE_FRAMES = 9; const EMPH_FRAMES = 20; const SWING_FRAMES = 8;
/** Degrees a hinge has turned away from its starting angle at frame f, and whether it is moving. */
function swingAt(m: Extract<Mark, { kind: "hinge" }>, swings: number[], f: number) {
  const full = m.start === "open" ? m.shut - m.open : m.open - m.shut; let turn = 0; let moving = false;
  swings.forEach((s, i) => { if (f < s) return; const u = smooth((f - s + 1) / SWING_FRAMES); turn = i % 2 === 0 ? full * u : full * (1 - u); moving = u < 1; });
  return { turn, moving };
}
/** Watch colour: in over 6 frames, held for a second and a half, out over 12. */
export const watchAt = (emph: number[], f: number) => emph.reduce((b, e) => Math.max(b, smooth((f - e) / 6) * smooth((e + 63 - f) / 12)), 0);
export const toWatch = (kit: Kit, color: string, u: number) => (u <= 0 || !kit.watch ? color : u >= 1 ? kit.watch : interpolateColors(u, [0, 1], [color, kit.watch]));
const emphAt = (emph: number[], f: number) => emph.reduce((b, e) => Math.max(b, f >= e && f < e + EMPH_FRAMES ? Math.sin((Math.PI * (f - e)) / EMPH_FRAMES) : 0), 0);

/** Layer of marks on the 1920x1080 canvas. Pure function of the frame. */
export const MarkLayer: React.FC<{ marks: Mark[]; carried?: Mark[]; events: TimedEvent[]; duration: number; fadeEnd?: boolean; override?: (id: string) => MarkOverride | undefined; quick?: string[]; children?: React.ReactNode }> = ({ marks, carried = [], events, duration, fadeEnd, override, quick, children }) => {
  const kit = useKit(); const f = useCurrentFrame();
  const all = useMemo(() => [...carried, ...marks], [carried, marks]);
  const colorKey = all.map((m) => override?.(m.id)?.color ?? "").join("|");
  const geos = useMemo(() => Object.fromEntries(all.map((m) => [m.id, markGeometry(m, kit, override?.(m.id)?.color)])), [all, kit, colorKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const quickSet = useMemo(() => quickOf(all, quick), [all, (quick ?? []).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  const tl = useMemo(() => buildTimeline(marks, carried, events, duration, kit, geos, quickSet), [marks, carried, events, duration, kit, geos, quickSet]);
  const layerOpacity = fadeEnd ? interpolate(f, [duration - 9, duration - 1], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 1;
  const info = useContext(SceneInfoCtx); const resting = kit.pack.behaviour?.pointer && info.pointer && !info.penHidden ? info.pointer : null;
  const trackKey = resting ? `${info.from}|${duration}|${all.map((m) => { const t = tl[m.id]; return t ? `${m.id},${t.start},${t.dur},${t.erase ?? ""}` : m.id; }).join(";")}` : "";
  const track = useMemo(() => (resting ? pointerTrack({ from: info.from, duration, fps: kit.fps, share: kit.pack.behaviour!.pointer!.moving_share, meta: resting, secretUntil: info.secretUntil, marks: all, geos, tl, events, penDrawn: (m) => kit.drawn && !quickSet.has(m.id) && geos[m.id].strokes.length > 0, textWidth: (m) => (kit.drawn ? strokeTextWidth(m.text, m.size) : m.text.length * m.size * 0.54) }) : null), [trackKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const grow = kit.buildFrames ? smooth : easeOut; // a slow build needs an even start and finish
  // what the next scene keeps (pictures and their captions) must not dip when the rest fades
  const pics = new Set(all.filter((m) => m.kind === "picture").map((m) => m.id)); const endOp = (m: Mark) => (pics.has(m.id) || (m.kind === "text" && m.on.some((o) => pics.has(o))) ? 1 : layerOpacity);
  let pen: { x: number; y: number; color: string } | null = null; let penStart = -Infinity;
  const pictures = all.map((m) => {
    if (m.kind !== "picture" || geos[m.id].strokes.length) return null; const t = tl[m.id]; if (!t || f < t.start) return null;
    const raw = clamp01((f - t.start + 1) / t.dur); const erased = t.erase !== undefined ? clamp01((f - t.erase) / ERASE_FRAMES) : 0; if (erased >= 1) return null;
    const p = grow(raw); const op = (1 - erased) * (kit.drawn ? 1 : p) * endOp(m);
    return <div key={m.id} data-lm="image" data-lm-id={m.id} data-lm-p={r1(raw * (1 - erased))} data-lm-anim={raw < 1 || erased > 0 ? 1 : 0} data-lm-moved={(m as BoardMark).moved ? 1 : undefined} style={{ position: "absolute", left: m.x, top: m.y, width: m.w, height: m.h, opacity: op,
      ...(kit.drawn ? { clipPath: `inset(0 ${(1 - raw) * 100}% 0 0)` } : { transform: `scale(${0.96 + 0.04 * p})` }) }}><Img src={kit.assetUrl(m.image)} style={{ width: "100%", height: "100%", objectFit: "contain" }} /></div>;
  });
  const nodes = all.map((m) => {
    const t = tl[m.id]; if ((m.kind === "picture" && !geos[m.id].strokes.length) || !t || f < t.start) return null;
    const geo = geos[m.id]; const ov = override?.(m.id); const raw = clamp01((f - t.start + 1) / t.dur);
    const erased = t.erase !== undefined ? clamp01((f - t.erase) / ERASE_FRAMES) : 0; if (erased >= 1) return null;
    const opacity = (1 - erased) * (ov?.opacity ?? 1) * endOp(m); const bump = resting ? 0 : emphAt(t.emph, f); /* a pack with a pointer points instead */ const lit = kit.watch ? watchAt(t.emph, f) : 0; const sw = m.kind === "hinge" ? swingAt(m, t.swings ?? [], f) : null; const color = toWatch(kit, ov?.color ?? kit.hex(m.color), lit);
    const attrs: Record<string, string | number> = { "data-lm-id": m.id, "data-lm-p": r1(raw * (1 - erased)), "data-lm-anim": raw < 1 || erased > 0 || bump > 0 || (lit > 0 && lit < 1) || sw?.moving ? 1 : 0, "data-lm-color": color, "data-lm-dim": ov?.opacity ?? 1, "data-lm-shape": m.kind };
    if ((m as BoardMark).moved) attrs["data-lm-moved"] = 1;
    if (t.lag) attrs["data-lm-lag"] = t.lag.join(",");
    if (m.kind === "text") Object.assign(attrs, { "data-lm": "text", "data-lm-words": m.text, "data-lm-size": kit.drawn ? r1(strokeEffectivePx(m.size)) : m.size, "data-lm-on": m.on.join(",") });
    else if (m.kind === "picture") attrs["data-lm"] = "image";
    else attrs["data-lm"] = "fill" in m && m.fill ? "block" : "stroke";
    const hidden = m.kind === "text" && kit.hideText ? { visibility: "hidden" as const } : {};
    if (m.kind === "text" && !kit.drawn && kit.buildFrames) { // written on, letter by letter, over the pack's build time
      const ls = [...m.text]; const at = raw * (ls.length + 2);
      return <text key={m.id} {...attrs} x={m.x} y={m.y} textAnchor={m.anchor} fontFamily={kit.fontFamily} fontWeight={600} fontSize={m.size * (1 + 0.06 * bump)} fill={color} opacity={opacity} style={{ letterSpacing: "-0.01em", ...hidden }}>
        {ls.map((c, i) => <tspan key={i} fillOpacity={clamp01((at - i) / 2)}>{c}</tspan>)}</text>;
    }
    if (m.kind === "text" && !kit.drawn) {
      const p = grow(raw);
      return <text key={m.id} {...attrs} x={m.x} y={m.y + (1 - p) * 14} textAnchor={m.anchor} fontFamily={kit.fontFamily} fontWeight={600} fontSize={m.size * (1 + 0.06 * bump)}
        fill={color} opacity={p * opacity} style={{ letterSpacing: "-0.01em", ...hidden }}>{m.text}</text>;
    }
    const wMul = 1 + 0.8 * bump; let body: React.ReactNode;
    const paint = (c: string) => toWatch(kit, c, lit);
    if (!kit.drawn) {
      const p = grow(raw);
      body = <>{geo.fill && <path d={geo.fill.d} fill={paint(geo.fill.color)} fillOpacity={0.2 * p} stroke="none" />}
        {geo.strokes.map((s, i) => <path key={i} d={s.d} fill="none" stroke={paint(s.color)} strokeWidth={s.width * wMul} strokeLinecap="round" strokeLinejoin="round" {...(p < 1 ? evolvePath(p, s.d) : {})} />)}</>;
    } else if (raw >= 1 || quickSet.has(m.id)) {
      // finished: merge strokes that share a look into one path
      const groups = new Map<string, Stroke[]>(); for (const [i, s] of geo.strokes.entries()) { const k = m.kind === "picture" ? String(i) : `${s.color}|${s.width}|${s.opacity}`; groups.set(k, [...(groups.get(k) ?? []), s]); }
      body = [...groups.entries()].map(([k, ss]) => <path key={k} d={ss.map((s) => s.d).join(" ")} fill={ss[0].fill ? paint(ss[0].fill) : "none"} stroke={paint(ss[0].color)} strokeOpacity={ss[0].opacity} strokeWidth={ss[0].width * wMul} strokeLinecap="round" strokeLinejoin="round" />);
    } else {
      const drawnLen = raw * geo.total; let acc = 0;
      body = geo.strokes.map((s, i) => {
        const sp = clamp01((drawnLen - acc) / s.cost); acc += s.cost; if (sp <= 0) return null;
        if (sp < 1 && t.start > penStart) { const pt = getPointAtLength(s.d, Math.min(s.len, sp * s.len)); if (pt) { pen = { x: pt.x, y: pt.y, color: s.color }; penStart = t.start; } }
        return <path key={i} d={s.d} fill={s.fill && sp >= 1 ? s.fill : "none"} stroke={s.color} strokeOpacity={s.opacity} strokeWidth={s.width} strokeLinecap="round" strokeLinejoin="round" {...(sp < 1 ? evolvePath(sp, s.d) : {})} />;
      });
    }
    return <g key={m.id} {...attrs} transform={sw && m.kind === "hinge" ? `rotate(${r1(sw.turn)} ${m.at[0]} ${m.at[1]})` : undefined} opacity={opacity * (kit.drawn && quickSet.has(m.id) ? raw : 1)} style={hidden}>{body}</g>;
  });
  if (!pen && track) {
    const at = track[Math.min(f, track.length - 1)]; let last: Mark | undefined; let since = -Infinity;
    for (const m of all) { const t = tl[m.id]; if (t && m.kind !== "picture" && t.start <= f && t.start >= since) { last = m; since = t.start; } }
    pen = { x: at[0], y: at[1] - info.dy, color: kit.hex((last ?? marks[0])?.color ?? "ink") };
  }
  const p = pen as { x: number; y: number; color: string } | null;
  return (<>
    {pictures}
    <svg width={1920} height={1080} viewBox="0 0 1920 1080" style={{ position: "absolute", left: 0, top: 0, overflow: "visible" }}>
      {children}
      {nodes}
      {p && <g {...(track ? { "data-lm": "pen", "data-lm-id": "pen" } : {})}><circle cx={p.x} cy={p.y} r={17} fill={p.color} opacity={0.22} /><circle cx={p.x} cy={p.y} r={6.5} fill={kit.hex("ink")} />
        {/* a pen that stays on screen comes in from below, like a hand, so it does not cover the word it points at */}
        <path d={track ? `M ${p.x + 5} ${p.y + 5} L ${p.x + 40} ${p.y + 46}` : `M ${p.x + 5} ${p.y - 5} L ${p.x + 40} ${p.y - 46}`} stroke={p.color} strokeWidth={9} strokeLinecap="round" opacity={0.9} /></g>}
    </svg>
  </>);
};

// ---------- canvas background
const noiseUrl: Record<string, string> = {};
function boardNoise(rgb: [number, number, number] = [255, 255, 255]) {
  const key = rgb.join(); if (noiseUrl[key] || typeof document === "undefined") return noiseUrl[key] ?? "";
  const c = document.createElement("canvas"); c.width = c.height = 256; const ctx = c.getContext("2d")!; const img = ctx.createImageData(256, 256);
  let s = 1234567; const rnd = () => { s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  for (let i = 0; i < img.data.length; i += 4) { const v = rnd(); [img.data[i], img.data[i + 1], img.data[i + 2]] = rgb; img.data[i + 3] = v > 0.6 ? Math.round((v - 0.6) * 42) : 0; }
  ctx.putImageData(img, 0, 0); noiseUrl[key] = c.toDataURL("image/png"); return noiseUrl[key];
}
export const Stage: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const kit = useKit(); const t = kit.pack.canvas.texture;
  return (
    <div style={{ position: "absolute", inset: 0, background: kit.bg, overflow: "hidden" }}>
      {t === "vignette" && <div style={{ position: "absolute", inset: 0, background: `radial-gradient(ellipse 90% 80% at 50% 42%, ${kit.hex("cool")}12 0%, transparent 60%), radial-gradient(ellipse 130% 110% at 50% 50%, transparent 62%, #00000066 100%)` }} />}
      {t === "board" && <div style={{ position: "absolute", inset: 0, backgroundImage: `radial-gradient(ellipse 60% 40% at 22% 30%, #ffffff09 0%, transparent 70%), radial-gradient(ellipse 50% 45% at 78% 72%, #ffffff07 0%, transparent 70%), url(${boardNoise()})` }} />}
      {t === "paper" && <div style={{ position: "absolute", inset: 0, backgroundImage: `radial-gradient(ellipse 120% 100% at 50% 45%, transparent 55%, #7a5a2a1c 100%), url(${boardNoise([96, 70, 34])})` }} />}
      {children}
    </div>
  );
};
