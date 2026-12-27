# Style packs side by side

`median (min-max across source videos)`. *Ranges apart* = the two per-video ranges do not overlap. With 3 and 5 videos that is a description of these videos, not a statistical test.

| field | 3b1b | lecturer | ranges apart |
|---|---|---|---|
| new elements / min (`build.new_elements_per_min`) | 7.1 (4.57-7.31) | 3.9 (2.34-8.53) | no |
| seconds to build one element (`build.element_build_s`) | 1.2 (1.2-1.6) | 2.4 (1.8-3.0) | yes |
| new ink drawn slowly (pen) (`build.ink_share_drawn`) | 0.02 (0.013-0.098) | 0.931 (0.416-0.968) | yes |
| new ink animated in (`build.ink_share_animated`) | 0.608 (0.548-0.645) | 0.031 (0.012-0.233) | yes |
| new ink appearing in one step (`build.ink_share_pop`) | 0.379 (0.257-0.431) | 0.02 (0.014-0.543) | no |
| moves / morphs per min (`build.morphs_per_min`) | 4.36 (3.16-4.48) | 0.0 (0.0-0.18) | yes |
| seconds between canvas clears (`build.seconds_between_clears`) | 26.8 (21.4-39.6) | 281.0 (35.9-435.4) | no (unusable) |
| hard cuts / min (`build.cuts_per_min`) | 0.12 (0.0-0.73) | 0.0 (0.0-0.65) | no (unusable) |
| words per minute (`rhythm.wpm`) | 183.2 (178.3-184.9) | 171.4 (165.8-183.7) | no |
| wpm excluding pauses (`rhythm.articulation_wpm`) | 224.6 (220.4-230.1) | 200.3 (197.3-226.9) | no |
| median pause (s) (`rhythm.pause_s`) | 0.59 (0.58-0.6) | 0.51 (0.47-0.81) | no |
| p90 pause (s) (`rhythm.pause_p90_s`) | 1.17 (1.11-1.27) | 1.34 (0.94-2.16) | no |
| pauses / min (`rhythm.pauses_per_min`) | 14.27 (13.56-16.76) | 14.22 (11.92-15.59) | no |
| pauses >= 1 s / min (`rhythm.long_pauses_per_min`) | 2.85 (2.24-3.1) | 2.21 (1.03-5.44) | no |
| pauses during which the canvas changes (`rhythm.pauses_with_visual_change`) | 0.57 (0.409-0.665) | 0.307 (0.206-0.343) | yes |
| no-new-content hold p95 (s) (`rhythm.no_new_content_hold_p95_s`) | 6.77 (5.4-7.21) | 39.08 (10.56-45.18) | yes |
| time with no new content for 2 s+ (`rhythm.no_new_content_time_fraction`) | 0.349 (0.309-0.499) | 0.8 (0.508-0.896) | yes |
| frozen-screen hold p95 (s) (`rhythm.frozen_hold_p95_s`) | 4.96 (4.38-5.51) | 2.17 (1.46-6.24) | no |
| time frozen for 2 s+ (`rhythm.frozen_time_fraction`) | 0.204 (0.151-0.297) | 0.028 (0.0-0.15) | yes |
| pen/pointer moving while nothing new appears (`pointer.small_mark_in_no_new_content`) | 0.325 (0.3-0.388) | 0.843 (0.707-0.892) | yes |
| mark at the word being said (`pointer.near_spoken_text`) | 0.295 (0.267-0.357) | 0.465 (0.13-0.689) | no |
| mark at another word (`pointer.near_other_text`) | 0.113 (0.073-0.124) | 0.118 (0.087-0.183) | no |
| time with building or motion (`rhythm.motion_fraction`) | 0.441 (0.352-0.564) | 0.146 (0.069-0.314) | yes |
| visual lead (s) (`rhythm.visual_lead_s`) | 0.87 (-0.3-1.92) | -0.26 (-1.6-0.58) | no (unusable) |
| text lead (s) (`rhythm.text_lead_s`) | 0.76 (0.72-1.21) | -1.39 (-1.41--1.36) | yes (unusable) |
| words on screen (median) (`text.onscreen_words_median`) | 3.0 (3.0-6.0) | 3.0 (1.0-25.0) | no |
| words on screen (p90) (`text.onscreen_words_p90`) | 9.0 (7.0-15.0) | 6.0 (3.0-34.0) | no |
| tokens on screen incl. symbols (`text.onscreen_tokens_median`) | 10.0 (9.0-13.0) | 22.0 (4.0-30.0) | no |
| text area share of frame (`text.text_area_fraction`) | 0.0536 (0.0392-0.0567) | 0.1574 (0.0205-0.3014) | no |
| text line height / frame height (`text.text_height_fraction`) | 0.0449 (0.0222-0.0583) | 0.0748 (0.0444-0.1241) | no |
| share of ink that is writing (`text.ink_in_text_fraction`) | 0.132 (0.082-0.136) | 0.278 (0.075-0.921) | no |
| on-screen words also spoken (`text.text_narration_overlap`) | 0.241 (0.216-0.385) | 0.172 (0.035-0.294) | no |
| saturated pens in use (`canvas.pens_in_use`) | 2 (2-3) | 5 (2-5) | no |
| pen switches / min (`canvas.pen_switches_per_min`) | 10.32 (8.82-12.2) | 0.94 (0.0-1.71) | yes |
| ink share of frame (median) (`canvas.ink_coverage`) | 0.0929 (0.0751-0.0944) | 0.0287 (0.0215-0.3468) | no |
| build mode | prebuilt_morph (100% of videos) | drawn_live (100% of videos) | |
| canvas accumulates | False / clears_between_ideas | True / never_clears | |
| background | `#000000` flat | `#000000` flat | |
| palette roles | `#6f7778` secondary, `#66bdd9` secondary, `#f4f3f3` default_ink, `#f5f13f` thing_to_watch, `#e67357` secondary | `#efe9e6` secondary, `#cbd749` default_ink, `#9017be` thing_to_watch, `#839ad0` secondary, `#c39c6d` secondary, `#e66b52` secondary, `#56bf59` secondary | |
| emphasis colour confidence | high | low | |
| attention devices | arrow (frequent), colour_change (frequent), circling (occasional), box_or_bracket (frequent) | colour_change (frequent), circling (frequent), cursor_pointing (frequent), underline (occasional), box_or_bracket (occasional) | |
| camera | static; zoom in 1/3, pan/scroll in 1/3 | static; zoom in 0/5, pan/scroll in 2/5 | |
| visual moves | build_graph_or_plot 42%, transform_object 19%, annotate_existing 13%, animate_process 11%, side_by_side_comparison 4% | write_text_or_equation_stepwise 79%, draw_diagram_live 10%, annotate_existing 10% | |
| visual lead reliable | False | False | |

## Sanity checks

| check | result | basis |
|---|---|---|
| build mode differs | DIFFERS (descriptive) | mode label differs; drawn-ink share and morphs/min ranges are apart |
| rhythm differs | DIFFERS (descriptive) | motion fraction and no-new-content hold p95 ranges are apart (word rate overlaps and is not used) |
| text density differs | PARTIAL | words on screen, text area or share of ink that is writing apart; PARTIAL = medians differ 2x, ranges overlap |
| no teacher name, brand, character or font in a pack | PASS | banned-term scan of every string |
| re-run reproduces `-rsYk4eCKnA` | PASS | 68 numbers re-measured from the video file, 0 differ |
| re-run reproduces `WUvTyaaNkzM` | PASS | 72 numbers re-measured from the video file, 0 differ |
| re-run reproduces `aircAruvnKk` | PASS | 68 numbers re-measured from the video file, 0 differ |
| re-run reproduces `bRZmfc1YFsQ` | PASS | 70 numbers re-measured from the video file, 0 differ |

## Video-model comparison on `WUvTyaaNkzM`

| field | gemini-3.5-flash-lite | gemini-3.8-flash |
|---|---|---|
| build_mode | prebuilt_morph | prebuilt_morph |
| accumulates | False | False |
| clear_behaviour | clears_between_ideas | clears_between_ideas |
| camera | occasional_pan_or_scroll | occasional_pan_or_scroll |
| emphasis_colour | yellow | yellow |
| devices | ['arrow', 'box_or_bracket', 'circling', 'colour_change'] | ['arrow', 'box_or_bracket', 'colour_change', 'motion_draws_eye'] |
| top_moves | ['animate_process', 'build_graph_or_plot', 'insert_picture', 'transform_object'] | ['animate_process', 'build_graph_or_plot', 'side_by_side_comparison', 'transform_object'] |
| n_moves | 19 | 26 |
| visual_lead_median_s | 1.92 | 1.37 |
| visual_lead_n | 16 | 23 |
| usd | 0.0964 | 0.2398 |

Device overlap (Jaccard) 0.6, top-move overlap 0.6; agree = **True** (same build mode and accumulation, both overlaps >= 0.5, lead medians within 0.75 s).

## Not measured reliably

- Each pack's `fields` block gives every field's source (measured / model_judged / model_judged_checked) and reliability (stable / unstable / unusable).
- Unusable: visual lead, text lead, seconds between clears, longest accumulation, cuts, shot length, clear behaviour, attention device rates.
- Attention devices, camera, visual moves, build-mode label: video-model judgements, one run per video, repeatability not tested.
- Palette roles change with the set of videos; `lecturer` has no fixed emphasis colour.
- Palette, ink share, motion and new-element counts include on-screen characters, inserted pictures, photos and intro/end cards inside the narrated span.
- On-screen words: OCR of handwriting and equations is noisy; text density depends on subject as much as teacher.
- The small moving mark is any small change: a pen tip or pointer in drawn lessons, small animations in pre-built ones.
- Word rate counts the corpus captions (fillers included) over the ASR speech window.
- Source vintage and frame rate differ (10 to 60 fps, 2007 to 2018).

## Re-running

Measure with the native arm64 command: `uv run --python cpython-3.12-macos-aarch64-none learnmorph_profile.py`. `measure` crashes in the shared x86_64 `.venv`.

## API usage

| video | model | input tokens | output tokens | thought tokens | USD | note |
|---|---|---|---|---|---|---|
| `bRZmfc1YFsQ` | gemini-3.5-flash-lite | 67613 | 2622 | 0 | 0.0268 |  |
| `WUvTyaaNkzM` | gemini-3.5-flash-lite | 296215 | 3009 | 0 | 0.0964 |  |
| `WUvTyaaNkzM` | gemini-3.8-flash | 296215 | 3849 | 865 | 0.2398 |  |
| `aircAruvnKk` | gemini-3.5-flash-lite | 323959 | 3368 | 0 | 0.1056 |  |
| `spUNpyF58BY` | gemini-3.5-flash-lite | 341588 | 3076 | 0 | 0.1102 |  |
| `rAof9Ld5sOg` | gemini-3.5-flash-lite | 164692 | 2602 | 0 | 0.0559 |  |
| `N2PpRnFqnqY` | gemini-3.5-flash-lite | 126278 | 2448 | 0 | 0.044 |  |
| `-rsYk4eCKnA` | gemini-3.5-flash-lite | 236391 | 2780 | 0 | 0.0779 |  |
| `BDWqwcTtZa0` | gemini-3.5-flash-lite | 296215 | 3791 | 0 | 0.0983 |  |
| `ShzPtU7IOXs` | gemini-3.5-flash-lite | 143616 | 2644 | 0 | 0.0497 |  |
| `WUvTyaaNkzM` | gemini-4-carbon | None | None | None | None | stopped by hand after 9.5 min with no response; no usage returned. Upper bound = 296k input at $4/M + 10k output at $20/M |
| `WUvTyaaNkzM` | gemini-helium | None | None | None | None | client timeout at 300 s; no usage returned. Upper bound = 296k input at $1.50/M + 10k output at $7.50/M |
| `bRZmfc1YFsQ` | gemini-3.5-flash-lite | 67613 | 2685 | 0 | 0.027 | SDK 3.12 smoke test in the shared venv; result not used in the packs |
| `aircAruvnKk` | gemini-3.5-flash-lite | 295637 | 2696 | 0 | 0.0954 |  |

Reported total: **$1.03** (+ at most $1.90 if the calls that returned no usage were billed).
