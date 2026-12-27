# Renderer notes: `lecturer`

Goes with `renderer_pack.json`. Every key there is required by `remotion/src/v3/schema.ts`, so an unstable value
cannot be left out: it is included and marked here. Unusable measurements are not in the file.

## What the renderer should do

1. Draw every element stroke by stroke (93% of new ink is drawn), about 2.4 s per element.
2. Add about 4 new elements a minute (videos range 2.34 to 8.53).
3. Almost no moves or morphs (0.0 a minute) and no transitions.
4. One board that accumulates; scroll to new space (scrolling reported in 2/5 videos) and wipe only when it is full. How often it clears was not measured reliably.
5. NEVER freeze the frame: keep a pen tip or pointer moving between strokes. It moves in 84% of the time when nothing new appears, and the screen is frozen for 2 s+ only 2.8% of the time.
6. Point at what is being said: the mark is at the spoken word's text 46% of the time, against 12% for other words on screen.
7. Stretches with no new content can be long (p95 39 s): talk over the board.
8. Palette: #cbd749 as the everyday pen, switch pen colour about 1 time a minute; no reliable fixed emphasis colour.
9. Text is handwritten and stays up (text height about 7% of the frame); the amount follows the subject (1 to 25 words).
10. Speech: about 171 words a minute, median pause 0.51 s, about 14 pauses a minute.

The schema has no field for the pointer, pen switches or scrolling: those need renderer behaviour.

## Where each value comes from

| key | value | source | reliability | note |
|---|---|---|---|---|
| `canvas.background` | "#000000" | measured | stable |  |
| `canvas.texture` | "none" | measured | stable |  |
| `canvas.palette` | see palette table | measured | unstable | required by the schema, so the median is used: treat as indicative. role assignment changes with the set of videos |
| `build.mode` | "drawn_live" | model_judged_checked | stable | agrees with measured drawn-ink share and morph rate |
| `build.new_elements_per_min` | 3.9 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `build.accumulates` | true | model_judged | stable |  |
| `attention` | ["colour_change"] | model_judged | unstable | only devices seen in all but at most one video; rarer ones are in style_pack.json with their counts |
| `rhythm.wpm` | 171.4 | measured | stable |  |
| `rhythm.pause_s` | 0.51 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `rhythm.still_hold_p95_s` | 39.08 | measured | unstable | required by the schema, so the median is used: treat as indicative. Means NO NEW CONTENT for this long, not a frozen screen. |
| `text.onscreen_words_median` | 3.0 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `text.text_narration_overlap` | 0.172 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `rhythm.visual_lead_s` | 0.0 | DESIGN CHOICE | not measured | the measured value is unusable |

## Palette

| role | hex | basis |
|---|---|---|
| ink | `#cbd749` | measured default_ink (yellow) |
| accent | `#9017be` | measured thing_to_watch (purple) |
| cool | `#839ad0` | measured blue pen, assigned by hue |
| warm | `#e66b52` | measured red pen, assigned by hue |
| support | `#56bf59` | measured green pen, assigned by hue |
| muted | `#efe9e6` | measured white pen, assigned by hue |

## Left out as unusable

- `build.clear_behaviour`: video model said never_clears where a full wipe exists
- `build.seconds_between_clears`: scrolls and spinning plots read as clears, real wipes are missed
- `build.longest_accumulation_s`: depends on the same clear detection
- `build.cuts_per_min`: scrolls and rotating plots are detected as cuts
- `build.shot_len_s`: depends on the same cut detection
- `rhythm.visual_lead_s`: pairs picked by the video model at whole seconds; signs disagree
- `rhythm.text_lead_s`: handwriting is readable only once finished; few matched words
- `attention[].per_min_estimate`: model counts, not measured
