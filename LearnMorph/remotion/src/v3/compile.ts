/**
 * Audio-first compiler: scene spec + style pack + TTS character timings -> a timeline in frames.
 * Every event frame comes from the timestamp of its anchor phrase. Nothing here guesses seconds.
 * Pure (no fs, no DOM): used by the CLI scripts, the gate, and the web build.
 */
import { z } from "zod";
import { CheckpointProps, DrawBoardProps, IllustrationProps, MorphObjectProps, SceneSpec, StylePack, TEMPLATE_ACTIONS, TEMPLATE_PROPS, issuesOf } from "./schema";
import type { Checkpoint, Mark, Role, Scene, SceneEvent, TemplateName } from "./schema";
import { resolveStates, type Resolved } from "./morph";
import { markStart, restPoint, type PointerMeta } from "./pointer";
import { makeKit, markGeometry, strokeTextWidth, type Drawing } from "./kit";
import { boardQuestion, crossMark, inSight, ownMarks, shiftMark, type BoardMark } from "./board";

export type Alignment = { characters: string[]; starts: number[]; ends: number[] };
export type AudioMeta = { text: string; duration_s: number; src: string; alignment: Alignment; silences?: [number, number][] };
export type CompiledEvent = SceneEvent & { t_anchor: number; frame: number };
export type AudioSeg = { from: number; trimBefore: number; duration: number };
export type CompiledScene = Omit<Scene, "events"> & {
  from: number; duration: number; fadeOut: boolean; fadeIn: boolean;
  audio: { src: string; segments: AudioSeg[] };
  events: CompiledEvent[];
  /** Narration in short phrases with the frames they are spoken in. */
  captions: { from: number; to: number; text: string }[];
  cp?: Checkpoint & { pauseFrame: number; holdFrames: number; resumeFrame: number };
  /** Only for packs with `behaviour.pointer`. */
  pointer?: PointerMeta;
  /** Only for packs with `behaviour.pen`: the pen in use when the scene starts (what a checkpoint is written with). */
  pen?: Role;
  /** px the board moves up in the pause before the next scene, which goes on with it. */
  scrollOut?: number;
};
export type Mode = "web" | "video";
export type Compiled = {
  id: string; title?: string; pack_name: string; mode: Mode; fps: number; width: number; height: number; durationInFrames: number;
  pack: StylePack; scenes: CompiledScene[]; assets: Record<string, string>;
  /** Only for packs with `behaviour.hand`: pictures as pen lines. */
  drawings?: Record<string, Drawing>;
  stats: { narration_words: number; speech_s: number; wpm: number; events: number; events_per_min: number; max_event_offset_s: number };
};

export const FPS = 30;
/** Silence before the first word of a scene, so an event with a visual lead never lands before frame 0. */
export const HEAD_S = 0.3;
const FADE = 8;
/** Minimum time a scene stays up after its last visual event starts. */
export const MIN_HOLD_S = 1.5;

export const wordsOf = (s: string) => s.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));

function occurrences(text: string, phrase: string) {
  const out: number[] = []; for (let i = text.indexOf(phrase); i >= 0; i = text.indexOf(phrase, i + 1)) out.push(i); return out;
}

/** Marks visible at the start of a scene: everything drawn and not erased along its `continues` chain. */
export function chainOf(scenes: Pick<Scene, "id" | "props" | "template">[], scene: Pick<Scene, "id" | "props" | "template">) {
  const chain: typeof scenes = []; let cur = scene;
  for (let guard = 0; guard < 50; guard++) {
    const prevId = (cur.props as any)?.continues; if (!prevId) break;
    const prev = scenes.find((s) => s.id === prevId); if (!prev) break;
    chain.unshift(prev); cur = prev;
  }
  return chain;
}
/** `into`: the scene they are carried into, whose own `scroll` moves them too. `answers`: what the learner picked, for questions on the board. */
export function carriedMarks(chain: { id?: string; props: any; events: { action: string; target: string }[] }[], into?: { props: any }, answers: Record<string, string> = {}): BoardMark[] {
  let live: BoardMark[] = [];
  for (const s of chain) {
    const cross = s.props.at && crossMark(s as any, answers[s.id!]);
    live = [...live.map((m) => shiftMark(m, -(s.props.scroll ?? 0))), ...ownMarks(s.props), ...(cross ? [cross] : [])];
    const erased = new Set(s.events.filter((e) => e.action === "erase").map((e) => e.target));
    live = live.filter((m) => !erased.has(m.id));
    const swings = (id: string) => s.events.filter((e) => e.action === "swing" && e.target === id).length;
    live = live.map((m) => (m.kind === "hinge" && swings(m.id) % 2 ? { ...m, start: m.start === "open" ? "shut" : "open" } : m));
  }
  return live.map((m) => shiftMark(m, -(into?.props.scroll ?? 0)));
}
/** Final morph state of a chain of morph_object scenes (the last `morph` target), plus every state known so far. */
export function carriedState(chain: { props: any; events: { action: string; target: string }[] }[]) {
  let known: Record<string, Resolved> = {}; let last: Resolved | null = null;
  for (const s of chain) {
    known = resolveStates(s.props.states ?? [], known).states;
    for (const e of s.events) if (e.action === "morph" && known[e.target]) last = known[e.target];
  }
  return { known, last };
}

/** Parse the props of one scene with its template's strict schema. */
export function parseProps(scene: Pick<Scene, "template" | "props">) {
  return (TEMPLATE_PROPS[scene.template as TemplateName] as z.ZodType).safeParse(scene.props);
}

/** Every picture asset a scene's props refer to. */
export function imageKeys(props: any): string[] {
  return [props.image, props.reveal_image, ...((props.marks ?? []) as Mark[]).map((m) => (m.kind === "picture" ? m.image : undefined))].filter((k): k is string => !!k);
}
/** Split narration into caption phrases at punctuation; never across `cut` (the checkpoint pause), about 9 words unless the clause is nearly over. */
export function phrases(text: string, cut = -1): [number, number][] {
  const out: [number, number][] = []; let start = 0;
  const push = (end: number) => { if (text.slice(start, end).trim()) out.push([start + (text.slice(start, end).length - text.slice(start, end).trimStart().length), end]); start = end; };
  for (let i = 0; i < text.length; i++) {
    if (i === cut) push(i);
    if (text[i] !== " ") continue;
    const n = wordsOf(text.slice(start, i)).length; const prev = text[i - 1];
    if (/[.?!:]/.test(prev) || (/[,;]/.test(prev) && n >= 4) || (n >= 9 && wordsOf(text.slice(i).split(/[.?!:,;]/)[0]).length > 3)) push(i);
  }
  push(text.length); return out;
}

/** Static checks that need no audio: schema, unknown props, targets, anchors present exactly once. */
export function validateSpec(rawSpec: unknown, rawPack: unknown, assets: Record<string, string>): { spec?: SceneSpec; pack?: StylePack; issues: string[] } {
  const issues: string[] = [];
  const ps = SceneSpec.safeParse(rawSpec); const pp = StylePack.safeParse(rawPack);
  if (!ps.success) issues.push(...issuesOf(ps.error, "spec"));
  if (!pp.success) issues.push(...issuesOf(pp.error, "style_pack"));
  if (!ps.success || !pp.success) return { issues };
  const spec = ps.data; const pack = pp.data;
  for (const need of ["ink", "cool", "warm", "accent", "muted", "support"]) if (!pack.canvas.palette.some((p) => p.role === need)) issues.push(`style_pack: palette has no "${need}" role`);
  const watch = pack.canvas.palette.find((p) => p.role === "watch");
  if (watch && pack.canvas.palette.some((p) => p.role !== "watch" && p.hex.toLowerCase() === watch.hex.toLowerCase())) issues.push(`style_pack: "watch" (${watch.hex}) is also another role's colour, so it would not stand out`);
  if (pack.behaviour?.pen?.colors.includes("watch")) issues.push(`style_pack: "watch" cannot be a pen colour`);
  const seen = new Set<string>();
  spec.scenes.forEach((sc, si) => {
    const W = `scene ${sc.id}`;
    if (seen.has(sc.id)) issues.push(`${W}: duplicate scene id`); seen.add(sc.id);
    const pr = parseProps(sc);
    if (!pr.success) { issues.push(...issuesOf(pr.error, `${W}.props`)); return; }
    const props: any = pr.data; sc.props = props;
    const isCp = sc.template === "checkpoint"; const longBoard = pack.behaviour?.board === "scroll"; const onBoard = isCp && !!props.continues;
    /** A question on a slide of its own is not a board, and nothing can go on with it. */
    const isBoard = (s: Scene) => s.template === "draw_board" || (s.template === "checkpoint" && !!(s.props as any).continues);
    if (props.scroll && !props.continues) issues.push(`${W}: "scroll" moves the board of an earlier scene; it needs "continues"`);
    if (props.prepared?.length && !(pack.behaviour?.hand && pack.build.mode === "drawn_live")) issues.push(`${W}: "prepared" is for packs with behaviour.hand; elsewhere no picture is drawn by hand`);
    if (props.scroll && !longBoard) issues.push(`${W}: "scroll" needs a pack with behaviour.board "scroll"`);
    if (isCp && !onBoard && !props.image) issues.push(`${W}: a question on its own slide needs an "image"`);
    if (isCp && !onBoard) for (const k of ["at", "width"]) if (props[k] !== undefined) issues.push(`${W}: "${k}" is only for a question on the board ("continues")`);
    if (onBoard) {
      if (!longBoard || !pack.behaviour?.hand || pack.build.mode !== "drawn_live") issues.push(`${W}: a question on the board needs a pack with behaviour.hand and behaviour.board "scroll"`);
      if (!pack.build.accumulates) issues.push(`${W}: a question on the board needs a pack with build.accumulates`);
      if (!props.at) issues.push(`${W}: a question on the board needs "at"`);
      for (const k of ["image", "reveal_image"]) if (props[k]) issues.push(`${W}: a question on the board has no "${k}"; the board is the picture`);
      if (props.at && sc.checkpoint) { const q = boardQuestion(sc.id, props, sc.checkpoint, sc.events, strokeTextWidth); props.marks = [...props.marks, ...q.marks]; sc.events = [...sc.events, ...q.events]; } // from here on it is ordinary handwriting
    }
    if (isCp !== !!sc.checkpoint) issues.push(`${W}: ${isCp ? "checkpoint template needs a checkpoint block" : "only the checkpoint template may carry a checkpoint block"}`);
    for (const k of imageKeys(props)) if (!assets[k]) issues.push(`${W}: image asset "${k}" not found`);
    // continues
    let prior: BoardMark[] = []; let knownStates: Record<string, Resolved> = {};
    if (props.continues) {
      const prev = spec.scenes.slice(0, si).find((s) => s.id === props.continues);
      if (!prev) issues.push(`${W}: continues "${props.continues}" is not an earlier scene`);
      else if (isCp || prev.template === "checkpoint" ? !isBoard(prev) || !isBoard(sc) : prev.template !== sc.template) issues.push(`${W}: continues a ${prev.template} scene but is ${sc.template}`);
      else { const chain = chainOf(spec.scenes, sc) as any[]; prior = carriedMarks(chain, sc); knownStates = carriedState(chain).known; }
    }
    const marks: Mark[] = props.marks ?? []; if (onBoard && marks.length > 40) issues.push(`${W}: ${marks.length} marks with the question's own; at most 40`);
    const ids = new Set<string>();
    for (const m of [...prior, ...marks]) { if (ids.has(m.id)) issues.push(`${W}: mark id "${m.id}" is used twice (including carried marks)`); ids.add(m.id); }
    let states: Record<string, Resolved> = {};
    if (sc.template === "morph_object") { const r = resolveStates(props.states, knownStates); states = r.states; issues.push(...r.issues.map((i) => `${W}: ${i}`)); }
    const reserved = [...marks.filter((m) => m.color === "watch" || ("fill" in m && m.fill === "watch")).map((m) => m.id), ...Object.values(states).flatMap((s) => [...Object.entries(s.parts), ...Object.entries(s.links)].filter(([, v]) => v.color === "watch").map(([k]) => k))];
    for (const id of new Set(reserved)) issues.push(`${W}: "${id}" uses the colour role "watch", which is reserved for emphasis events`);
    for (const id of props.prepared ?? []) if (!marks.some((m) => m.id === id && m.kind === "picture")) issues.push(`${W}: prepared "${id}" is not a picture mark of this scene`);
    const partIds = new Set(Object.values(states).flatMap((s) => Object.keys(s.parts)));
    // events
    const allowed = TEMPLATE_ACTIONS[sc.template as TemplateName];
    const at = (phrase: string, what: string) => {
      const occ = occurrences(sc.narration, phrase);
      if (occ.length === 0) issues.push(`${W}: ${what} "${phrase}" is missing from the narration`);
      else if (occ.length > 1) issues.push(`${W}: ${what} "${phrase}" occurs ${occ.length} times in the narration; use a longer phrase`);
      return occ.length === 1 ? occ[0] : -1;
    };
    const drawAt = new Map<string, number>(); const goneAt = new Map<string, number>();
    for (const e of sc.events) if (e.action === "erase") goneAt.set(e.target, sc.narration.indexOf(e.anchor_phrase));
    const resumeIdx = sc.checkpoint ? at(sc.checkpoint.resume_phrase, "resume_phrase") : -1;
    for (const e of sc.events) {
      const idx = at(e.anchor_phrase, "anchor_phrase");
      if (e.action !== "point" && (e.for_s !== undefined || e.how)) issues.push(`${W}: "for_s" and "how" are only for point events (${e.action} ${e.target})`);
      if (e.action === "point" && !pack.behaviour?.pointer) issues.push(`${W}: point needs a pack with behaviour.pointer`);
      if (e.action === "point" && (goneAt.get(e.target) ?? Infinity) <= idx) issues.push(`${W}: point at "${e.target}" comes after it is erased`);
      if (!allowed.includes(e.action)) { issues.push(`${W}: action "${e.action}" is not supported by ${sc.template}`); continue; }
      if (e.action === "morph") { if (!states[e.target]) issues.push(`${W}: morph target "${e.target}" is not a state`); }
      else if (e.action === "show") {
        if (!["image", "prompt", "options"].includes(e.target) || (onBoard && e.target === "image")) issues.push(`${W}: show target must be image, prompt or options`);
        if (resumeIdx >= 0 && idx >= resumeIdx) issues.push(`${W}: "${e.target}" must be shown before the resume phrase`);
      } else if (e.action === "draw") {
        if (!marks.some((m) => m.id === e.target)) issues.push(`${W}: draw target "${e.target}" is not a mark of this scene`);
        if (drawAt.has(e.target)) issues.push(`${W}: mark "${e.target}" is drawn twice`);
        drawAt.set(e.target, idx);
      } else {
        const okMark = ids.has(e.target); const okPart = e.action === "emphasize" && partIds.has(e.target);
        if (!okMark && !okPart) issues.push(`${W}: ${e.action} target "${e.target}" does not exist`);
        const far = e.action !== "erase" && prior.find((m) => m.id === e.target && !inSight(m)); if (far) issues.push(`${W}: ${e.action} of "${e.target}": the board has scrolled it out of sight`);
        if (e.action === "swing" && !marks.some((m) => m.id === e.target && m.kind === "hinge") && !prior.some((m) => m.id === e.target && m.kind === "hinge")) issues.push(`${W}: swing target "${e.target}" is not a hinge`);
        if (okMark && marks.some((m) => m.id === e.target) && (drawAt.get(e.target) ?? Infinity) > idx) issues.push(`${W}: ${e.action} of "${e.target}" comes before it is drawn`);
      }
    }
    for (const m of marks) if (!drawAt.has(m.id)) issues.push(`${W}: mark "${m.id}" has no draw event (every visual needs an anchor phrase)`);
    if (sc.rest_at && !ids.has(sc.rest_at)) issues.push(`${W}: rest_at "${sc.rest_at}" is not a mark of this scene`);
    else if (sc.rest_at && prior.some((m) => m.id === sc.rest_at && !inSight(m))) issues.push(`${W}: rest_at "${sc.rest_at}": the board has scrolled it out of sight`);
    else if (sc.rest_at && sc.events.some((e) => e.action === "erase" && e.target === sc.rest_at)) issues.push(`${W}: rest_at "${sc.rest_at}" is erased before the scene ends`);
    for (const m of marks) if (m.kind === "text") for (const o of m.on) if (!ids.has(o) && !partIds.has(o) && !(isCp && o === "cp_image")) issues.push(`${W}: text "${m.id}" is "on" unknown element "${o}"`);
    if (sc.checkpoint) {
      const cp = sc.checkpoint;
      if (!cp.options.some((o) => o.id === cp.correct)) issues.push(`${W}: correct "${cp.correct}" is not an option`);
      for (const t of onBoard ? ["prompt", "options"] : ["image", "prompt", "options"]) if (!sc.events.some((e) => e.action === "show" && e.target === t)) issues.push(`${W}: checkpoint never shows "${t}"`);
    }
  });
  return { spec, pack, issues };
}

/** What a ring, box or underline goes round, and what it must keep clear of. */
type Box = [number, number, number, number];
const RING_HOLD = 150;
/** Pick emphasis events to mark on the board as well, at the pack's rate; skips a target when no kind of mark fits without crossing a word. */
function attentionMarks(kit: ReturnType<typeof makeKit>, want: { per_min: number; kinds: ("circle" | "box" | "underline")[] }) {
  let n = 0; let since = -Infinity; let turn = 0;
  const boxOf = (m: Mark): Box => {
    if (m.kind === "picture") return [m.x, m.y, m.x + m.w, m.y + m.h]; const b: Box = [Infinity, Infinity, -Infinity, -Infinity];
    if (m.kind === "text" && !kit.drawn) { const w = m.text.length * m.size * 0.54; const x = m.anchor === "middle" ? m.x - w / 2 : m.anchor === "end" ? m.x - w : m.x; return [x, m.y - m.size * 0.75, x + w, m.y + m.size * 0.2]; }
    for (const s of markGeometry(m, kit).strokes) { const v = (s.d.match(/-?\d*\.?\d+(?:e-?\d+)?/gi) ?? []).map(Number); for (let i = 0; i + 1 < v.length; i += 2) { b[0] = Math.min(b[0], v[i]); b[2] = Math.max(b[2], v[i]); b[1] = Math.min(b[1], v[i + 1]); b[3] = Math.max(b[3], v[i + 1]); } } return b;
  };
  return (scene: { from: number; duration: number; events: CompiledEvent[] }, before: Mark[], marks: Mark[]): { marks: Mark[]; events: CompiledEvent[] } => {
    const out = { marks: [] as Mark[], events: [] as CompiledEvent[] }; const all = [...before, ...marks]; const drawn = (id: string) => scene.events.find((e) => e.action === "draw" && e.target === id)?.frame ?? -Infinity;
    for (const F of new Set(scene.events.filter((e) => e.action === "emphasize").map((e) => e.frame))) {
      if (marks.length + out.marks.length >= 38 || F > scene.duration - 60 || (scene.from + F) / kit.fps - since < 60 / want.per_min) continue;
      const evs = scene.events.filter((e) => e.action === "emphasize" && e.frame === F); const hit = evs.map((e) => all.find((m) => m.id === e.target)).filter((m): m is Mark => !!m && drawn(m.id) < F - 45);
      const gone = Math.min(F + RING_HOLD, scene.duration - 22, ...scene.events.filter((e) => e.action === "erase" && evs.some((q) => q.target === e.target)).map((e) => e.frame)); if (!hit.length || gone < F + 45) continue;
      const words = all.filter((m) => m.kind === "text" && drawn(m.id) < gone && !scene.events.some((e) => e.action === "erase" && e.target === m.id && e.frame < F)).map(boxOf);
      const [x0, y0, x1, y1] = hit.map(boxOf).reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])] as Box); const w = x1 - x0, h = y1 - y0; if (w > 760 || h > 460) continue;
      const id = `ring_${n + 1}`; const look = { id, color: (kit.watch ? "watch" : "accent") as Role, width: 5 };
      for (let i = 0; i < want.kinds.length; i++) {
        const kind = want.kinds[(turn + i) % want.kinds.length]; if (kind === "underline" && !hit.every((m) => m.kind === "text")) continue;
        const [rx, ry] = [w * 0.58 + 24, h * 0.68 + 22]; const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
        const m: Mark = kind === "circle" ? { ...look, kind: "ellipse", cx, cy, rx, ry } : kind === "box" ? { ...look, kind: "rect", x: x0 - 24, y: y0 - 22, w: w + 48, h: h + 44 } : { ...look, kind: "line", from: [x0, y1 + 16], to: [x1, y1 + 16] };
        const line: [number, number][] = Array.from({ length: 96 }, (_, k) => { const t = k / 96; if (kind === "circle") return [cx + rx * Math.cos(t * 2 * Math.PI), cy + ry * Math.sin(t * 2 * Math.PI)]; if (kind === "underline") return [x0 + w * t, y1 + 16]; const q = Math.floor(t * 4), u = t * 4 - q; const [a, b, c, d] = [x0 - 24, y0 - 22, x1 + 24, y1 + 22]; return q === 0 ? [a + (c - a) * u, b] : q === 1 ? [c, b + (d - b) * u] : q === 2 ? [c - (c - a) * u, d] : [a, d - (d - b) * u]; });
        if (line.some(([x, y]) => x < 24 || x > 1896 || y < 24 || y > 1056 || words.some((b) => x > b[0] - 8 && x < b[2] + 8 && y > b[1] - 8 && y < b[3] + 8))) continue;
        const ev = (action: string, frame: number): CompiledEvent => ({ anchor_phrase: evs[0].anchor_phrase, action, target: id, t_anchor: frame / kit.fps - HEAD_S, frame });
        out.marks.push(m); out.events.push(ev("draw", F), ev("erase", gone)); n++; turn += i + 1; since = (scene.from + F) / kit.fps; break;
      }
    }
    return out;
  };
}

/** Timeline. Throws if the audio does not match the narration: the caller must regenerate TTS. */
export function compileLesson(a: { id: string; packName: string; spec: SceneSpec; pack: StylePack; audio: Record<string, AudioMeta>; assets: Record<string, string>; mode: Mode; drawings?: Record<string, Drawing> }): Compiled {
  const { spec, pack, audio, mode } = a; const fps = FPS; const lead = pack.rhythm.visual_lead_s;
  const head = Math.round(HEAD_S * fps); const tail = Math.round(pack.rhythm.pause_s * fps);
  let from = 0; let speech = 0; let nWords = 0; let nEvents = 0; let maxOff = 0;
  const rotate = pack.behaviour?.pen; let penIdx = 0; let penSince: number | null = null;
  const ring = pack.behaviour?.attention_marks && attentionMarks(makeKit(pack, fps, false, undefined, a.drawings), pack.behaviour.attention_marks);
  const scenes: CompiledScene[] = spec.scenes.map((sc0, si) => {
    let sc = sc0;
    const au = audio[sc.id]; if (!au) throw new Error(`scene ${sc.id}: no audio. Run the tts step.`);
    const al = au.alignment; const joined = al.characters.join("");
    if (au.text !== sc.narration || joined !== sc.narration) throw new Error(`scene ${sc.id}: audio was generated for different text. Re-run the tts step.`);
    const lastEnd = al.ends[al.ends.length - 1];
    // the clip usually ends in silence; stop the scene shortly after the last word instead
    const trailing = (au.silences ?? []).find(([, e0]) => e0 >= au.duration_s - 0.05);
    const audioFrames = Math.ceil(Math.min(au.duration_s, lastEnd + 0.25, trailing ? trailing[0] + 0.2 : Infinity) * fps);
    speech += lastEnd - al.starts[0]; nWords += wordsOf(sc.narration).length;
    const tOf = (phrase: string) => { const occ = occurrences(sc.narration, phrase); if (occ.length !== 1) throw new Error(`scene ${sc.id}: anchor "${phrase}" must occur exactly once`); return { idx: occ[0], t: al.starts[occ[0]] }; };
    let cp: CompiledScene["cp"]; let split = 0; let hold = 0; let write = 0; let resumeIdx = Infinity;
    const segments: AudioSeg[] = [];
    if (sc.checkpoint) {
      const r = tOf(sc.checkpoint.resume_phrase); resumeIdx = r.idx;
      let k = r.idx - 1; while (k > 0 && /\s/.test(al.characters[k])) k--;
      // cut in the middle of the measured silence that ends at the resume phrase; fall back to the character timings
      const gap = (au.silences ?? []).filter(([s0, e0]) => e0 > r.t - 0.4 && e0 < r.t + 0.2 && s0 < r.t).sort((x, y) => y[1] - y[0] - (x[1] - x[0]))[0];
      split = Math.round((gap ? (gap[0] + gap[1]) / 2 : (al.ends[k] + r.t) / 2) * fps);
      hold = mode === "video" ? Math.round(sc.checkpoint.think_s * fps) : 0;
      write = pack.behaviour?.hand ? Math.round((sc.checkpoint.write_s ?? 0) * fps) : 0;
      cp = { ...sc.checkpoint, pauseFrame: head + split + write, holdFrames: hold, resumeFrame: head + split + write + hold };
      segments.push({ from: head, trimBefore: 0, duration: split }, { from: head + split + write + hold, trimBefore: split, duration: audioFrames - split });
    } else segments.push({ from: head, trimBefore: 0, duration: audioFrames });
    const events: CompiledEvent[] = sc.events.map((e) => {
      const { idx, t } = tOf(e.anchor_phrase); const after = idx >= resumeIdx;
      let frame = Math.max(0, Math.round((HEAD_S + t - lead) * fps)) + (after ? hold + write : 0);
      if (after && cp) frame = Math.max(frame, cp.resumeFrame);
      const shown = (frame - (after ? hold + write : 0)) / fps - HEAD_S; // time on the audio clock
      maxOff = Math.max(maxOff, Math.abs(shown - t)); nEvents++;
      return { ...e, t_anchor: t, frame };
    }).sort((x, y) => x.frame - y.frame);
    const capFrame = (i: number) => Math.round((HEAD_S + al.starts[i]) * fps) + (i >= resumeIdx ? hold + write : 0);
    const ph = phrases(sc.narration, sc.checkpoint ? resumeIdx : -1);
    const captions = ph.map(([a0, b0], i) => ({ from: i ? capFrame(a0) : 0, to: i + 1 < ph.length ? capFrame(ph[i + 1][0]) : Infinity, text: sc.narration.slice(a0, b0).trim() }));
    // whatever lands on the last words still gets time on screen before the cut
    const lastEvent = events.length ? events[events.length - 1].frame : 0;
    const duration = Math.max(head + audioFrames + hold + write + tail, lastEvent + Math.round(MIN_HOLD_S * fps));
    if (ring && sc.template !== "checkpoint" && (sc.props as any).marks) { const own = (sc.props as any).marks as Mark[]; const add = ring({ from, duration, events }, carriedMarks(chainOf(spec.scenes, sc) as any, sc), own); if (add.marks.length) { sc = { ...sc, props: { ...sc.props, marks: [...own, ...add.marks] } }; events.push(...add.events); events.sort((x, y) => x.frame - y.frame); } }
    const penNow = rotate?.colors[penIdx % rotate.colors.length];
    if (rotate && (sc.props as any).marks) {
      // one pen for everything drawn until its turn is over; it changes at the next element, never in the middle of one
      const pen: Record<string, (typeof rotate.colors)[number]> = {};
      for (const e of events) if (e.action === "draw") { const t = (from + e.frame) / fps; if (penSince === null) penSince = t; else if (t - penSince >= 60 / rotate.switches_per_min) { penIdx++; penSince = t; } pen[e.target] = rotate.colors[penIdx % rotate.colors.length]; }
      sc = { ...sc, props: { ...sc.props, marks: ((sc.props as any).marks as Mark[]).map((m) => ({ ...m, color: m.color === "watch" ? m.color : pen[m.id] ?? m.color, ...("fill" in m && m.fill ? { fill: pen[m.id] ?? m.fill } : {}) })) } };
    }
    const next = spec.scenes[si + 1]; const nextContinues = !!next && (next.props as any).continues === sc.id;
    const out: CompiledScene = { ...sc, from, duration, fadeIn: !(sc.props as any).continues || spec.scenes[si - 1]?.id !== (sc.props as any).continues, fadeOut: !nextContinues, audio: { src: au.src, segments }, events, captions: captions.map((c) => ({ ...c, to: Math.min(c.to, duration) })), cp };
    if (penNow) out.pen = penNow;
    if (nextContinues && (next.props as any).scroll) out.scrollOut = (next.props as any).scroll;
    if (pack.behaviour?.pointer) {
      const words = [...sc.narration.matchAll(/\S+/g)].map((m) => ({ frame: capFrame(m.index), text: m[0] }));
      const known: Mark[] = [...carriedMarks(chainOf(spec.scenes, sc) as any, sc), ...((sc.props as any).marks ?? [])];
      const first = events.map((e) => known.find((m) => m.id === e.target)).find(Boolean);
      const enter: [number, number] = sc.template === "checkpoint" && !(sc.props as any).continues ? [(sc.props as any).image_side === "right" ? 110 : 930, 268] : first ? markStart(first) : [960, 620];
      const rest = known.find((m) => m.id === sc.rest_at);
      out.pointer = { enter, exit: rest ? restPoint(rest) : enter, ...(rest ? { settle: true } : {}), words };
    }
    from += duration; return out;
  });
  scenes.forEach((s, i) => { const n = scenes[i + 1]?.pointer; if (s.pointer && n) { if (s.pointer.settle) n.enter = s.pointer.exit; else s.pointer.exit = n.enter; } });
  const total = from;
  return { id: a.id, title: spec.title, pack_name: a.packName, mode, fps, width: 1920, height: 1080, durationInFrames: total, pack, scenes, assets: a.assets, ...(pack.behaviour?.hand ? { drawings: a.drawings ?? {} } : {}),
    stats: { narration_words: nWords, speech_s: +speech.toFixed(2), wpm: Math.round(nWords / (speech / 60)), events: nEvents, events_per_min: +(nEvents / (total / fps / 60)).toFixed(1), max_event_offset_s: +maxOff.toFixed(3) } };
}
export const SCENE_FADE = FADE;
export { CheckpointProps, DrawBoardProps, IllustrationProps, MorphObjectProps };
