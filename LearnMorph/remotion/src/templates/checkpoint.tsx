/**
 * checkpoint: a prediction or a small quiz beside a picture.
 * Props (JSON only): { prompt, image, image_side, reveal_image?, marks? }; the scene's `checkpoint` block carries options, the correct one,
 * the resume phrase and the think time. Events: show image | prompt | options, and draw | erase for marks, each on an anchor phrase.
 *  - web lesson: the player pauses at the cut; options are real buttons; feedback is immediate, then narration resumes.
 *  - MP4: the same layout holds for think_s with a countdown ring ("pause and think"), then reveals the answer.
 * Layout is computed here; the lesson supplies words only.
 */
import React from "react";
import { Img, interpolate, useCurrentFrame } from "remotion";
import { MarkLayer, clamp01, strokeTextWidth, useKit, type MarkOverride, type TimedEvent } from "../v3/kit";
import type { CheckpointProps, Mark } from "../v3/schema";
import type { V3TemplateProps } from "./v3_types";

const OPT_H = 128, OPT_GAP = 26, COL_W = 880, HINT = "Think";
const text = (id: string, t: string, x: number, y: number, size: number, color: any, on: string[] = []): Mark => ({ id, kind: "text", text: t, x, y, size, color, anchor: "start", on });

export const CheckpointScene: React.FC<V3TemplateProps> = ({ scene, assetUrl, interactive }) => {
  const props = scene.props as CheckpointProps; const cp = scene.cp!; const kit = useKit(); const f = useCurrentFrame();
  const left = props.image_side === "left";
  const panel = { x: left ? 110 : 1090, y: 150, w: 720, h: 780 }; const colX = left ? 930 : 110;
  const at = (target: string) => scene.events.find((e) => e.action === "show" && e.target === target)?.frame ?? 0;
  const fImg = at("image"), fPrompt = at("prompt"), fOpts = at("options");
  const answered = interactive?.answers[scene.id]; const timed = cp.holdFrames > 0;
  const revealStart = cp.resumeFrame + (interactive ? 2 : 0);
  const instant = !!interactive && answered !== undefined; // clicked: show the verdict now, even while paused
  const k = instant ? 1 : clamp01((f - revealStart) / 10);

  // ---- marks (layout in code)
  const pSize = kit.drawn ? Math.max(kit.hand ? 40 : 44, Math.floor(Math.min(kit.hand ? 50 : 84, (84 * COL_W) / strokeTextWidth(props.prompt, 84)))) : Math.max(40, Math.min(64, Math.floor(COL_W / (props.prompt.length * 0.6))));
  const hand = !!kit.hand; const drawn = hand && !!kit.drawing(props.image); // a hand draws the picture small and makes a list, not a set of boxes
  const oSize = hand ? 45 : kit.drawn ? 68 : 50; const oy = (i: number) => 330 + i * (OPT_H + OPT_GAP); const endY = oy(cp.options.length - 1) + OPT_H;
  const marks: Mark[] = []; const events: TimedEvent[] = [];
  if (drawn) { // what both pictures share, then what the answer takes away, then what it adds
    const pic = (id: string, image: string): Mark => ({ id, kind: "picture", image, x: panel.x + 140, y: panel.y + 100, w: panel.w - 280, h: 480, color: "ink" }); const a = props.image, b = props.reveal_image; const until = cp.pauseFrame - 1;
    const add = (id: string, key: string, frame: number, end?: number) => { if (!kit.drawing(key)?.lines.length) return; marks.push(pic(id, key)); events.push({ action: "draw", target: id, frame, until: end }); };
    add("cp_image", b && kit.drawing(b) ? `${a}&${b}` : a, fImg, until);
    if (b && !(instant || f >= revealStart + 9)) add("cp_before", `${a}-${b}`, fImg, until);
    if (b) { add("cp_after", `${b}-${a}`, instant ? -1e6 : revealStart); if (!instant) events.push({ action: "erase", target: "cp_before", frame: revealStart }); }
  }
  marks.push(text("cp_prompt", props.prompt, colX, 268, pSize, "ink")); events.push({ action: "draw", target: "cp_prompt", frame: fPrompt, until: cp.pauseFrame - 1 });
  const quick: string[] = [];
  if (kit.drawn && !hand) { marks.push({ id: "cp_frame", kind: "rect", x: panel.x - 10, y: panel.y - 10, w: panel.w + 20, h: panel.h + 20, color: "muted", width: 5 }); events.push({ action: "draw", target: "cp_frame", frame: fImg, until: fPrompt - 2 }); }
  if (hand) cp.options.forEach((o, i) => {
    marks.push({ id: `opt_${o.id}`, kind: "ellipse", cx: colX + 34, cy: oy(i) + OPT_H / 2, rx: 19, ry: 19, color: "muted", width: 5 }, text(`optt_${o.id}`, o.text, colX + 92, oy(i) + OPT_H / 2 + oSize * 0.34, oSize, "ink"));
    events.push({ action: "draw", target: `opt_${o.id}`, frame: fOpts, until: cp.pauseFrame - 1 }, { action: "draw", target: `optt_${o.id}`, frame: fOpts, until: cp.pauseFrame - 1 });
  });
  else cp.options.forEach((o, i) => {
    marks.push({ id: `opt_${o.id}`, kind: "rect", x: colX, y: oy(i), w: COL_W, h: OPT_H, color: "muted", width: 5, ...(kit.drawn ? {} : { fill: "muted" as const }) });
    marks.push(text(`optt_${o.id}`, o.text, colX + 46, oy(i) + OPT_H / 2 + oSize * 0.34, oSize, "ink", [`opt_${o.id}`]));
    quick.push(`opt_${o.id}`);
    events.push({ action: "draw", target: `opt_${o.id}`, frame: fOpts, until: cp.pauseFrame - 1 }, { action: "draw", target: `optt_${o.id}`, frame: fOpts, until: cp.pauseFrame - 1 });
  });
  const iCorrect = cp.options.findIndex((o) => o.id === cp.correct); const tx = colX + COL_W - 118;
  const mx = hand ? colX + 6 : tx + 8; // where the verdict goes: on the circle, or at the end of the box
  const tick = (i: number) => { const y = oy(i) + OPT_H / 2; return `M ${mx - 8} ${y + 2} L ${mx + 16} ${y + 26} L ${mx + 58} ${y - 28}`; };
  marks.push({ id: "cp_tick", kind: "path", d: tick(iCorrect), color: "support", width: 10 }); events.push({ action: "draw", target: "cp_tick", frame: instant ? -1e6 : revealStart });
  const wrong = instant && answered !== cp.correct ? cp.options.findIndex((o) => o.id === answered) : -1;
  if (wrong >= 0) { const y = oy(wrong) + OPT_H / 2; marks.push({ id: "cp_cross", kind: "path", d: `M ${mx} ${y - 24} L ${mx + 48} ${y + 24} M ${mx + 48} ${y - 24} L ${mx} ${y + 24}`, color: "warm", width: 10 }); events.push({ action: "draw", target: "cp_cross", frame: -1e6 }); }
  marks.push(...props.marks.map((m) => ({ ...m }))); events.push(...scene.events.filter((e) => e.action !== "show"));
  const ty = endY + 66; const hint = scene.pen ?? (kit.pack.behaviour ? "ink" : "accent"); // a measured accent may be too dark to read as text
  if (timed && hand) quick.push("cp_hint"); // the clock is not something the hand writes
  if (timed) { marks.push(text("cp_hint", HINT, colX + 78, ty + 15, kit.drawn ? 60 : 44, hint)); events.push({ action: "draw", target: "cp_hint", frame: cp.pauseFrame }, { action: "erase", target: "cp_hint", frame: cp.resumeFrame - 9 }); }

  if (scene.pen) for (const m of marks) { m.color = scene.pen; if ("fill" in m && m.fill) m.fill = scene.pen; } // one pen: the tick and the dimmed options carry the verdict, not a colour

  const override = (id: string): MarkOverride | undefined => {
    const m = id.match(/^optt?_(.+)$/); if (!m || k <= 0) return undefined;
    if (m[1] === cp.correct) return scene.pen ? undefined : { color: kit.hex("support") };
    if (instant && m[1] === answered) return scene.pen ? undefined : { color: kit.hex("warm") };
    return { opacity: 1 - (scene.pen ? 0.17 : 0.26) * k };
  };

  const imgOp = interpolate(f, [fImg, fImg + (kit.drawn ? 10 : kit.buildFrames ?? 10)], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const zoom = interpolate(f, [0, scene.duration], [0.94, 1]); // grows until it fills its box, never past it: whatever is drawn up to the edge stays whole
  const holdT = timed ? clamp01((f - cp.pauseFrame) / cp.holdFrames) : 0;
  const ringOp = timed ? interpolate(f, [cp.pauseFrame, cp.pauseFrame + 6, cp.resumeFrame - 9, cp.resumeFrame - 2], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 0;
  const R = 26; const C = 2 * Math.PI * R;
  return (
    <div style={{ position: "absolute", inset: 0 }}>
      {!drawn && <div data-lm="image" data-lm-id="cp_image" data-lm-p={Math.round(imgOp * 10) / 10} style={{ position: "absolute", left: panel.x, top: panel.y, width: panel.w, height: panel.h, borderRadius: kit.drawn ? 4 : 30, overflow: "hidden", opacity: imgOp }}>
        <Img src={assetUrl(props.image)} style={{ width: "100%", height: "100%", objectFit: "contain", transform: `scale(${zoom})` }} />
        {props.reveal_image && k > 0 && <Img src={assetUrl(props.reveal_image)} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain", transform: `scale(${zoom})`, opacity: k }} />}
      </div>}
      <MarkLayer marks={marks} events={events} duration={scene.duration} override={override} quick={quick}>
        {ringOp > 0 && <g opacity={ringOp} transform={`translate(${colX + 30} ${ty})`}>
          <circle r={R} fill="none" stroke={kit.hex("muted")} strokeOpacity={0.4} strokeWidth={6} />
          <circle r={R} fill="none" stroke={kit.hex(hint)} strokeWidth={6} strokeLinecap="round" strokeDasharray={`${C} ${C}`} strokeDashoffset={C * holdT} transform="rotate(-90)" />
          <path d="M -7 -10 L -7 10 M 7 -10 L 7 10" stroke={kit.hex(hint)} strokeWidth={6} strokeLinecap="round" />
        </g>}
      </MarkLayer>
      {interactive && answered === undefined && f >= fOpts && cp.options.map((o, i) => (
        <button key={o.id} type="button" className="lm-opt" aria-label={o.text} onClick={(e) => { e.stopPropagation(); interactive.onAnswer(scene.id, o.id); }}
          style={{ position: "absolute", left: colX, top: oy(i), width: COL_W, height: OPT_H, borderRadius: 22, border: "none", background: "transparent", cursor: "pointer", padding: 0 }} />
      ))}
    </div>
  );
};
