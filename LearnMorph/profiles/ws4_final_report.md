# WS4 final report: visual and delivery style of the two teachers

## Videos that fed each pack

All are corpus **train** videos (manifest sha1 `08552d70b07387c9d5bb6e5e4fbfaba269051826`). `pack` stops if any source is not train. Word rate comes from the corpus train transcripts; every other number is measured from the videos' frames and audio. "speech transcript" below means my own word-timestamp transcription, used for timing.

- `3b1b` (3): `WUvTyaaNkzM` calculus overview, `aircAruvnKk` neural networks (cut at 1022 s), `spUNpyF58BY` Fourier transform
- `lecturer` (5): `rAof9Ld5sOg` derivatives, `bRZmfc1YFsQ` power rule, `N2PpRnFqnqY` derivative as a concept, `-rsYk4eCKnA` photosynthesis, `BDWqwcTtZa0` French Revolution

## The ten measures that separate them most

Median (lowest to highest video). In all ten the per-video ranges do not overlap. With 3 and 5 videos that describes these videos; it is not a statistical test. Word rate overlaps (178 to 185 against 166 to 184).

| measure | 3b1b | lecturer |
|---|---|---|
| New ink drawn slowly, as by a pen (share) | 0.02 (0.013 to 0.098) | 0.931 (0.416 to 0.968) |
| New ink animated in (share) | 0.608 (0.548 to 0.645) | 0.031 (0.012 to 0.233) |
| Moves or morphs per minute | 4.36 (3.16 to 4.48) | 0 (0 to 0.18) |
| Seconds to build one element | 1.2 (1.2 to 1.6) | 2.4 (1.8 to 3) |
| Share of time something is building or moving | 0.441 (0.352 to 0.564) | 0.146 (0.069 to 0.314) |
| Longest typical stretch with no new content, p95 (s) | 6.77 (5.4 to 7.21) | 39.08 (10.56 to 45.18) |
| Share of time the screen is frozen for 2 s or more | 0.204 (0.151 to 0.297) | 0.028 (0 to 0.15) |
| Pen or pointer moving while nothing new appears (share) | 0.325 (0.3 to 0.388) | 0.843 (0.707 to 0.892) |
| Pen colour switches per minute | 10.32 (8.82 to 12.2) | 0.94 (0 to 1.71) |
| Share of pauses with something changing on screen | 0.57 (0.409 to 0.665) | 0.307 (0.206 to 0.343) |

## What a renderer should do differently

Loadable packs: `<teacher>/renderer_pack.json`, with the basis of every value in `renderer_pack.notes.md`.

### 3b1b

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

### lecturer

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

## Every number in the `3b1b` pack

Median (lowest to highest video) where the field varies by video.

| field | value | measured from | source | reliability |
|---|---|---|---|---|
| `canvas.background` | #000000 | frames | measured | stable |
| `canvas.background_share` | 0.902 (0.888 to 0.91) | frames | measured | stable |
| `canvas.texture` | flat | frames | measured | stable |
| `canvas.texture_L_std` | 0.582 (0.322 to 0.59) | frames | measured | stable |
| `canvas.pens_in_use` | 2 (2 to 3) | frames | measured | stable |
| `canvas.pen_switches_per_min` | 10.32 (8.82 to 12.2) | frames | measured | stable |
| `canvas.ink_coverage` | 0.0929 (0.0751 to 0.0944) | frames | measured | stable |
| `canvas.ink_coverage_p95` | 0.1674 (0.1213 to 0.2373) | frames | measured | unstable |
| `build.mode` | prebuilt_morph | Gemini | model_judged_checked | stable |
| `build.mode_agreement_across_videos` | 1 | Gemini | model_judged | stable |
| `build.mode_evidence_measured.ink_share_drawn` | 0.02 (0.013 to 0.098) | frames | measured | unstable |
| `build.mode_evidence_measured.ink_share_animated` | 0.608 (0.548 to 0.645) | frames | measured | stable |
| `build.mode_evidence_measured.ink_share_pop` | 0.379 (0.257 to 0.431) | frames | measured | stable |
| `build.mode_evidence_measured.morph_time_fraction` | 0.192 (0.146 to 0.353) | frames | measured | unstable |
| `build.mode_evidence_measured.morphs_per_min` | 4.36 (3.16 to 4.48) | frames | measured | stable |
| `build.mode_evidence_measured.build_time_fraction` | 0.319 (0.258 to 0.41) | frames | measured | stable |
| `build.new_elements_per_min` | 7.1 (4.57 to 7.31) | frames | measured | stable |
| `build.element_build_s` | 1.2 (1.2 to 1.6) | frames | measured | stable |
| `build.accumulates` | False | Gemini | model_judged | unstable |
| `build.accumulates_agreement_across_videos` | 0.67 | Gemini | model_judged | stable |
| `build.accumulates_vote` | 2/3 | Gemini | model_judged | stable |
| `build.clear_behaviour` | clears_between_ideas | Gemini | model_judged | unusable |
| `build.seconds_between_clears` | 26.8 (21.4 to 39.6) | frames + shot detection | measured | unusable |
| `build.longest_accumulation_s` | 185.8 (170.8 to 214.7) | frames + shot detection | measured | unusable |
| `build.cuts_per_min` | 0.12 (0 to 0.73) | frames (shot detection) | measured | unusable |
| `build.shot_len_s` | 378.5 (65.07 to 988.35) | frames (shot detection) | measured | unusable |
| `camera.behaviour` | static | Gemini | model_judged | unstable |
| `camera.agreement_across_videos` | 0.67 | Gemini | model_judged | unstable |
| `camera.zoom_used_in_videos` | 1/3 | Gemini | model_judged | unstable |
| `camera.pan_or_scroll_used_in_videos` | 1/3 | Gemini | model_judged | unstable |
| `rhythm.wpm` | 183.2 (178.3 to 184.9) | corpus train transcript over the speech window | measured | stable |
| `rhythm.articulation_wpm` | 224.6 (220.4 to 230.1) | speech transcript | measured | stable |
| `rhythm.wpm_slow_minute` | 172 (165 to 177) | speech transcript | measured | stable |
| `rhythm.wpm_fast_minute` | 195 (192 to 202) | speech transcript | measured | stable |
| `rhythm.pause_s` | 0.59 (0.58 to 0.6) | speech transcript | measured | stable |
| `rhythm.pause_p90_s` | 1.17 (1.11 to 1.27) | speech transcript | measured | stable |
| `rhythm.pauses_per_min` | 14.27 (13.56 to 16.76) | speech transcript | measured | stable |
| `rhythm.long_pauses_per_min` | 2.85 (2.24 to 3.1) | speech transcript | measured | stable |
| `rhythm.silence_fraction` | 0.196 (0.169 to 0.206) | speech transcript | measured | stable |
| `rhythm.pauses_with_visual_change` | 0.57 (0.409 to 0.665) | speech transcript + frames | measured | stable |
| `rhythm.visual_lead_s` | 0.87 (-0.3 to 1.92) | Gemini pairs, timed with transcript and frames (UNRELIABLE) | model_judged | unusable |
| `rhythm.text_lead_s` | 0.76 (0.72 to 1.21) | OCR + speech transcript (weak) | measured | unusable |
| `rhythm.no_new_content_hold_p95_s` | 6.77 (5.4 to 7.21) | frames | measured | stable |
| `rhythm.no_new_content_hold_median_s` | 1 (1 to 1.4) | frames | measured | stable |
| `rhythm.no_new_content_holds_per_min` | 5.3 (4.41 to 6.86) | frames | measured | stable |
| `rhythm.no_new_content_time_fraction` | 0.349 (0.309 to 0.499) | frames | measured | unstable |
| `rhythm.frozen_hold_p95_s` | 4.96 (4.38 to 5.51) | frames | measured | stable |
| `rhythm.frozen_time_fraction` | 0.204 (0.151 to 0.297) | frames | measured | unstable |
| `rhythm.pauses_with_lost_speech` | 0 (0 to 0) | speech transcript vs corpus transcript | measured | stable |
| `rhythm.asr_missed_word_share` | 0.01 (0.01 to 0.01) | speech transcript vs corpus transcript | measured | stable |
| `rhythm.motion_fraction` | 0.441 (0.352 to 0.564) | frames | measured | stable |
| `text.onscreen_words_median` | 3 (3 to 6) | OCR | measured | unstable |
| `text.onscreen_words_p90` | 9 (7 to 15) | OCR | measured | unstable |
| `text.onscreen_tokens_median` | 10 (9 to 13) | OCR | measured | stable |
| `text.text_present_fraction` | 0.947 (0.933 to 0.958) | OCR | measured | stable |
| `text.text_area_fraction` | 0.0536 (0.0392 to 0.0567) | OCR | measured | stable |
| `text.text_height_fraction` | 0.0449 (0.0222 to 0.0583) | OCR | measured | stable |
| `text.ink_in_text_fraction` | 0.132 (0.082 to 0.136) | OCR + frames | measured | stable |
| `text.text_narration_overlap` | 0.241 (0.216 to 0.385) | OCR + speech transcript | measured | unstable |
| `text.text_narration_overlap_bigram` | 0.171 (0.096 to 0.204) | OCR + speech transcript | measured | unstable |
| `text.narration_shown_fraction` | 0.207 (0.181 to 0.286) | OCR + speech transcript | measured | unstable |
| `pointer.small_mark_time_fraction` | 0.301 (0.228 to 0.31) | frames | measured | stable |
| `pointer.small_mark_in_no_new_content` | 0.325 (0.3 to 0.388) | frames | measured | stable |
| `pointer.near_spoken_text` | 0.295 (0.267 to 0.357) | frames + OCR + speech transcript | measured | stable |
| `pointer.near_other_text` | 0.113 (0.073 to 0.124) | frames + OCR + speech transcript | measured | stable |
| `pointer.freeze_frame_ok` | True | rule on frozen_time_fraction | measured | stable |
| `pointer.renderer_note` | The screen is often completely still between builds; holding a frame is in style. | rule on frozen_time_fraction | measured | stable |

Palette (frames; text share uses OCR; roles assigned in code, checked against Gemini):

| role | hex | share of ink | share of text ink | videos |
|---|---|---|---|---|
| background | `#000000` | n/a | n/a | all |
| secondary | `#6f7778` | 0.3367 (0.3104 to 0.4225) | 0.214 (0.1699 to 0.2331) | 3 |
| secondary | `#66bdd9` | 0.2099 (0.1289 to 0.2391) | 0.3026 (0.1581 to 0.3909) | 3 |
| default_ink | `#f4f3f3` | 0.195 (0.0653 to 0.2472) | 0.4001 (0.2911 to 0.4043) | 3 |
| thing_to_watch | `#f5f13f` | 0.0936 (0.0273 to 0.1839) | 0.0561 (0.0377 to 0.1569) | 3 |
| secondary | `#e67357` | 0.0267 (0.0109 to 0.0493) | 0.0272 (0.0033 to 0.0944) | 3 |

Emphasis colour confidence: **high** (same hue in 3/3 videos; Gemini named it in 3/3).

Attention devices and visual moves (Gemini; counts are its estimates):

| device or move | value | videos |
|---|---|---|
| arrow | frequent | 3/3 |
| colour_change | frequent | 3/3 |
| circling | occasional | 2/3 |
| box_or_bracket | frequent | 2/3 |
| build_graph_or_plot | 42% of move time | 2 |
| transform_object | 19% of move time | 3 |
| annotate_existing | 13% of move time | 2 |
| animate_process | 11% of move time | 3 |
| side_by_side_comparison | 4% of move time | 1 |
| draw_diagram_live | 3% of move time | 2 |

Where text sits (OCR), share by row from top to bottom: 28%, 24%, 19%, 12%, 10%, 6%.

## Every number in the `lecturer` pack

Median (lowest to highest video) where the field varies by video.

| field | value | measured from | source | reliability |
|---|---|---|---|---|
| `canvas.background` | #000000 | frames | measured | stable |
| `canvas.background_share` | 0.968 (0.621 to 0.975) | frames | measured | stable |
| `canvas.texture` | flat | frames | measured | stable |
| `canvas.texture_L_std` | 0.259 (0.235 to 1.216) | frames | measured | unstable |
| `canvas.pens_in_use` | 5 (2 to 5) | frames | measured | unstable |
| `canvas.pen_switches_per_min` | 0.94 (0 to 1.71) | frames | measured | unstable |
| `canvas.ink_coverage` | 0.0287 (0.0215 to 0.3468) | frames | measured | unstable |
| `canvas.ink_coverage_p95` | 0.0604 (0.0357 to 0.3696) | frames | measured | unstable |
| `build.mode` | drawn_live | Gemini | model_judged_checked | stable |
| `build.mode_agreement_across_videos` | 1 | Gemini | model_judged | stable |
| `build.mode_evidence_measured.ink_share_drawn` | 0.931 (0.416 to 0.968) | frames | measured | unstable |
| `build.mode_evidence_measured.ink_share_animated` | 0.031 (0.012 to 0.233) | frames | measured | unstable |
| `build.mode_evidence_measured.ink_share_pop` | 0.02 (0.014 to 0.543) | frames | measured | unstable |
| `build.mode_evidence_measured.morph_time_fraction` | 0.003 (0.001 to 0.005) | frames | measured | stable |
| `build.mode_evidence_measured.morphs_per_min` | 0 (0 to 0.18) | frames | measured | unstable |
| `build.mode_evidence_measured.build_time_fraction` | 0.146 (0.068 to 0.314) | frames | measured | unstable |
| `build.new_elements_per_min` | 3.9 (2.34 to 8.53) | frames | measured | unstable |
| `build.element_build_s` | 2.4 (1.8 to 3) | frames | measured | stable |
| `build.accumulates` | True | Gemini | model_judged | stable |
| `build.accumulates_agreement_across_videos` | 1 | Gemini | model_judged | stable |
| `build.accumulates_vote` | 5/5 | Gemini | model_judged | stable |
| `build.clear_behaviour` | never_clears | Gemini | model_judged | unusable |
| `build.seconds_between_clears` | 281 (35.9 to 435.4) | frames + shot detection | measured | unusable |
| `build.longest_accumulation_s` | 360.3 (232.1 to 477.3) | frames + shot detection | measured | unusable |
| `build.cuts_per_min` | 0 (0 to 0.65) | frames (shot detection) | measured | unusable |
| `build.shot_len_s` | 435.4 (35.9 to 815.16) | frames (shot detection) | measured | unusable |
| `camera.behaviour` | static | Gemini | model_judged | unstable |
| `camera.agreement_across_videos` | 0.6 | Gemini | model_judged | unstable |
| `camera.zoom_used_in_videos` | 0/5 | Gemini | model_judged | unstable |
| `camera.pan_or_scroll_used_in_videos` | 2/5 | Gemini | model_judged | unstable |
| `rhythm.wpm` | 171.4 (165.8 to 183.7) | corpus train transcript over the speech window | measured | stable |
| `rhythm.articulation_wpm` | 200.3 (197.3 to 226.9) | speech transcript | measured | stable |
| `rhythm.wpm_slow_minute` | 160 (127 to 169) | speech transcript | measured | stable |
| `rhythm.wpm_fast_minute` | 192 (181 to 218) | speech transcript | measured | stable |
| `rhythm.pause_s` | 0.51 (0.47 to 0.81) | speech transcript | measured | unstable |
| `rhythm.pause_p90_s` | 1.34 (0.94 to 2.16) | speech transcript | measured | unstable |
| `rhythm.pauses_per_min` | 14.22 (11.92 to 15.59) | speech transcript | measured | stable |
| `rhythm.long_pauses_per_min` | 2.21 (1.03 to 5.44) | speech transcript | measured | unstable |
| `rhythm.silence_fraction` | 0.149 (0.131 to 0.269) | speech transcript | measured | unstable |
| `rhythm.pauses_with_visual_change` | 0.307 (0.206 to 0.343) | speech transcript + frames | measured | stable |
| `rhythm.visual_lead_s` | -0.26 (-1.6 to 0.58) | Gemini pairs, timed with transcript and frames (UNRELIABLE) | model_judged | unusable |
| `rhythm.text_lead_s` | -1.39 (-1.41 to -1.36) | OCR + speech transcript (weak) | measured | unusable |
| `rhythm.no_new_content_hold_p95_s` | 39.08 (10.56 to 45.18) | frames | measured | unstable |
| `rhythm.no_new_content_hold_median_s` | 1.2 (0.8 to 2.1) | frames | measured | unstable |
| `rhythm.no_new_content_holds_per_min` | 3.17 (2.52 to 5.43) | frames | measured | unstable |
| `rhythm.no_new_content_time_fraction` | 0.8 (0.508 to 0.896) | frames | measured | stable |
| `rhythm.frozen_hold_p95_s` | 2.17 (1.46 to 6.24) | frames | measured | unstable |
| `rhythm.frozen_time_fraction` | 0.028 (0 to 0.15) | frames | measured | unstable |
| `rhythm.pauses_with_lost_speech` | 0.058 (0 to 0.131) | speech transcript vs corpus transcript | measured | unstable |
| `rhythm.asr_missed_word_share` | 0.078 (0.01 to 0.132) | speech transcript vs corpus transcript | measured | unstable |
| `rhythm.motion_fraction` | 0.146 (0.069 to 0.314) | frames | measured | unstable |
| `text.onscreen_words_median` | 3 (1 to 25) | OCR | measured | unstable |
| `text.onscreen_words_p90` | 6 (3 to 34) | OCR | measured | unstable |
| `text.onscreen_tokens_median` | 22 (4 to 30) | OCR | measured | unstable |
| `text.text_present_fraction` | 0.982 (0.614 to 0.998) | OCR | measured | stable |
| `text.text_area_fraction` | 0.1574 (0.0205 to 0.3014) | OCR | measured | unstable |
| `text.text_height_fraction` | 0.0748 (0.0444 to 0.1241) | OCR | measured | unstable |
| `text.ink_in_text_fraction` | 0.278 (0.075 to 0.921) | OCR + frames | measured | unstable |
| `text.text_narration_overlap` | 0.172 (0.035 to 0.294) | OCR + speech transcript | measured | unstable |
| `text.text_narration_overlap_bigram` | 0.042 (0 to 0.131) | OCR + speech transcript | measured | unstable |
| `text.narration_shown_fraction` | 0.131 (0.054 to 0.232) | OCR + speech transcript | measured | unstable |
| `pointer.small_mark_time_fraction` | 0.864 (0.76 to 0.923) | frames | measured | stable |
| `pointer.small_mark_in_no_new_content` | 0.843 (0.707 to 0.892) | frames | measured | stable |
| `pointer.near_spoken_text` | 0.465 (0.13 to 0.689) | frames + OCR + speech transcript | measured | unstable |
| `pointer.near_other_text` | 0.118 (0.087 to 0.183) | frames + OCR + speech transcript | measured | unstable |
| `pointer.freeze_frame_ok` | False | rule on frozen_time_fraction | measured | stable |
| `pointer.renderer_note` | Do NOT freeze the frame: keep a pen tip or pointer moving between strokes, at what is being said. 'No new content' here does not mean a still screen. | rule on frozen_time_fraction | measured | stable |

Palette (frames; text share uses OCR; roles assigned in code, checked against Gemini):

| role | hex | share of ink | share of text ink | videos |
|---|---|---|---|---|
| background | `#000000` | n/a | n/a | all |
| secondary | `#efe9e6` | 0.1316 (0 to 0.5182) | 0.0465 (0 to 0.4614) | 4 |
| default_ink | `#cbd749` | 0.1206 (0 to 0.5471) | 0.3126 (0 to 0.5443) | 4 |
| thing_to_watch | `#9017be` | 0.1094 (0 to 0.3154) | 0.1503 (0 to 0.3363) | 4 |
| secondary | `#839ad0` | 0.0852 (0 to 0.1601) | 0.0737 (0 to 0.3141) | 3 |
| secondary | `#c39c6d` | 0.0814 (0 to 0.3288) | 0.0945 (0 to 0.2082) | 3 |
| secondary | `#e66b52` | 0.0664 (0 to 0.2017) | 0.057 (0 to 0.073) | 3 |
| secondary | `#56bf59` | 0.0572 (0 to 0.1685) | 0.0507 (0 to 0.1329) | 3 |

Emphasis colour confidence: **low** (same hue in 4/5 videos; Gemini named it in 2/5).

Attention devices and visual moves (Gemini; counts are its estimates):

| device or move | value | videos |
|---|---|---|
| colour_change | frequent | 4/5 |
| circling | frequent | 2/5 |
| cursor_pointing | frequent | 2/5 |
| underline | occasional | 2/5 |
| box_or_bracket | occasional | 2/5 |
| write_text_or_equation_stepwise | 79% of move time | 5 |
| draw_diagram_live | 10% of move time | 3 |
| annotate_existing | 10% of move time | 3 |

Where text sits (OCR), share by row from top to bottom: 25%, 27%, 17%, 18%, 11%, 3%.

## Changes made after the independent review

- Word rate now comes from the corpus train transcripts; pauses where the corpus has words the ASR lost are left out. It no longer counts towards telling the teachers apart.
- `still_hold*` is renamed `no_new_content*`. New `frozen*` and `pointer*` fields. The review's 40 px threshold missed the small pen dot in the 15 fps videos, so 10 px is used.
- Clears, cuts, shot length, both lead times and device rates are marked unusable; every field carries a source and a reliability label.
- Sanity checks say DIFFERS (descriptive) instead of PASS.
- The renderer schema requires every key, so unstable values could not be omitted from `renderer_pack.json`; they are marked in the notes.
- `cursor_pointing` (2 of 5 lecturer videos) is kept in `style_pack.json` with its count, not in the renderer's attention list.

## Spend

$1.03 reported Gemini spend. Two early calls to stronger models never returned usage; if both were billed, add at most $1.90 ($2.93 total), under the $6 limit. Per call: `comparison.md`.

## How to re-run

```bash
uv run --python cpython-3.12-macos-aarch64-none learnmorph_profile.py pack
```

`measure` and `repro` must use this native arm64 command: they crash in the shared x86_64 `.venv`. `.venv` was not rebuilt.

## Not run, not done

- The review fixes have not been independently re-reviewed.
- Gemini was run once per video, so its judgements have no repeatability check.
- Re-measurement was checked on 4 of the 8 videos (`bRZmfc1YFsQ`, `-rsYk4eCKnA`, `aircAruvnKk`, `WUvTyaaNkzM`), not all.
- `renderer_pack.json` passes the renderer's schema and six-role check, but no lesson was rendered with it. `style_pack.json` is the measured record and is not loadable as is.
- `pack` was not tried in the shared `.venv`. No new paid API calls were made for the review fixes. Nothing under `remotion/` was edited.
- Characters, inserted pictures and intro or end cards inside the narrated span are not masked out of the frame measures.
- Nothing is committed.

## Check output, run after the last code edit

```text
$ uvx ruff check learnmorph_profile.py
All checks passed!
$ uvx ruff format --check learnmorph_profile.py
1 file already formatted
$ learnmorph_profile.py repro --video-id=bRZmfc1YFsQ
bRZmfc1YFsQ: 70 numbers re-measured, 0 differ 
$ learnmorph_profile.py repro --video-id=-rsYk4eCKnA
-rsYk4eCKnA: 68 numbers re-measured, 0 differ 
$ learnmorph_profile.py repro --video-id=aircAruvnKk
aircAruvnKk: 68 numbers re-measured, 0 differ 
$ learnmorph_profile.py pack
[profile 23:13:32] check DIFFERS (descriptive): build mode differs (mode label differs; drawn-ink share and morphs/min ranges are apart)
[profile 23:13:32] check DIFFERS (descriptive): rhythm differs (motion fraction and no-new-content hold p95 ranges are apart (word rate overlaps and is not used))
[profile 23:13:32] check PARTIAL: text density differs (words on screen, text area or share of ink that is writing apart; PARTIAL = medians differ 2x, ranges overlap)
[profile 23:13:32] check PASS: no teacher name, brand, character or font in a pack (banned-term scan of every string)
[profile 23:13:32] check PASS: re-run reproduces `-rsYk4eCKnA` (68 numbers re-measured from the video file, 0 differ)
[profile 23:13:32] check PASS: re-run reproduces `WUvTyaaNkzM` (64 numbers re-measured from the video file, 0 differ)
[profile 23:13:32] check PASS: re-run reproduces `aircAruvnKk` (68 numbers re-measured from the video file, 0 differ)
[profile 23:13:32] check PASS: re-run reproduces `bRZmfc1YFsQ` (70 numbers re-measured from the video file, 0 differ)
$ learnmorph_profile.py export-renderer
[profile 23:13:32] 3b1b: wrote renderer_pack.json + renderer_pack.notes.md
[profile 23:13:32] lecturer: wrote renderer_pack.json + renderer_pack.notes.md
$ (cd remotion && npx --no-install tsx validate_pack.mts)   # StylePack.safeParse + validateSpec
3b1b StylePack.safeParse: OK | style_pack issues from validateSpec: []
lecturer StylePack.safeParse: OK | style_pack issues from validateSpec: []
control, the measured pack is rejected: true
$ (cd remotion && npx --no-install tsc --noEmit)
exit 0
$ uv run --extra dev pytest -q
x.....................................................................   [100%]
69 passed, 1 xfailed in 2.85s
$ ./check.sh
== ruff (Python lint) ==
Found 99 errors.
exit 1 (findings in learnmorph_profile.py: 0)
$ learnmorph_profile.py repro --video-id=WUvTyaaNkzM
WUvTyaaNkzM: 72 numbers re-measured, 0 differ 
$ learnmorph_profile.py pack && export-renderer   # rerun to record the line above
[profile 23:18:42] check PASS: re-run reproduces `-rsYk4eCKnA` (68 numbers re-measured from the video file, 0 differ)
[profile 23:18:42] check PASS: re-run reproduces `WUvTyaaNkzM` (72 numbers re-measured from the video file, 0 differ)
[profile 23:18:42] check PASS: re-run reproduces `aircAruvnKk` (68 numbers re-measured from the video file, 0 differ)
[profile 23:18:42] check PASS: re-run reproduces `bRZmfc1YFsQ` (70 numbers re-measured from the video file, 0 differ)
[profile 23:18:43] 3b1b: wrote renderer_pack.json + renderer_pack.notes.md
[profile 23:18:43] lecturer: wrote renderer_pack.json + renderer_pack.notes.md
```
