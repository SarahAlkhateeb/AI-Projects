/** Pure helpers for the persistent morphing object: resolve `extends` chains into full states and blend two states. */
import type { z } from "zod";
import type { MorphState, Role } from "./schema";

export type Part = { x: number; y: number; w: number; h: number; r: number; color: Role; fill: number; stroke: number; opacity: number; from?: string; joins?: string[]; doors?: { side: "top" | "bottom" | "left" | "right"; at: number; size: number }[]; label?: string; label_size?: number; label_dy?: number };
export type Link = { pts: [number, number][]; color: Role; width: number; speed: number; opacity: number };
export type Resolved = { id: string; parts: Record<string, Part>; links: Record<string, Link> };
type RawState = z.infer<typeof MorphState>;

const PART_DEFAULT = { r: 28, color: "ink" as Role, fill: 0.2, stroke: 6, opacity: 1 };
const LINK_DEFAULT = { color: "ink" as Role, width: 10, speed: 90, opacity: 1 };

/** Resolve every state to full parts/links. `seed` is the final state of the scene this one continues, if any. Returns issues instead of throwing. */
export function resolveStates(states: RawState[], known: Record<string, Resolved> = {}): { states: Record<string, Resolved>; issues: string[] } {
  const out: Record<string, Resolved> = { ...known }; const issues: string[] = [];
  for (const s of states) {
    if (out[s.id] && !known[s.id]) issues.push(`state "${s.id}" is defined twice`);
    const base = s.extends ? out[s.extends] : undefined;
    if (s.extends && !base) { issues.push(`state "${s.id}" extends unknown or later state "${s.extends}"`); continue; }
    const parts: Record<string, Part> = {}; const links: Record<string, Link> = {};
    for (const [k, v] of Object.entries(base?.parts ?? {})) parts[k] = { ...v, from: undefined, joins: undefined };
    for (const [k, v] of Object.entries(base?.links ?? {})) links[k] = { ...v };
    for (const [k, patch] of Object.entries(s.parts)) {
      if (patch === null) { delete parts[k]; continue; }
      const merged = { ...PART_DEFAULT, ...(parts[k] ?? {}), ...patch } as Part;
      if ([merged.x, merged.y, merged.w, merged.h].some((n) => typeof n !== "number")) { issues.push(`state "${s.id}" part "${k}" needs x, y, w, h`); continue; }
      parts[k] = merged;
    }
    for (const [k, patch] of Object.entries(s.links)) {
      if (patch === null) { delete links[k]; continue; }
      const merged = { ...LINK_DEFAULT, ...(links[k] ?? {}), ...patch } as Link;
      if (!Array.isArray(merged.pts)) { issues.push(`state "${s.id}" link "${k}" needs pts`); continue; }
      links[k] = merged;
    }
    out[s.id] = { id: s.id, parts, links };
  }
  return { states: out, issues };
}

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

export type DrawPart = Part & { id: string; colorFrom: Role; colorT: number; labelOpacity?: number };
type Box = Pick<Part, "x" | "y" | "w" | "h">;
/** Where `child` sits inside `whole` when its family is laid out over it: keeps splits and merges from sliding through each other. */
function shareOf(child: Box, family: Box[], whole: Box): Box {
  const x0 = Math.min(...family.map((b) => b.x - b.w / 2)), x1 = Math.max(...family.map((b) => b.x + b.w / 2)), y0 = Math.min(...family.map((b) => b.y - b.h / 2)), y1 = Math.max(...family.map((b) => b.y + b.h / 2));
  const kx = whole.w / (x1 - x0), ky = whole.h / (y1 - y0);
  return { x: whole.x - whole.w / 2 + (child.x - x0) * kx, y: whole.y - whole.h / 2 + (child.y - y0) * ky, w: child.w * kx, h: child.h * ky };
}
export type DrawLink = Link & { id: string; reveal: number; colorFrom: Role; colorT: number };
export type Blend = { parts: DrawPart[]; links: DrawLink[] };

/** Blend state a -> b at t (0..1). Entering parts grow from their `from` parent (a split) or from a point; leaving parts fade unless a child takes over. */
export function blendStates(a: Resolved | null, b: Resolved, t: number): Blend {
  const A = a ?? { id: "_", parts: {}, links: {} };
  if (t >= 1) return {
    parts: Object.entries(b.parts).map(([id, p]) => ({ ...p, id, colorFrom: p.color, colorT: 1 })),
    links: Object.entries(b.links).map(([id, l]) => ({ ...l, id, reveal: 1, colorFrom: l.color, colorT: 1 })),
  };
  const parts: DrawPart[] = []; const links: DrawLink[] = [];
  const parents = new Set(Object.values(b.parts).map((p) => p.from).filter((f): f is string => !!f && !b.parts[f] && !!A.parts[f]));
  for (const [id, pa] of Object.entries(A.parts)) {
    if (b.parts[id]) continue;
    const into = Object.values(b.parts).find((p) => p.joins?.includes(id));
    if (into) { // melt into the part that joins this one with its neighbours
      const goal = shareOf(pa, into.joins!.map((j) => A.parts[j]).filter(Boolean), into); const u = Math.min(1, t / 0.7);
      parts.push({ ...pa, id, x: lerp(pa.x, goal.x, u), y: lerp(pa.y, goal.y, u), w: lerp(pa.w, goal.w, u), h: lerp(pa.h, goal.h, u), opacity: pa.opacity * (1 - Math.max(0, (t - 0.6) / 0.4)), colorFrom: pa.color, colorT: 1, labelOpacity: Math.max(0, 1 - t * 2) }); continue;
    }
    if (parents.has(id)) { if (t <= 0) parts.push({ ...pa, id, colorFrom: pa.color, colorT: 1 }); continue; }
    parts.push({ ...pa, id, opacity: pa.opacity * (1 - t), colorFrom: pa.color, colorT: 1 });
  }
  for (const [id, pb] of Object.entries(b.parts)) {
    const same = A.parts[id]; const parent = !same && pb.from ? A.parts[pb.from] : undefined;
    if (!same && pb.joins) { parts.push({ ...pb, id, opacity: pb.opacity * Math.max(0, (t - 0.6) / 0.4), colorFrom: pb.color, colorT: 1 }); continue; }
    const src = same ?? (parent && { ...parent, ...shareOf(pb, Object.entries(b.parts).filter(([k, p]) => p.from === pb.from && !A.parts[k]).map(([, p]) => p), parent) });
    const lab = { doors: pb.doors, label: pb.label, label_size: pb.label_size, label_dy: pb.label_dy, labelOpacity: same?.label === pb.label ? 1 : Math.max(0, t * 2 - 1) };
    if (parent && t <= 0) continue; // the parent is still drawn at t = 0
    if (src) parts.push({ ...lab, id, x: lerp(src.x, pb.x, t), y: lerp(src.y, pb.y, t), w: lerp(src.w, pb.w, t), h: lerp(src.h, pb.h, t), r: lerp(src.r, pb.r, t),
      fill: lerp(src.fill, pb.fill, t), stroke: lerp(src.stroke, pb.stroke, t), opacity: lerp(src.opacity, pb.opacity, t), color: pb.color, colorFrom: src.color, colorT: t });
    else parts.push({ ...pb, id, w: pb.w * lerp(0.6, 1, t), h: pb.h * lerp(0.6, 1, t), r: pb.r * lerp(0.6, 1, t), opacity: pb.opacity * t, colorFrom: pb.color, colorT: 1 });
  }
  for (const [id, la] of Object.entries(A.links)) {
    const lb = b.links[id];
    if (!lb) links.push({ ...la, id, opacity: la.opacity * (1 - t), reveal: 1, colorFrom: la.color, colorT: 1 });
    else if (lb.pts.length !== la.pts.length) {
      links.push({ ...la, id: id + "__out", opacity: la.opacity * (1 - t), reveal: 1, colorFrom: la.color, colorT: 1 });
      links.push({ ...lb, id, opacity: lb.opacity * t, reveal: 1, colorFrom: lb.color, colorT: 1 });
    } else links.push({ id, pts: lb.pts.map((q, i) => [lerp(la.pts[i][0], q[0], t), lerp(la.pts[i][1], q[1], t)] as [number, number]),
      width: lerp(la.width, lb.width, t), speed: lerp(la.speed, lb.speed, t), opacity: lerp(la.opacity, lb.opacity, t), color: lb.color, colorFrom: la.color, colorT: t, reveal: 1 });
  }
  for (const [id, lb] of Object.entries(b.links)) if (!A.links[id]) links.push({ ...lb, id, reveal: t, colorFrom: lb.color, colorT: 1 });
  return { parts, links };
}
