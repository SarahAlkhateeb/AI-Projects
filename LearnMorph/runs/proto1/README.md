# proto1: one lesson, three looks (WS5 output prototype)

"Why your heart has four chambers", just under 3 minutes, one hand-written script and one narration, rendered three times.

| folder | look | what it is |
|---|---|---|
| `geometric-morph/` | A | dark canvas, solid shapes, one object that changes across scenes |
| `digital-blackboard/` | B | black board, coloured pen, drawn stroke by stroke and left on the board |
| `paper-notebook/` | C | B's scenes on warm paper with dark ink: a different palette and picture set, no new template |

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

## Pictures

The pictures are vector drawings (`assets/img/*.svg`), not image-model output: every Google image model returned HTTP 429
"limit: 0 ... Free Tier" for the key in `.env` on 27 Dec 2026. `scripts/images.ts` has therefore never completed a real
generation. `images/plan.json` lists six pictures it would replace (opening heart, checkpoint fish, two loops, for A and B); a
generated jpg takes precedence over the drawing with the same name. The labels on the two-loops picture were placed for the
drawing, so rerun the gate and look at that scene afterwards. The prompts were written for the first version (a heart in two halves, no
chambers), so revise them before spending anything.

## Spend

ElevenLabs: 3,693 characters (3,633 for clips + 60 for two test calls), about $0.30 at list price. Google: $0.
