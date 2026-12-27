# Style profile evidence — `3b1b`

3 source videos, analysed over the narrated span. Numbers are `median (min-max across videos)`.
Evidence frames are local only (`runs/_cache`, gitignored); the pack itself stores no imagery.
All sources are corpus train videos (manifest sha1 `08552d70`). Numbers come from the videos' frames and audio, not from corpus transcripts. `aircAruvnKk` is cut at 1022 s.

## Per-video measurements

| video | min | cuts/min | new elem/min | drawn ink | animated ink | pop ink | morph time | s between clears | frozen p95 s | wpm | pause s | pauses/min | words on screen | text↔speech | build mode (model) | visual lead s (n) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `WUvTyaaNkzM` | 16.5 | 0.0 | 7.1 | 0.0202 | 0.5485 | 0.4313 | 0.1459 | 39.6 | 5.51 | 178.3 | 0.59 | 16.76 | 3.0 | 0.3846 | prebuilt_morph | 1.92 (16) |
| `aircAruvnKk` | 17.0 | 0.118 | 7.31 | 0.013 | 0.6078 | 0.3792 | 0.1919 | 26.8 | 4.96 | 183.2 | 0.58 | 13.56 | 3.0 | 0.2407 | prebuilt_morph | -0.3 (15) |
| `spUNpyF58BY` | 19.3 | 0.727 | 4.57 | 0.0981 | 0.6453 | 0.2565 | 0.3531 | 21.4 | 4.38 | 184.9 | 0.6 | 14.27 | 6.0 | 0.2162 | prebuilt_morph | 0.87 (14) |

## Pack summary

- **Canvas**: background `#000000` (flat), covering 0.902 (0.888-0.91) of the frame.
- **Palette roles**: `#000000` black = background; `#6f7778` grey = secondary; `#66bdd9` blue = secondary; `#f4f3f3` white = default_ink; `#f5f13f` yellow = thing_to_watch; `#e67357` red = secondary
- **Build**: mode `prebuilt_morph` (videos agreeing: 1.0); accumulates = `False` (clears_between_ideas); 7.1 (4.57-7.31) new elements/min; an element takes 1.2 s (1.2-1.6) to build; 26.8 s (21.4-39.6) between clears.
- **Measured build evidence**: drawn 0.02 (0.013-0.098), animated 0.608 (0.548-0.645), pop 0.379 (0.257-0.431) of new ink; morph/move time 0.192 (0.146-0.353).
- **Rhythm**: 183.2 (178.3-184.9) wpm; pause 0.59 s (0.58-0.6), 14.27 (13.56-16.76) pauses/min; no-new-content hold p95 6.77 s (5.4-7.21), frozen hold p95 4.96 s (4.38-5.51); motion 0.441 (0.352-0.564) of the time; visual lead 0.87 s (-0.3-1.92); text lead 0.76 s (0.72-1.21).
- **Text**: 3.0 (3.0-6.0) words on screen (p90 9.0 (7.0-15.0)); text area 0.0536 (0.0392-0.0567); line height 0.0449 (0.0222-0.0583) of frame height; text↔narration overlap 0.241 (0.216-0.385).
- **Attention devices**: arrow (frequent, 3/3 videos), colour_change (frequent, 3/3 videos), circling (occasional, 2/3 videos), box_or_bracket (frequent, 2/3 videos)
- **Camera**: static
- **Visual moves** (share of lesson time): build_graph_or_plot 42%, transform_object 19%, annotate_existing 13%, animate_process 11%, side_by_side_comparison 4%, draw_diagram_live 3%

## Palette usage (why each role)

| hex | name | role | ink share | presence | share of text ink | share of ink when present | videos |
|---|---|---|---|---|---|---|---|
| `#6f7778` | grey | secondary | 0.3367 (0.3104-0.4225) | 0.7715 (0.2966-0.9061) | 0.214 (0.1699-0.2331) | 0.4746 (0.4179-0.5264) | 3 |
| `#66bdd9` | blue | secondary | 0.2099 (0.1289-0.2391) | 0.665 (0.6321-0.6661) | 0.3026 (0.1581-0.3909) | 0.1983 (0.1978-0.2592) | 3 |
| `#f4f3f3` | white | default_ink | 0.195 (0.0653-0.2472) | 0.9703 (0.8105-0.9795) | 0.4001 (0.2911-0.4043) | 0.2407 (0.0867-0.291) | 3 |
| `#f5f13f` | yellow | thing_to_watch | 0.0936 (0.0273-0.1839) | 0.5205 (0.2715-0.7203) | 0.0561 (0.0377-0.1569) | 0.1205 (0.0503-0.2807) | 3 |
| `#e67357` | red | secondary | 0.0267 (0.0109-0.0493) | 0.1986 (0.0439-0.4415) | 0.0272 (0.0033-0.0944) | 0.1123 (0.0583-0.4002) | 3 |

Role confidence: `{"default_ink": {"top_text_pen_in_videos": "2/3", "video_model_named_same_hue_in": "3/3"}, "thing_to_watch": {"score": 354.6, "runner_up_score": 98.7, "in_videos": "3/3", "video_model_named_same_hue_in": "3/3", "confidence": "high", "note": "one fixed emphasis colour"}}`

## Evidence frames

Build (one typical new element per video at +0, +1.5, +3, +6 s): ![build](../../runs/_cache/profile/_report/3b1b/build.jpg)

Text density (median and p90 keyframe per video, OCR boxes in green): ![text](../../runs/_cache/profile/_report/3b1b/text.jpg)

Rhythm (frame held during a p95 frozen hold): ![rhythm](../../runs/_cache/profile/_report/3b1b/rhythm.jpg)

## Text layout heatmap (share of text coverage, rows top→bottom)

```
0.023  0.031  0.046  0.053  0.045  0.032  0.032  0.015
0.020  0.034  0.038  0.035  0.034  0.032  0.032  0.020
0.018  0.025  0.029  0.027  0.026  0.026  0.027  0.010
0.013  0.013  0.016  0.023  0.016  0.016  0.017  0.009
0.009  0.012  0.013  0.022  0.011  0.011  0.015  0.011
0.007  0.010  0.009  0.012  0.007  0.007  0.007  0.004
```

## Video-model answers per video

| video | build mode | shares d/r/m/s | accumulates | clear | camera | default ink | emphasis | devices |
|---|---|---|---|---|---|---|---|---|
| `WUvTyaaNkzM` | prebuilt_morph | 0.05/0.15/0.75/0.05 | False | clears_between_ideas | occasional_pan_or_scroll | white | yellow | circling:occasional, arrow:frequent, colour_change:frequent, box_or_bracket:frequent |
| `aircAruvnKk` | prebuilt_morph | 0.00/0.10/0.90/0.00 | True | never_clears | static | white | yellow | box_or_bracket:frequent, colour_change:frequent, arrow:frequent |
| `spUNpyF58BY` | prebuilt_morph | 0.05/0.05/0.85/0.05 | False | clears_between_ideas | static | white | yellow | circling:occasional, arrow:frequent, colour_change:frequent, label_callout:frequent |

Video model: `gemini-3.5-flash-lite`.

## Method per field

| field | how it is measured |
|---|---|
| canvas.background / texture | modal colour of each 5 Hz frame (5-bit bins), median over the narrated span; texture = L* std inside background pixels |
| canvas.palette | k-means (k=8, seeded) in CIE Lab on eroded ink pixels of 1 Hz keyframes, merged at shades grouped into pens by hue (< 20 deg) per video and across videos; kept if in at least half the videos |
| palette roles | default_ink = pen with the largest share of ink inside OCR text boxes; thing_to_watch = saturated pen (chroma >= 40) maximising chroma x presence / share-of-ink-when-present; else secondary; confidence = stability across videos + agreement with the video model's colour word |
| canvas.pen_switches_per_min | per 1 Hz keyframe, the pen holding most of the newly added ink; count of changes of that pen per minute |
| build.new_elements_per_min | frame differencing at 5 Hz: persistent new ink (still there 0.4 s and 1 s later) grouped into episodes (gap <= 0.6 s, >= 15 px), excluding episodes with no net ink gain |
| build.mode_evidence_measured | each episode classed by tempo: drawn (>= 1 s, < 0.25 % of frame per s), pop (one step), animated (fast sustained); morph = motion with no net ink gain |
| build.mode / accumulates / clear_behaviour | video model, majority vote; only build.mode is checked in code (against drawn-ink share and morph rate) |
| build.seconds_between_clears | hard cuts (PySceneDetect ContentDetector) plus wipes (ink falls below 40 % of its 2 s maximum) |
| rhythm.wpm | words of the corpus TRAIN transcript over the speech window (the ASR drops phrases) |
| rhythm.pause_s / pauses_per_min | faster-whisper word timestamps (small.en, temperature 0, VAD split at 250 ms); pause = gap >= 0.25 s, leaving out gaps where the corpus has 2+ words the ASR lost |
| rhythm.no_new_content_* | runs of 5 Hz samples with no persistent new ink and < 0.4 % changed pixels. NOT a still screen: a moving pen tip or pointer stays under that |
| rhythm.frozen_* | runs with no new ink and at most 10 changed pixels (270-line analysis frame): the screen really is still |
| pointer.* | small mark = 10 px to 0.4 % of pixels changing; near_spoken_text = share of spoken on-screen words whose text box the mark is at; near_other_text = same for the other boxes on that frame |
| example timestamps | rates and shares: starts of the 3 one-minute windows closest to the video's value; durations: occurrences closest to the value |
| rhythm.visual_lead_s | video model pairs (phrase, event); phrase time re-read from word timestamps, event time snapped to the nearest frame-differencing onset within 2.5 s; lead = phrase - onset |
| rhythm.text_lead_s | code only: first OCR appearance of a content word vs nearest time it is spoken within +-10 s (1 s OCR cadence) |
| text.* | Apple Vision OCR (accurate) on 1 Hz keyframes: word tokens, union box area, line height, 6x8 coverage heatmap |
| text.ink_in_text_fraction | share of ink pixels that lie inside OCR text boxes (how much of what is drawn is writing) |
| text.text_narration_overlap | share of first-appearing on-screen content words (and bigrams) spoken within +-10 s |
| attention / camera / visual_moves | video model, closed vocabularies; devices kept if seen in 2+ videos (count given), moves if >= 3 % of move time; counts are estimates |
