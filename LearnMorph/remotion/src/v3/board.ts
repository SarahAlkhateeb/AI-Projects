/**
 * The long board: marks that move with it, and a question written on it.
 * Pure: the compiler turns a checkpoint that `continues` a board into ordinary marks and draw events here, so everything after it (pen speed, pen colour,
 * the resting pen, the next scene's board) treats the question like anything else the hand writes.
 */
import { getBoundingBox, translatePath } from "@remotion/paths";
import type { Checkpoint, CheckpointProps, Mark, Scene, SceneEvent } from "./schema";

/** A mark plus what the scene says about it. These two never appear in a spec. */
export type BoardMark = Mark & { /** Listed in the scene's `prepared`. */ prepared?: true; /** The board has scrolled since it was drawn, so it may be out of sight. */ moved?: true };

export function shiftMark(m: BoardMark, dy: number): BoardMark {
  if (!dy) return m; const pt = (p: [number, number]): [number, number] => [p[0], p[1] + dy];
  const to = (): BoardMark => { switch (m.kind) {
    case "path": return { ...m, d: translatePath(m.d, 0, dy) };
    case "line": case "arrow": case "brace": return { ...m, from: pt(m.from), to: pt(m.to) };
    case "ellipse": return { ...m, cy: m.cy + dy };
    case "hinge": return { ...m, at: pt(m.at) };
    default: return { ...m, y: m.y + dy };
  } };
  return { ...to(), moved: true };
}
/** Top and bottom of a mark, from its props alone. */
function ySpan(m: Mark): [number, number] {
  switch (m.kind) {
    case "text": return [m.y - m.size * 0.8, m.y + m.size * 0.2];
    case "path": { const b = getBoundingBox(m.d); return [b.y1, b.y2]; }
    case "ellipse": return [m.cy - m.ry, m.cy + m.ry];
    case "hinge": return [m.at[1], m.at[1]];
    case "line": case "arrow": case "brace": return [Math.min(m.from[1], m.to[1]), Math.max(m.from[1], m.to[1])];
    default: return [m.y, m.y + m.h];
  }
}
/** Can the pen point at it? Always, unless the board has scrolled and more than half of it went out of sight. */
export const inSight = (m: BoardMark): boolean => { if (!m.moved) return true; const [a, b] = ySpan(m); const mid = (a + b) / 2; return mid >= 0 && mid <= 1080; };
/** A scene's own marks, with `prepared` turned into a flag. */
export const ownMarks = (props: any): BoardMark[] => { const p = new Set<string>(props.prepared ?? []); return ((props.marks ?? []) as Mark[]).map((m) => (p.has(m.id) ? { ...m, prepared: true } : m)); };

const ROW = 104, FIRST = 140, TEXT = 45, R = 19;
/** Where things are in a question on the board, relative to `at`. */
export const questionBox = (props: CheckpointProps, options: number) => {
  const [x, y] = props.at!; const w = props.width ?? 880; const mid = (i: number) => y + FIRST + i * ROW;
  return { x, y, w, mid, row: (i: number) => ({ x, y: mid(i) - 48, w, h: 96 }), hintY: mid(options) + 6 };
};
export const optionId = (scene: string, option: string) => `${scene}_opt_${option}`;
/** Is this mark one of the words of the question that scene `scene` wrote on the board? */
export const isQuestionWord = (scene: string, options: string[], mark: string) => mark === `${scene}_prompt` || mark === `${scene}_hint` || options.some((o) => mark === `${optionId(scene, o)}_text`);
export const tickId = (scene: string) => `${scene}_tick`;
const tickPath = (x: number, y: number) => `M ${x - 2} ${y + 2} L ${x + 22} ${y + 26} L ${x + 64} ${y - 28}`;

/** The marks and draw events of a question on the board. `textWidth` is the pack's own lettering. */
export function boardQuestion(id: string, props: CheckpointProps, cp: Checkpoint, events: SceneEvent[], textWidth: (t: string, size: number) => number): { marks: Mark[]; events: SceneEvent[] } {
  const b = questionBox(props, cp.options.length); const size = Math.max(40, Math.floor(Math.min(50, (84 * b.w) / textWidth(props.prompt, 84))));
  const text = (mid: string, t: string, x: number, y: number, s: number): Mark => ({ id: mid, kind: "text", text: t, x, y, size: s, color: "ink", anchor: "start", on: [] });
  const marks: Mark[] = [text(`${id}_prompt`, props.prompt, b.x, b.y + 54, size)]; const out: SceneEvent[] = [];
  const say = (target: string) => events.find((e) => e.action === "show" && e.target === target)?.anchor_phrase; const draw = (phrase: string | undefined, target: string) => { if (phrase) out.push({ anchor_phrase: phrase, action: "draw", target }); };
  draw(say("prompt"), `${id}_prompt`);
  cp.options.forEach((o, i) => {
    marks.push({ id: optionId(id, o.id), kind: "ellipse", cx: b.x + 34, cy: b.mid(i), rx: R, ry: R, color: "ink", width: 5 }, text(`${optionId(id, o.id)}_text`, o.text, b.x + 92, b.mid(i) + TEXT * 0.34, TEXT));
    draw(say("options"), optionId(id, o.id)); draw(say("options"), `${optionId(id, o.id)}_text`);
  });
  const right = Math.max(0, cp.options.findIndex((o) => o.id === cp.correct));
  marks.push({ id: tickId(id), kind: "path", d: tickPath(b.x, b.mid(right)), color: "ink", width: 8 }); draw(cp.resume_phrase, tickId(id));
  return { marks, events: out };
}
/** The cross on a wrong pick (web lesson). It stays on the board like the tick. */
export function crossMark(scene: Pick<Scene, "id" | "props"> & { checkpoint?: Checkpoint }, answer: string | undefined): Mark | undefined {
  const cp = scene.checkpoint; if (!cp || answer === undefined || answer === cp.correct) return undefined; const i = cp.options.findIndex((o) => o.id === answer); if (i < 0) return undefined; // skipped
  const b = questionBox(scene.props as CheckpointProps, cp.options.length); const [x, y] = [b.x + 10, b.mid(i)];
  return { id: `${scene.id}_cross`, kind: "path", d: `M ${x} ${y - 24} L ${x + 48} ${y + 24} M ${x + 48} ${y - 24} L ${x} ${y + 24}`, color: ((scene.props as CheckpointProps).marks ?? []).find((m) => m.id === tickId(scene.id))?.color ?? "ink", width: 8 };
}
