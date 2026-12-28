/**
 * Contracts for the v3 output path (PLAN.md section 3): style pack, scene spec, and the props of every
 * v3 template. Every object is strict: an unknown key is an error, never silently dropped.
 */
import { z } from "zod";

/** `watch` is reserved: the pack may define its colour, but a lesson may not paint anything with it. Emphasis events turn their target to it. */
export const ROLES = ["ink", "cool", "warm", "accent", "support", "muted", "watch"] as const;
export const Role = z.enum(ROLES);
export type Role = z.infer<typeof Role>;

const Id = z.string().regex(/^[a-z][a-z0-9_]*$/, "ids are lower_snake_case");
const Pt = z.tuple([z.number(), z.number()]);
const Hex = z.string().regex(/^#[0-9a-fA-F]{6}$/);

// ---------- style pack (profiles/<teacher>/style_pack.json)
export const StylePack = z.strictObject({
  canvas: z.strictObject({
    background: Hex,
    texture: z.enum(["none", "vignette", "board", "paper"]),
    palette: z.array(z.strictObject({ hex: Hex, role: Role })).min(3),
  }),
  build: z.strictObject({ mode: z.enum(["morphed", "drawn_live", "revealed"]), new_elements_per_min: z.number(), accumulates: z.boolean() }),
  /** Optional measured behaviour. A pack without it renders exactly as before. */
  behaviour: z.strictObject({
    /** The pen stays on screen between strokes and points at what is being said; it moves for this share of that time. */
    pointer: z.strictObject({ moving_share: z.number().min(0.5).max(1) }).optional(),
    /** One pen at a time for everything drawn, changed at this rate. Overrides the lesson's mark colours. */
    pen: z.strictObject({ switches_per_min: z.number().positive().max(30), colors: z.array(Role).min(2) }).optional(),
    /** What happens to a board the next scene does not continue: faded out, or scrolled away. */
    board: z.enum(["clear", "scroll"]).optional(),
    /** Seconds one new element (everything drawn on one anchor) takes to appear, and a morph takes to finish. */
    element_build_s: z.number().min(0.3).max(5).optional(),
    /** Only for `drawn_live`: everything, pictures included, is drawn at this pen speed (px of line per second) with a line of this thickness.
     *  The pen may run up to 2 s behind the voice before it hurries. */
    hand: z.strictObject({ px_per_s: z.number().min(100).max(1500), stroke_px: z.number().min(3).max(12) }).optional(),
    /** Some emphasis events also get a ring, box or underline drawn around their target, at most this often. `kinds` is used in turn; repeat one to use it more. */
    attention_marks: z.strictObject({ per_min: z.number().positive().max(6), kinds: z.array(z.enum(["circle", "box", "underline"])).min(1) }).optional(),
  }).optional(),
  attention: z.array(z.string()),
  rhythm: z.strictObject({ wpm: z.number(), pause_s: z.number().min(0).max(2), visual_lead_s: z.number().min(0).max(0.3), still_hold_p95_s: z.number() }),
  text: z.strictObject({ onscreen_words_median: z.number(), text_narration_overlap: z.number() }),
  evidence: z.array(z.strictObject({ video_id: z.string(), t: z.number() })),
});
export type StylePack = z.infer<typeof StylePack>;

// ---------- marks: the one vocabulary of code-drawn things (labels, strokes, sketch shapes, braces, arrows)
const stroke = { id: Id, color: Role.default("ink"), width: z.number().min(2).max(40).default(6) };
export const Mark = z.discriminatedUnion("kind", [
  z.strictObject({ id: Id, kind: z.literal("text"), text: z.string().min(1).max(40), x: z.number(), y: z.number(), size: z.number().min(28).max(200).default(56),
    color: Role.default("ink"), anchor: z.enum(["start", "middle", "end"]).default("start"), on: z.array(Id).default([]) }),
  z.strictObject({ ...stroke, kind: z.literal("path"), d: z.string().min(3) }),
  z.strictObject({ ...stroke, kind: z.literal("line"), from: Pt, to: Pt }),
  z.strictObject({ ...stroke, kind: z.literal("arrow"), from: Pt, to: Pt, bend: z.number().default(0) }),
  z.strictObject({ ...stroke, kind: z.literal("rect"), x: z.number(), y: z.number(), w: z.number().positive(), h: z.number().positive(), fill: Role.optional() }),
  z.strictObject({ ...stroke, kind: z.literal("ellipse"), cx: z.number(), cy: z.number(), rx: z.number().positive(), ry: z.number().positive(), fill: Role.optional() }),
  /** A door: a line fixed at one end that swings between two angles (degrees, 0 = pointing right, 90 = down). Event: swing. */
  z.strictObject({ ...stroke, kind: z.literal("hinge"), at: Pt, length: z.number().positive(), shut: z.number(), open: z.number(), start: z.enum(["shut", "open"]).default("shut") }),
  /** A label-free picture asset placed on the canvas, under every other mark. */
  z.strictObject({ id: Id, color: Role.default("ink"), kind: z.literal("picture"), image: z.string().min(1), x: z.number(), y: z.number(), w: z.number().positive(), h: z.number().positive() }),
  z.strictObject({ ...stroke, kind: z.literal("brace"), from: Pt, to: Pt, depth: z.number().default(30) }),
]);
export type Mark = z.infer<typeof Mark>;
const Marks = z.array(Mark).max(40).default([]);

// ---------- template props
export const DrawBoardProps = z.strictObject({ continues: Id.optional(),
  /** Only with `continues`, in packs with `behaviour.board: "scroll"`: the board moves up by this many px before the scene starts (negative = back down to an earlier part).
   *  What was on it moves along; this scene's marks are placed on the screen as it is after the move. */
  scroll: z.number().int().min(-4320).max(4320).optional(),
  /** Ids of `picture` marks of this scene that were made beforehand: they appear at once with a short wipe, in their own colours, and cost the pen no time. */
  prepared: z.array(Id).max(8).optional(),
  marks: Marks });
export type DrawBoardProps = z.infer<typeof DrawBoardProps>;

const Cam = z.strictObject({ cx: z.number(), cy: z.number(), zoom: z.number().min(1).max(1.8) });
export const IllustrationProps = z.strictObject({
  image: z.string().min(1),
  camera: z.strictObject({ from: Cam, to: Cam }),
  scrim: z.enum(["none", "left", "right", "top", "bottom", "full"]).default("none"),
  marks: Marks,
});
export type IllustrationProps = z.infer<typeof IllustrationProps>;

/** A part of the persistent object: a rounded box (r = w/2 makes a circle). Patches may be partial when a state `extends` another. */
export const PartPatch = z.strictObject({
  x: z.number(), y: z.number(), w: z.number().positive(), h: z.number().positive(), r: z.number().min(0),
  color: Role, fill: z.number().min(0).max(1), stroke: z.number().min(0).max(60), opacity: z.number().min(0).max(1), from: Id,
  /** Parts of the previous state that melt together into this one (the reverse of `from`). */
  joins: z.array(Id).min(2),
  /** Doorways: gaps in the outline. `at` is the middle of the gap along that side (0-1), `size` its width in px. */
  doors: z.array(z.strictObject({ side: z.enum(["top", "bottom", "left", "right"]), at: z.number().min(0).max(1), size: z.number().positive() })).max(4),
  /** A name that belongs to the part and travels with it. */
  label: z.string().min(1).max(16), label_size: z.number().min(28).max(120), label_dy: z.number(),
}).partial();
export const LinkPatch = z.strictObject({
  pts: z.array(Pt).min(2).max(6), color: Role, width: z.number().min(2).max(40), speed: z.number().min(0).max(600), opacity: z.number().min(0).max(1),
}).partial();
export const MorphState = z.strictObject({
  id: Id, extends: Id.optional(),
  parts: z.record(Id, PartPatch.nullable()).default({}),
  links: z.record(Id, LinkPatch.nullable()).default({}),
});
export const MorphObjectProps = z.strictObject({ continues: Id.optional(), states: z.array(MorphState).max(16).default([]), marks: Marks });
export type MorphObjectProps = z.infer<typeof MorphObjectProps>;

export const CheckpointProps = z.strictObject({ prompt: z.string().min(1).max(48), /** Required, unless the question is written on the board (`continues`). */ image: z.string().min(1).optional(),
  /** Packs with `behaviour.hand` and `board: "scroll"`: write the question on this scene's board instead of on a slide of its own. The board stays, and a later draw_board can continue this scene. */
  continues: Id.optional(),
  /** As in draw_board. */ scroll: z.number().int().min(-4320).max(4320).optional(),
  /** With `continues`: top left corner of the question, which is `width` wide and about 210 + 104 x options high. */
  at: Pt.optional(), width: z.number().min(500).max(1600).optional(),
  image_side: z.enum(["left", "right"]).default("left"),
  /** Shown in place of `image` once the answer is out, so the picture never gives it away. */
  reveal_image: z.string().min(1).optional(),
  marks: Marks });
export type CheckpointProps = z.infer<typeof CheckpointProps>;

export const TEMPLATE_PROPS = { draw_board: DrawBoardProps, morph_object: MorphObjectProps, illustration: IllustrationProps, checkpoint: CheckpointProps } as const;
export type TemplateName = keyof typeof TEMPLATE_PROPS;
/** Which event actions each template understands. */
export const TEMPLATE_ACTIONS: Record<TemplateName, readonly string[]> = {
  draw_board: ["draw", "erase", "emphasize", "swing", "point"],
  illustration: ["draw", "erase", "emphasize", "swing"],
  morph_object: ["morph", "draw", "erase", "emphasize", "swing"],
  checkpoint: ["show", "draw", "erase", "point"],
};

// ---------- scene spec (runs/<id>/scenes/<teacher>.json)
export const SceneEvent = z.strictObject({ anchor_phrase: z.string().min(2), action: z.string(), target: Id,
  /** Only for `point` (packs with `behaviour.pointer`): the pen goes to a mark that is already there and stays on it this long (2 s if left out), with no new ink. A stroke that is due ends it early. */
  for_s: z.number().min(0.5).max(20).optional(),
  /** Only for `point`: run along the mark (default), or stay on one spot. */
  how: z.enum(["trace", "hold"]).optional() });
export type SceneEvent = z.infer<typeof SceneEvent>;
export const Checkpoint = z.strictObject({
  kind: z.enum(["predict", "quiz"]),
  options: z.array(z.strictObject({ id: Id, text: z.string().min(1).max(24), /** One line for a learner who picked this wrong option (web lesson). */ why: z.string().min(1).max(140).optional() })).min(2).max(4),
  correct: Id,
  /** Narration is cut just before this phrase: the pause (interactive) or the timed think (video) sits there. */
  resume_phrase: z.string().min(2),
  think_s: z.number().min(2).max(10),
  /** Packs with `behaviour.hand` only: silence before the pause, so the pen can finish writing the question. Other packs ignore it. */
  write_s: z.number().min(0).max(5).optional(),
});
export type Checkpoint = z.infer<typeof Checkpoint>;
export const Scene = z.strictObject({
  id: Id, purpose: z.string().min(1), visual_idea: z.string().min(1),
  template: z.enum(["draw_board", "morph_object", "illustration", "checkpoint"]),
  props: z.record(z.string(), z.unknown()),
  narration: z.string().min(1),
  events: z.array(SceneEvent),
  checkpoint: Checkpoint.optional(),
  /** Packs with `behaviour.pointer` only: the mark the resting pen ends the scene on. Default: on its way to where the next scene starts. */
  rest_at: Id.optional(),
});
export type Scene = z.infer<typeof Scene>;
/** `title` is an addition to the PLAN.md contract: the web lesson needs a heading and a tab title. */
export const SceneSpec = z.strictObject({ title: z.string().min(1).max(80).optional(), style_pack: z.string().min(1), scenes: z.array(Scene).min(1) });
export type SceneSpec = z.infer<typeof SceneSpec>;

export const issuesOf = (e: z.ZodError, where: string) => e.issues.map((i) => `${where}${i.path.length ? "." + i.path.join(".") : ""}: ${i.message}`);
