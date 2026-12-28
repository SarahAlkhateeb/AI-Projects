/**
 * morph_object: one persistent object that changes shape across scenes.
 * Props (JSON only): { continues?, states[], marks[] }. A state lists parts (rounded boxes) and links (flowing connectors);
 * a state may `extends` an earlier one and patch it. Events: morph (to a state) | draw | erase | emphasize.
 * A part with `from` splits out of its parent. A scene that `continues` another starts in that scene's final state,
 * so the same object carries through the lesson. Motion is pre-built and eased; nothing is authored per lesson.
 */
import React, { useMemo } from "react";
import { interpolateColors, useCurrentFrame } from "remotion";
import { evolvePath } from "@remotion/paths";
import { carriedMarks, carriedState } from "../v3/compile";
import { MarkLayer, clamp01, smooth, toWatch, useKit, watchAt } from "../v3/kit";
import { blendStates, resolveStates, type Blend, type Resolved } from "../v3/morph";
import type { Mark, MorphObjectProps } from "../v3/schema";
import type { V3TemplateProps } from "./v3_types";

const MORPH_FRAMES = 24; const DOT_GAP = 36; const PULSE = 20;
const r1 = (n: number) => Math.round(n * 10) / 10;

/** Smooth open curve through the points (Catmull-Rom as cubic Béziers). */
function curve(pts: [number, number][]) {
  if (pts.length === 2) return `M ${r1(pts[0][0])} ${r1(pts[0][1])} L ${r1(pts[1][0])} ${r1(pts[1][1])}`;
  let d = `M ${r1(pts[0][0])} ${r1(pts[0][1])}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
    d += ` C ${r1(p1[0] + (p2[0] - p0[0]) / 6)} ${r1(p1[1] + (p2[1] - p0[1]) / 6)} ${r1(p2[0] - (p3[0] - p1[0]) / 6)} ${r1(p2[1] - (p3[1] - p1[1]) / 6)} ${r1(p2[0])} ${r1(p2[1])}`;
  }
  return d;
}
/** Pictures stay with the persistent object from scene to scene, with the labels that sit on them; other marks belong to one scene. */
const heldMarks = (all: Mark[]) => { const pics = new Set(all.filter((m) => m.kind === "picture").map((m) => m.id)); return all.filter((m) => pics.has(m.id) || (m.kind === "text" && m.on.some((o) => pics.has(o)))); };
/** Integral of smoothstep from 0 to u. */
const smoothInt = (u: number) => { const t = clamp01(u); return t * t * t - (t * t * t * t) / 2; };

export const MorphObject: React.FC<V3TemplateProps> = ({ scene, chain }) => {
  const props = scene.props as MorphObjectProps; const kit = useKit(); const f = useCurrentFrame();
  const { states, start, morphs } = useMemo(() => {
    const c = carriedState(chain as any); const states = resolveStates(props.states, c.known).states;
    const ev = scene.events.filter((e) => e.action === "morph");
    const morphs = ev.map((e, i) => ({ frame: e.frame, to: states[e.target], dur: Math.max(8, Math.min(kit.buildFrames ?? MORPH_FRAMES, (ev[i + 1]?.frame ?? Infinity) - e.frame)) }));
    return { states, start: c.last, morphs };
  }, [chain, props.states, scene.events, kit.buildFrames]);

  // current blend
  let base: Resolved | null = start; let blend: Blend = start ? blendStates(null, start, 1) : { parts: [], links: [] };
  for (const m of morphs) { if (f < m.frame) break; blend = blendStates(base, m.to, smooth((f - m.frame + 1) / m.dur)); base = m.to; }

  // distance each link's dots have travelled: the exact integral of its (eased) speed, so nothing jumps when speed changes
  const phase = (id: string) => {
    let prev: Resolved | null = start; let t0 = -scene.from; let px = 0; let speed = prev?.links[id]?.speed ?? 0;
    for (const m of morphs) {
      if (f < m.frame) break;
      const next = m.to.links[id]?.speed ?? speed; px += (speed * (m.frame - t0)) / kit.fps;
      const u = (f - m.frame) / m.dur; px += ((speed * Math.min(1, u) + (next - speed) * smoothInt(u)) * m.dur) / kit.fps;
      t0 = m.frame + m.dur; speed = next; prev = m.to;
      if (u < 1) return px;
    }
    return px + (speed * Math.max(0, f - t0)) / kit.fps;
  };
  const pulses = scene.events.filter((e) => e.action === "emphasize");
  const pulseOf = (id: string) => pulses.reduce((b, e) => Math.max(b, e.target === id && f >= e.frame && f < e.frame + PULSE ? Math.sin((Math.PI * (f - e.frame)) / PULSE) : 0), 0);
  const litOf = (id: string) => (kit.watch ? watchAt(pulses.filter((e) => e.target === id).map((e) => e.frame), f) : 0);
  const col = (from: string, to: string, t: number) => (t >= 1 || from === to ? kit.hex(to as any) : interpolateColors(t, [0, 1], [kit.hex(from as any), kit.hex(to as any)]));

  const carried = useMemo(() => heldMarks(carriedMarks(chain as any)), [chain]);
  return (
    <MarkLayer marks={props.marks} carried={carried} events={scene.events} duration={scene.duration} fadeEnd={!scene.fadeOut}>
      <g>
        {blend.links.map((l) => {
          if (l.opacity <= 0.01 || l.reveal <= 0.01) return null;
          const d = curve(l.pts); const c = col(l.colorFrom, l.color, l.colorT); const n = l.pts.length; const a = l.pts[n - 2], b = l.pts[n - 1];
          const ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI; const hs = 10 + l.width * 1.5;
          return (
            <g key={l.id} data-lm="stroke" data-lm-id={l.id.replace("__out", "")} data-lm-p={r1(l.opacity * l.reveal)} opacity={l.opacity}>
              <path d={d} fill="none" stroke={c} strokeOpacity={0.5} strokeWidth={l.width} strokeLinecap="round" {...(l.reveal < 1 ? evolvePath(l.reveal, d) : {})} />
              {l.reveal >= 1 && <path d={d} fill="none" stroke={kit.hex("ink")} strokeOpacity={0.95} strokeWidth={Math.max(5, l.width * 0.7)} strokeLinecap="round" strokeDasharray={`0.01 ${DOT_GAP}`} strokeDashoffset={-(phase(l.id.replace("__out", "")) % DOT_GAP)} />}
              {l.reveal >= 1 && <path d={`M ${-hs} ${-hs * 0.62} L ${hs * 0.35} 0 L ${-hs} ${hs * 0.62} Z`} fill={c} transform={`translate(${r1(b[0])} ${r1(b[1])}) rotate(${r1(ang)})`} />}
            </g>
          );
        })}
        {blend.parts.map((p) => {
          if (p.opacity <= 0.01) return null;
          const c = toWatch(kit, col(p.colorFrom, p.color, p.colorT), litOf(p.id)); const k = pulseOf(p.id); const s = 1 + 0.06 * k;
          const size = p.label_size ?? 46; const words = p.label && (p.labelOpacity ?? 1) > 0.01;
          const cut = p.doors?.length ? `cut_${scene.id}_${p.id}` : ""; const m = p.stroke + 4;
          return <g key={p.id}>{cut && <clipPath id={cut}><path clipRule="evenodd" d={`M ${p.x - p.w} ${p.y - p.h} h ${p.w * 2} v ${p.h * 2} h ${-p.w * 2} Z ` + p.doors!.map((q) => {
            const [x0, y0] = [p.x - p.w / 2, p.y - p.h / 2]; const flat = q.side === "top" || q.side === "bottom"; const cx = flat ? x0 + p.w * q.at : q.side === "left" ? x0 : x0 + p.w; const cy = flat ? (q.side === "top" ? y0 : y0 + p.h) : y0 + p.h * q.at;
            const w = flat ? q.size : m, h = flat ? m : q.size; return `M ${r1(cx - w / 2)} ${r1(cy - h / 2)} h ${r1(w)} v ${r1(h)} h ${r1(-w)} Z`; }).join(" ")} /></clipPath>}
            <rect clipPath={cut ? `url(#${cut})` : undefined} data-lm="block" data-lm-id={p.id} data-lm-p={r1(p.opacity)} x={r1(p.x - p.w / 2)} y={r1(p.y - p.h / 2)} width={r1(p.w)} height={r1(p.h)} rx={r1(Math.min(p.r, p.w / 2, p.h / 2))}
            fill={c} fillOpacity={Math.min(1, p.fill + (kit.watch ? 0 : 0.25 * k))} stroke={c} strokeWidth={p.stroke + 5 * k} opacity={p.opacity}
            transform={k > 0 ? `translate(${p.x} ${p.y}) scale(${s}) translate(${-p.x} ${-p.y})` : undefined} />
            {words && <text data-lm="text" data-lm-id={`${p.id}_label`} data-lm-words={p.label} data-lm-size={size} data-lm-on={p.id} data-lm-color={kit.hex("ink")} data-lm-p={r1(p.labelOpacity ?? 1)} data-lm-anim={p.opacity * (p.labelOpacity ?? 1) < 0.99 ? 1 : 0} x={r1(p.x)} y={r1(p.y + (p.label_dy ?? 0) + size * 0.34)} textAnchor="middle" fontFamily={kit.fontFamily} fontWeight={600} fontSize={size}
              fill={kit.hex("ink")} opacity={p.opacity * (p.labelOpacity ?? 1)} style={{ letterSpacing: "-0.01em", ...(kit.hideText ? { visibility: "hidden" as const } : {}) }}>{p.label}</text>}</g>;
        })}
      </g>
    </MarkLayer>
  );
};
