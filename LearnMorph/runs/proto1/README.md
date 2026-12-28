# proto1: one lesson, three designed looks and two measured ones (WS5 output prototype)

"Why your heart has four chambers", just under 3 minutes, one hand-written script and one narration, rendered five times.

| folder | look | what it is |
|---|---|---|
| `geometric-morph/` | A | dark canvas, solid shapes, one object that changes across scenes |
| `digital-blackboard/` | B | black board, coloured pen, drawn stroke by stroke and left on the board |
| `paper-notebook/` | C | B's scenes on warm paper with dark ink: a different palette and picture set, no new template |
| `measured-lecturer/` | measured | black board and the pen habits measured from the lecturer videos |
| `measured-lecturer-vaccines/` | measured | the style-written vaccines lesson from `runs/lesson1/lecturer` in the lecturer look. A copy: only `style_pack` in its spec differs, and its audio and pictures live in `runs/lesson1/assets`, so the scripts below cannot rebuild it here |
| `measured-3b1b/` | measured | black canvas and the build, morph and colour habits measured from the 3b1b videos |

The first three were designed by eye. The two measured ones take their numbers and colours from `profiles/<teacher>/renderer_pack.json`;
the folder names are only the profile ids, and no teacher's name, voice, characters or artwork is used.

## Open it

- **Video:** `<look>/lesson.mp4`. Each question becomes a 3 s "Think" pause, then the answer.
- **Web lesson:** double-click `<look>/lesson.html`. One file, works offline. It stops three times and waits for an answer
  (click, press 1-3, or Skip). A wrong answer gets one line saying why.
- **Stills:** `<look>/stills/`. **Gate report:** `<look>/gate_report.json`.
- **Previous version of all three:** `lesson_v2.mp4` / `lesson_v2.html` (before the last small fixes: the wait at 0:31, scene changes, the blood drop's path, the thick wall).
- **Earlier versions of A and B:** `lesson_v1.mp4` / `lesson_v1.html` (2:45, before the review fixes) and `short/` (88 seconds).
  Both have known faults: v1 explains "lub-dub" wrongly, and in B's `short/` the arrows enter a ventricle and leave an atrium.

## Rebuild (from `remotion/`)

```bash
npx tsx scripts/tts.ts --run proto1 --pack geometric-morph        # narration; only changed lines are re-recorded
npx tsx scripts/loudness.ts --run proto1                          # masters the clips to about -16 LUFS
npx tsx scripts/draw_assets.ts --run proto1                       # pictures, from images/shapes.json
npx tsx scripts/gate.ts --run proto1 --pack geometric-morph       # layout gate, both exports, 2 frames per second
npx tsx scripts/build_web.ts --run proto1 --pack geometric-morph  # -> lesson.html
npx tsx scripts/render.ts --run proto1 --pack geometric-morph     # -> lesson.mp4 (loudness-normalised) + stills
```

`gate.ts` expects an MP4 of 120-180 s; `--length 60-90` checks a short cut.

Sources: `scenes/<look>.json`, `style_packs/<look>.json`, `assets/audio/`, `assets/img/`, `images/shapes.json`.
`assets/img_v1/` and `assets/audio_v1/` hold the pictures and narration of the earlier versions.

## Measured looks

A style pack may carry an optional `behaviour` block. A pack without it renders exactly as before.

| field | effect |
|---|---|
| `pointer.moving_share` | between strokes the pen stays on screen, goes to the mark an event targets or to the written word being spoken, and traces it; the share is how much of that time it moves |
| `pen.switches_per_min`, `pen.colors` | one pen for everything drawn, changed at that rate at the next element. Overrides the lesson's mark colours, so colour carries no meaning |
| `board` | `scroll`: a board the next scene does not continue moves up out of view (and back down when a scene returns to an earlier board). `clear` or absent: it fades |
| `element_build_s` | how long everything drawn on one anchor takes to appear, and how long a morph takes. Shortened when the next event comes sooner |
| `hand.px_per_s`, `hand.stroke_px` | `drawn_live` packs only. Everything is drawn at this pen speed with a line this thick, pictures included (from their own SVG outlines: plain paths and circles; anything else is wiped in as before). The pen may run up to 2 s behind the voice before it hurries. Quiz slides become a small picture and a written list instead of boxes |
| `attention_marks.per_min`, `.kinds` | some `emphasize` events also get a `circle`, `box` or `underline` drawn round their target, at most this often and only where it crosses no word. Goes away after 5 s |
| palette role `watch` | the colour that marks and parts turn to while an `emphasize` event is on them. A lesson that paints anything with it is rejected |

A checkpoint in the scene spec may carry `write_s` (0-5): silence before the pause so that a `hand` pack can finish writing the question. Other packs ignore it.

For a pack with `hand` the gate records `hand_lag` per scene (seconds): `finish`, how long after the next anchor something is still being drawn (fails above 2.2), and `start`, how long after its own anchor something is begun (recorded only; it grows when several things hang on one phrase). For every pack it fails if anything is still being drawn on the frame where a question pauses, because the web lesson freezes there.

A scene may carry `rest_at` (the id of one of its marks): in a pack with `pointer` the pen ends the scene there, from about a second before the cut. Without it the pen ends where the next scene starts drawing. Other packs ignore it.

The gate fails (`cut`) when a picture's drawing is cut off by its own box, by more than 1 px. Photos and filled panels may be cropped. It cannot see a drawing that already runs off the edge inside its own SVG file.

For a pack with `pointer` the gate also fails if the picture is completely still for more than 2 s, think pauses included.

```bash
# from the repository root: measures lesson.mp4 with the code that measured the teachers -> <look>/measured.json
uv run --no-sync --python cpython-3.12-macos-aarch64-none remotion/scripts/measure_look.py --pack measured-lecturer --teacher lecturer
```

In `measured-3b1b` the pack's yellow moved from `accent` to `watch`, and `accent` became white, so that yellow is only ever emphasis.
The lecturer pack's purple is too dark to read as text on black (about 2.5:1), so it is left out of the pen rotation.

## Pictures

The pictures are vector drawings (`assets/img/*.svg`), not image-model output: every Google image model returned HTTP 429
"limit: 0 ... Free Tier" for the key in `.env` on 27 Dec 2026. `scripts/images.ts` has therefore never completed a real
generation. `images/plan.json` lists six pictures it would replace (opening heart, checkpoint fish, two loops, for A and B); a
generated jpg takes precedence over the drawing with the same name. The labels on the two-loops picture were placed for the
drawing, so rerun the gate and look at that scene afterwards. The prompts were written for the first version (a heart in two halves, no
chambers), so revise them before spending anything.

## Spend

ElevenLabs: 3,693 characters (3,633 for clips + 60 for two test calls), about $0.30 at list price. Google: $0.
