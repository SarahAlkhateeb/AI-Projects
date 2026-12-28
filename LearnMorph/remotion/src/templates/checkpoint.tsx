/**
 * checkpoint: a prediction or a small quiz beside a picture.
 * Props (JSON only): { prompt, image, image_side, reveal_image?, marks? }; the scene's `checkpoint` block carries options, the correct one,
 * the resume phrase and the think time. Events: show image | prompt | options, and draw | erase for marks, each on an anchor phrase.
 *  - web lesson: the player pauses at the cut; options are real buttons; feedback is immediate, then narration resumes.
 *  - MP4: the same layout holds for think_s with a countdown ring ("pause and think"), then reveals the answer.
 * Layout is computed in code (v3/timeline.ts); the lesson supplies words only.
 * With `continues` (hand packs with a scrolling board) there is no slide: { prompt, continues, at, width?, scroll? } is written on the board that is already
 * there, and stays. The web lesson stops at the same moment, the options on the board are the buttons, and the tick (and a cross on a wrong pick) stay too.
 */
import React, { useMemo } from "react";
import { Img, interpolate, useCurrentFrame } from "remotion";
import { questionBox } from "../v3/board";
import { MarkLayer, clamp01, useKit, type MarkOverride } from "../v3/kit";
import type { CheckpointProps } from "../v3/schema";
import { boardOf, questionSlide } from "../v3/timeline";
import type { V3TemplateProps } from "./v3_types";

/** The clock beside "Think". */
const Clock: React.FC<{ x: number; y: number; opacity: number; t: number; color: string; muted: string }> = ({ x, y, opacity, t, color, muted }) => {
  const R = 26; const C = 2 * Math.PI * R; if (opacity <= 0) return null;
  return (
    <g opacity={opacity} transform={`translate(${x} ${y})`}>
      <circle r={R} fill="none" stroke={muted} strokeOpacity={0.4} strokeWidth={6} />
      <circle r={R} fill="none" stroke={color} strokeWidth={6} strokeLinecap="round" strokeDasharray={`${C} ${C}`} strokeDashoffset={C * t} transform="rotate(-90)" />
      <path d="M -7 -10 L -7 10 M 7 -10 L 7 10" stroke={color} strokeWidth={6} strokeLinecap="round" />
    </g>);
};
const clock = (cp: NonNullable<V3TemplateProps["scene"]["cp"]>, f: number) => cp.holdFrames > 0
  ? { t: clamp01((f - cp.pauseFrame) / cp.holdFrames), opacity: interpolate(f, [cp.pauseFrame, cp.pauseFrame + 6, cp.resumeFrame - 9, cp.resumeFrame - 2], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) } : { t: 0, opacity: 0 };
/** Real buttons over the options, from the moment they are shown until one is picked. */
const Options: React.FC<{ scene: V3TemplateProps["scene"]; interactive?: V3TemplateProps["interactive"]; from: number; box: (i: number) => { x: number; y: number; w: number; h: number } }> = ({ scene, interactive, from, box }) => {
  const f = useCurrentFrame(); if (!interactive || interactive.answers[scene.id] !== undefined || f < from) return null;
  return <>{scene.cp!.options.map((o, i) => { const b = box(i); return (
    <button key={o.id} type="button" className="lm-opt" aria-label={o.text} onClick={(e) => { e.stopPropagation(); interactive.onAnswer(scene.id, o.id); }}
      style={{ position: "absolute", left: b.x, top: b.y, width: b.w, height: b.h, borderRadius: 22, border: "none", background: "transparent", cursor: "pointer", padding: 0 }} />); })}</>;
};

export const CheckpointScene: React.FC<V3TemplateProps> = (p) => ((p.scene.props as CheckpointProps).continues ? <OnBoard {...p} /> : <Slide {...p} />);

/** Written on the board that is already there; prompt, options and verdict stay on it. */
const OnBoard: React.FC<V3TemplateProps> = ({ scene, chain, interactive }) => {
  const props = scene.props as CheckpointProps; const cp = scene.cp!; const kit = useKit(); const f = useCurrentFrame(); const answers = interactive?.answers;
  const d = useMemo(() => boardOf(scene, chain, kit, answers), [scene, chain, kit, answers]); const b = questionBox(props, cp.options.length); const c = clock(cp, f);
  return (
    <div style={{ position: "absolute", inset: 0 }}>
      <MarkLayer marks={d.marks} carried={d.carried} events={d.events} duration={scene.duration} quick={d.quick}><Clock x={b.x + 30} y={b.hintY} {...c} color={kit.hex(scene.pen ?? "ink")} muted={kit.hex("muted")} /></MarkLayer>
      <Options scene={scene} interactive={interactive} from={scene.events.find((e) => e.action === "show" && e.target === "options")?.frame ?? 0} box={b.row} />
    </div>
  );
};

const Slide: React.FC<V3TemplateProps> = ({ scene, assetUrl, interactive }) => {
  const props = scene.props as CheckpointProps & { image: string }; const cp = scene.cp!; const kit = useKit(); const f = useCurrentFrame(); const answered = interactive?.answers[scene.id];
  const { marks, events, quick, panel, colX, colW, optH, oy, ty, hint, drawn, fImg, fOpts, revealStart, instant } = questionSlide(scene, kit, { frame: f, interactive: !!interactive, answered });
  const k = instant ? 1 : clamp01((f - revealStart) / 10);

  const override = (id: string): MarkOverride | undefined => {
    const m = id.match(/^optt?_(.+)$/); if (!m || k <= 0) return undefined;
    if (m[1] === cp.correct) return scene.pen ? undefined : { color: kit.hex("support") };
    if (instant && m[1] === answered) return scene.pen ? undefined : { color: kit.hex("warm") };
    return { opacity: 1 - (scene.pen ? 0.17 : 0.26) * k };
  };

  const imgOp = interpolate(f, [fImg, fImg + (kit.drawn ? 10 : kit.buildFrames ?? 10)], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const zoom = interpolate(f, [0, scene.duration], [0.94, 1]); // grows until it fills its box, never past it: whatever is drawn up to the edge stays whole
  const c = clock(cp, f);
  return (
    <div style={{ position: "absolute", inset: 0 }}>
      {!drawn && <div data-lm="image" data-lm-id="cp_image" data-lm-p={Math.round(imgOp * 10) / 10} style={{ position: "absolute", left: panel.x, top: panel.y, width: panel.w, height: panel.h, borderRadius: kit.drawn ? 4 : 30, overflow: "hidden", opacity: imgOp }}>
        <Img src={assetUrl(props.image)} style={{ width: "100%", height: "100%", objectFit: "contain", transform: `scale(${zoom})` }} />
        {props.reveal_image && k > 0 && <Img src={assetUrl(props.reveal_image)} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "contain", transform: `scale(${zoom})`, opacity: k }} />}
      </div>}
      <MarkLayer marks={marks} events={events} duration={scene.duration} override={override} quick={quick}>
        <Clock x={colX + 30} y={ty} {...c} color={kit.hex(hint)} muted={kit.hex("muted")} />
      </MarkLayer>
      <Options scene={scene} interactive={interactive} from={fOpts} box={(i) => ({ x: colX, y: oy(i), w: colW, h: optH })} />
    </div>
  );
};
