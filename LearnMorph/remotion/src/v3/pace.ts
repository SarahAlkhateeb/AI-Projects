/**
 * Drawing pace of a hand pack, from the compiled timeline: how much of the time the pen is making ink, how long one mark takes, how long nothing new appears and how
 * often the board is cleared. The definitions are those of learnmorph_profile.py, which measured the teachers and measures a rendered MP4 (scripts/measure_look.py):
 * strokes with less than GAP_S between them are one mark, and a board is cleared when less than CLEARED of its ink is left. Pure; no rendering.
 */
import { getPointAtLength } from "@remotion/paths";
import type { BoardMark } from "./board";
import type { Compiled } from "./compile";
import { SCROLL_AT, makeKit, strokeTextWidth, type Geo } from "./kit";
import { POINT_S, pointerTrack } from "./pointer";
import { sceneTimeline } from "./timeline";

/** Two strokes closer than this are the same mark: three empty samples at 5 per second in the profiler. */
const GAP_S = 0.8;
const CLEARED = 0.4;
/** The profiler does not count a mark if the page turns within this long of its last stroke, nor a small one (under SMALL_PX of line) that is gone 5 s later. */
const UNSEEN_S = 1.6, SMALL_S = 5, SMALL_PX = 690;
type Span = { a: number; b: number; ink: number; prepared?: boolean };
const pct = (xs: number[], q: number) => { if (!xs.length) return null; const s = [...xs].sort((x, y) => x - y); const i = (s.length - 1) * q; const k = Math.floor(i); return s[k] + ((s[k + 1] ?? s[k]) - s[k]) * (i - k); };
const r2 = (n: number | null) => (n === null ? null : +n.toFixed(2));
/** Ink of a mark that is on the canvas, in px of line. */
const inkInView = (m: BoardMark, g: Geo) => (!g.strokes.length && m.kind === "picture" ? (m.y + m.h > 0 && m.y < 1080 ? 2 * (m.w + m.h) : 0) : g.strokes.reduce((n, s) => { if (!m.moved) return n + s.len; const k = Math.max(1, Math.ceil(s.len / 40)); let seen = 0; for (let i = 0; i < k; i++) { const q = getPointAtLength(s.d, ((i + 0.5) / k) * s.len); if (q && q.y >= 0 && q.y <= 1080) seen++; } return n + (s.len * seen) / k; }, 0));

/** Marks out of a list of ink spans. */
function merge(spans: Span[], gap: number): Span[] {
  const out: Span[] = []; for (const s of [...spans].sort((x, y) => x.a - y.a)) { const p = out[out.length - 1]; if (p && s.a - p.b <= gap) { p.b = Math.max(p.b, s.b); p.ink += s.ink; p.prepared = p.prepared && s.prepared; } else out.push({ ...s }); } return out;
}
export function drawingPace(lesson: Compiled) {
  const fps = lesson.fps; const kit = makeKit(lesson.pack, fps, false, undefined, lesson.drawings ?? {}); const spans: Span[] = []; const breaks: number[] = []; const clears: number[] = []; const skipped: string[] = []; let pieces = 0; let handInk = 0, preparedInk = 0; let before = 0;
  const scenes: { id: string; from: number; to: number; pointing: { target: string; at_s: number; asked_s: number; got_s: number }[] }[] = [];
  lesson.scenes.forEach((s, i) => {
    const t = sceneTimeline(lesson, s, kit); if (!t) { skipped.push(s.id); before = 0; return; }
    const { tl, geos, quick } = t; const start = t.carried.reduce((n, m) => n + inkInView(m, geos[m.id]), 0);
    if (i && (s.fadeIn || lesson.scenes[i - 1].scrollOut)) { breaks.push(s.from - SCROLL_AT / 2); if (start < CLEARED * before) clears.push(s.from - SCROLL_AT / 2); }
    for (const m of t.marks) {
      const x = tl[m.id]; if (!x || x.start < 0 || (quick.has(m.id) && !m.prepared)) continue; pieces++; // the "Think" clock is not content
      const g = geos[m.id]; const ink = inkInView(m, g); if (m.prepared || !g.strokes.length) preparedInk += ink; else handInk += ink;
      spans.push({ a: s.from + x.start, b: s.from + Math.min(s.duration, x.start + x.dur), ink, prepared: !!m.prepared });
    }
    const all = [...t.carried, ...t.marks]; before = all.reduce((n, m) => n + (tl[m.id] && tl[m.id].erase === undefined ? inkInView(m, geos[m.id]) : 0), 0);
    const points = t.events.filter((e) => e.action === "point"); const pointed: number[] = [];
    if (points.length && s.pointer) pointerTrack({ from: s.from, duration: s.duration, fps, share: lesson.pack.behaviour?.pointer?.moving_share ?? 1, meta: s.pointer, secretUntil: s.cp?.resumeFrame, marks: all, geos, tl, events: t.events, penDrawn: (m) => !quick.has(m.id) && geos[m.id].strokes.length > 0, textWidth: (m) => strokeTextWidth(m.text, m.size), pointed });
    scenes.push({ id: s.id, from: s.from, to: s.from + s.duration, pointing: points.map((e, k) => ({ target: e.target, at_s: r2(e.frame / fps)!, asked_s: e.for_s ?? POINT_S, got_s: r2((pointed[k] ?? 0) / fps)! })) });
  });
  const all = spans; const words = lesson.scenes.flatMap((s) => (s.pointer?.words ?? []).map((w) => s.from + w.frame)); const w0 = words.length ? words[0] : 0, w1 = words.length ? Math.min(lesson.durationInFrames, words[words.length - 1] + 0.4 * fps) : lesson.durationInFrames;
  const stats = (from: number, to: number, spans: Span[] = all) => {
    const cut = (l: Span[]) => l.map((s) => ({ ...s, a: Math.max(from, s.a), b: Math.min(to, s.b) })).filter((s) => s.b > s.a); const ink = merge(cut(spans), 0); const pen = merge(cut(spans.filter((s) => !s.prepared)), 0); const secs = (to - from) / fps;
    const marks = merge(cut(spans), GAP_S * fps); const len = marks.map((m) => (m.b - m.a) / fps);
    const edge = [{ a: from, b: from }, ...ink, ...breaks.filter((b) => b > from && b < to).map((b) => ({ a: b, b })), { a: to, b: to }].sort((x, y) => x.a - y.a); const rest: number[] = []; let last = from; for (const s of edge) { if (s.a - last >= 0.4 * fps) rest.push((s.a - last) / fps); last = Math.max(last, s.b); }
    return { marks: marks.length, marks_per_min: r2((marks.length * 60) / secs)!, pen_down_share: +(pen.reduce((n, s) => n + s.b - s.a, 0) / (to - from)).toFixed(3), mark_s_median: r2(pct(len, 0.5)), mark_s_p90: r2(pct(len, 0.9)), no_new_ink_s_longest: r2(Math.max(0, ...rest))!, no_new_ink_s_p95: r2(pct(rest, 0.95)) };
  };
  const whole = stats(w0, w1);
  const gone = (m: Span, secs: number) => breaks.some((c) => c > m.b && c - m.b < secs * fps); const seen = merge(spans, GAP_S * fps).filter((m) => m.a < w1 && !(m.ink < SMALL_PX && gone(m, SMALL_S))); const counted = seen.filter((m) => !gone(m, UNSEEN_S));
  const known = stats(w0, w1, spans.filter((s) => seen.some((m) => s.a >= m.a && s.b <= m.b)));
  const seg = [w0, ...clears.filter((c) => c > w0 && c < w1), w1]; const between = seg.slice(1).map((c, i) => (c - seg[i]) / fps); const total = handInk + preparedInk;
  const clear = r2(pct(between, 0.5));
  /** The same numbers under the names, and with the blind spots, of measure_look.py: compare these with a teacher's measured values. */
  const like = { new_elements_per_min: r2((counted.length * 60 * fps) / (w1 - w0)), element_build_s_median: r2(pct(counted.map((m) => (m.b - m.a) / fps), 0.5)), build_time_fraction: whole.pen_down_share, no_new_content_hold_p95_s: known.no_new_ink_s_p95, seconds_between_clears: clear };
  return { ...whole, like_measure_look: like, pieces, seconds_between_clears: clear, clears_at_s: clears.map((c) => r2(c / fps)), prepared: spans.filter((s) => s.prepared).length, ink_share_by_hand: total ? +(handInk / total).toFixed(3) : null, ink_share_prepared: total ? +(preparedInk / total).toFixed(3) : null,
    pointing_share: +(scenes.flatMap((s) => s.pointing).reduce((n, p) => n + p.got_s, 0) / ((w1 - w0) / fps)).toFixed(3), ...(skipped.length ? { not_measured: skipped } : {}), scenes: Object.fromEntries(scenes.map((s) => { const st = stats(s.from, s.to); return [s.id, { ...st, ...(s.pointing.length ? { pointing: s.pointing } : {}) }]; })) };
}
