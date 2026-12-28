/**
 * What the pen does in a scene: its marks, what is already on the board, and the events that time them. Pure, and shared by the templates that draw it
 * and by the drawing-pace report that measures it, so the two can never disagree.
 */
import { crossMark, ownMarks, questionBox, tickId, type BoardMark } from "./board";
import { carriedMarks, chainOf, type Compiled, type CompiledScene } from "./compile";
import { buildTimeline, markGeometry, quickOf, strokeTextWidth, type Geo, type Kit, type MarkTL, type TimedEvent } from "./kit";
import type { CheckpointProps, Mark } from "./schema";

export type Drawn = { marks: BoardMark[]; carried: BoardMark[]; events: TimedEvent[]; quick: string[] };
const HINT = "Think";

/** A scene on the board: draw_board, or a checkpoint that `continues` a board. `answers`: what the learner picked so far (web lesson). */
export function boardOf(scene: CompiledScene, chain: CompiledScene[], kit: Kit, answers: Record<string, string> = {}): Drawn {
  const carried = kit.pack.build.accumulates ? carriedMarks(chain as any, scene, answers) : []; const marks = ownMarks(scene.props); const cp = scene.cp;
  if (!cp) return { marks, carried, events: scene.events, quick: [] };
  const answered = answers[scene.id]; const events: TimedEvent[] = scene.events.filter((e) => e.action !== "show").map((e) => (e.action !== "draw" ? e : e.target === tickId(scene.id) && answered !== undefined ? { ...e, frame: -1e6 } : e.frame < cp.pauseFrame ? { ...e, until: cp.pauseFrame - 1 } : e));
  const cross = crossMark(scene, answered); if (cross) { marks.push(cross); events.push({ action: "draw", target: cross.id, frame: -1e6 }); }
  if (!cp.holdFrames) return { marks, carried, events, quick: [] };
  const b = questionBox(scene.props as CheckpointProps, cp.options.length); const id = `${scene.id}_hint`; // the clock is not something the hand writes, and it does not stay
  marks.push({ id, kind: "text", text: HINT, x: b.x + 78, y: b.hintY + 15, size: 60, color: scene.pen ?? "ink", anchor: "start", on: [] });
  events.push({ action: "draw", target: id, frame: cp.pauseFrame }, { action: "erase", target: id, frame: cp.resumeFrame - 9 }); return { marks, carried, events, quick: [id] };
}

const OPT_H = 128, OPT_GAP = 26, COL_W = 880;
const text = (id: string, t: string, x: number, y: number, size: number, color: any, on: string[] = []): Mark => ({ id, kind: "text", text: t, x, y, size, color, anchor: "start", on });
/** A question on a slide of its own: everything the pen writes, and where the rest goes. */
export function questionSlide(scene: CompiledScene, kit: Kit, o: { frame: number; interactive: boolean; answered?: string }) {
  const props = scene.props as CheckpointProps & { image: string }; const cp = scene.cp!; const f = o.frame; const answered = o.answered;
  const left = props.image_side === "left";
  const panel = { x: left ? 110 : 1090, y: 150, w: 720, h: 780 }; const colX = left ? 930 : 110;
  const at = (target: string) => scene.events.find((e) => e.action === "show" && e.target === target)?.frame ?? 0;
  const fImg = at("image"), fPrompt = at("prompt"), fOpts = at("options"); const timed = cp.holdFrames > 0;
  const revealStart = cp.resumeFrame + (o.interactive ? 2 : 0);
  const instant = o.interactive && answered !== undefined; // clicked: show the verdict now, even while paused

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
  return { marks, events, quick, panel, colX, colW: COL_W, optH: OPT_H, oy, ty, hint, drawn, fImg, fOpts, revealStart, instant, timed };
}

/** One scene as the pen draws it in the MP4, or undefined for templates that are not drawn mark by mark. */
export function sceneTimeline(lesson: Compiled, scene: CompiledScene, kit: Kit): (Omit<Drawn, "quick"> & { quick: Set<string>; geos: Record<string, Geo>; tl: Record<string, MarkTL> }) | undefined {
  const slide = scene.template === "checkpoint" && !(scene.props as CheckpointProps).continues; if (scene.template !== "draw_board" && scene.template !== "checkpoint") return undefined;
  const d: Drawn = slide ? { carried: [], ...questionSlide(scene, kit, { frame: 0, interactive: false }) } : boardOf(scene, chainOf(lesson.scenes as any, scene as any) as unknown as CompiledScene[], kit);
  const all = [...d.carried, ...d.marks]; const geos = Object.fromEntries(all.map((m) => [m.id, markGeometry(m, kit)])); const quick = quickOf(all, d.quick);
  return { marks: d.marks, carried: d.carried, events: d.events, quick, geos, tl: buildTimeline(d.marks, d.carried, d.events, scene.duration, kit, geos, quick) };
}
