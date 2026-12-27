# Renderer notes: `3b1b`

Goes with `renderer_pack.json`. Every key there is required by `remotion/src/v3/schema.ts`, so an unstable value
cannot be left out: it is included and marked here. Unusable measurements are not in the file.

## What the renderer should do

1. Prepare objects, then animate them in (61% of new ink) or fade/pop them (38%); no hand drawing.
2. Transform and move existing objects about 4 times a minute.
3. Add about 7 new elements a minute, each built in about 1.2 s.
4. Something is building or moving 44% of the time; stretches with no new content reach about 7 s (p95).
5. A completely still frame is in style: frozen for 2 s+ 20% of the time, p95 5 s.
6. One idea at a time: clear the canvas between ideas (vote 2/3; timing not measured reliably).
7. Keep #f5f13f for the thing to watch and #f4f3f3 for text.
8. Short typeset labels: about 3 words on screen, 5% of the frame.
9. Direct attention with arrow, colour change, circling, box or bracket. Static camera; no on-screen characters.
10. Speech: about 183 words a minute, median pause 0.59 s, about 14 pauses a minute.

The schema has no field for the pointer, pen switches or scrolling: those need renderer behaviour.

## Where each value comes from

| key | value | source | reliability | note |
|---|---|---|---|---|
| `canvas.background` | "#000000" | measured | stable |  |
| `canvas.texture` | "none" | measured | stable |  |
| `canvas.palette` | see palette table | measured | unstable | required by the schema, so the median is used: treat as indicative. role assignment changes with the set of videos |
| `build.mode` | "morphed" | model_judged_checked | stable | agrees with measured drawn-ink share and morph rate |
| `build.new_elements_per_min` | 7.1 | measured | stable |  |
| `build.accumulates` | false | model_judged | unstable | required by the schema, so the median is used: treat as indicative. |
| `attention` | ["arrow", "colour_change", "circling", "box_or_bracket"] | model_judged | stable | only devices seen in all but at most one video; rarer ones are in style_pack.json with their counts |
| `rhythm.wpm` | 183.2 | measured | stable |  |
| `rhythm.pause_s` | 0.59 | measured | stable |  |
| `rhythm.still_hold_p95_s` | 6.77 | measured | stable |  Means NO NEW CONTENT for this long, not a frozen screen. |
| `text.onscreen_words_median` | 3.0 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `text.text_narration_overlap` | 0.241 | measured | unstable | required by the schema, so the median is used: treat as indicative. |
| `rhythm.visual_lead_s` | 0.2 | DESIGN CHOICE | not measured | the measured value is unusable |

## Palette

| role | hex | basis |
|---|---|---|
| ink | `#f4f3f3` | measured default_ink (white) |
| accent | `#f5f13f` | measured thing_to_watch (yellow) |
| cool | `#66bdd9` | measured blue pen, assigned by hue |
| warm | `#e67357` | measured red pen, assigned by hue |
| support | `#66bdd9` | DESIGN CHOICE: no pen of a fitting hue, uses the measured blue |
| muted | `#6f7778` | measured grey pen, assigned by hue |

## Left out as unusable

- `build.clear_behaviour`: video model said never_clears where a full wipe exists
- `build.seconds_between_clears`: scrolls and spinning plots read as clears, real wipes are missed
- `build.longest_accumulation_s`: depends on the same clear detection
- `build.cuts_per_min`: scrolls and rotating plots are detected as cuts
- `build.shot_len_s`: depends on the same cut detection
- `rhythm.visual_lead_s`: pairs picked by the video model at whole seconds; signs disagree
- `rhythm.text_lead_s`: handwriting is readable only once finished; few matched words
- `attention[].per_min_estimate`: model counts, not measured
