# Style profile evidence — `lecturer`

5 source videos, analysed over the narrated span. Numbers are `median (min-max across videos)`.
Evidence frames are local only (`runs/_cache`, gitignored); the pack itself stores no imagery.
All sources are corpus train videos (manifest sha1 `08552d70`). Numbers come from the videos' frames and audio, not from corpus transcripts.

## Per-video measurements

| video | min | cuts/min | new elem/min | drawn ink | animated ink | pop ink | morph time | s between clears | frozen p95 s | wpm | pause s | pauses/min | words on screen | text↔speech | build mode (model) | visual lead s (n) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `rAof9Ld5sOg` | 9.4 | 0.0 | 4.7 | 0.7526 | 0.2333 | 0.0141 | 0.0007 | 281.0 | 6.24 | 165.8 | 0.81 | 15.59 | 3.0 | 0.0345 | drawn_live | -1.6 (17) |
| `bRZmfc1YFsQ` | 3.9 | 0.0 | 8.53 | 0.968 | 0.0118 | 0.0203 | 0.0026 | 232.1 | 1.46 | 171.4 | 0.47 | 14.22 | 3.0 | 0.2941 | drawn_live | 0.21 (20) |
| `N2PpRnFqnqY` | 7.3 | 0.0 | 2.34 | 0.4165 | 0.0402 | 0.5433 | 0.0009 | 435.4 | 1.92 | 172.4 | 0.5 | 14.75 | 1.0 | 0.25 | drawn_live | -0.92 (8) |
| `-rsYk4eCKnA` | 13.6 | 0.0 | 3.9 | 0.9499 | 0.0308 | 0.0192 | 0.0027 | 407.6 | 2.17 | 168.0 | 0.51 | 13.18 | 15.0 | 0.1604 | drawn_live | -0.26 (16) |
| `BDWqwcTtZa0` | 17.0 | 0.646 | 2.58 | 0.9314 | 0.0276 | 0.0411 | 0.0055 | 35.9 | 3.2 | 183.7 | 0.54 | 11.92 | 25.0 | 0.172 | drawn_live | 0.58 (19) |

## Pack summary

- **Canvas**: background `#000000` (flat), covering 0.968 (0.621-0.975) of the frame.
- **Palette roles**: `#000000` black = background; `#efe9e6` white = secondary; `#cbd749` yellow = default_ink; `#9017be` purple = thing_to_watch; `#839ad0` blue = secondary; `#c39c6d` yellow = secondary; `#e66b52` red = secondary; `#56bf59` green = secondary
- **Build**: mode `drawn_live` (videos agreeing: 1.0); accumulates = `True` (never_clears); 3.9 (2.34-8.53) new elements/min; an element takes 2.4 s (1.8-3.0) to build; 281.0 s (35.9-435.4) between clears.
- **Measured build evidence**: drawn 0.931 (0.416-0.968), animated 0.031 (0.012-0.233), pop 0.02 (0.014-0.543) of new ink; morph/move time 0.003 (0.001-0.005).
- **Rhythm**: 171.4 (165.8-183.7) wpm; pause 0.51 s (0.47-0.81), 14.22 (11.92-15.59) pauses/min; no-new-content hold p95 39.08 s (10.56-45.18), frozen hold p95 2.17 s (1.46-6.24); motion 0.146 (0.069-0.314) of the time; visual lead -0.26 s (-1.6-0.58); text lead -1.39 s (-1.41--1.36).
- **Text**: 3.0 (1.0-25.0) words on screen (p90 6.0 (3.0-34.0)); text area 0.1574 (0.0205-0.3014); line height 0.0748 (0.0444-0.1241) of frame height; text↔narration overlap 0.172 (0.035-0.294).
- **Attention devices**: colour_change (frequent, 4/5 videos), circling (frequent, 2/5 videos), cursor_pointing (frequent, 2/5 videos), underline (occasional, 2/5 videos), box_or_bracket (occasional, 2/5 videos)
- **Camera**: static
- **Visual moves** (share of lesson time): write_text_or_equation_stepwise 79%, draw_diagram_live 10%, annotate_existing 10%

## Palette usage (why each role)

| hex | name | role | ink share | presence | share of text ink | share of ink when present | videos |
|---|---|---|---|---|---|---|---|
| `#efe9e6` | white | secondary | 0.1316 (0.0-0.5182) | 0.7902 (0.0-1.0) | 0.0465 (0.0-0.4614) | 0.2009 (0.1219-0.5141) | 4 |
| `#cbd749` | yellow | default_ink | 0.1206 (0.0-0.5471) | 0.9081 (0.0-0.9871) | 0.3126 (0.0-0.5443) | 0.2938 (0.038-0.5918) | 4 |
| `#9017be` | purple | thing_to_watch | 0.1094 (0.0-0.3154) | 0.7725 (0.0-0.9279) | 0.1503 (0.0-0.3363) | 0.1559 (0.0312-0.2842) | 4 |
| `#839ad0` | blue | secondary | 0.0852 (0.0-0.1601) | 0.5298 (0.0-0.7337) | 0.0737 (0.0-0.3141) | 0.1485 (0.1207-0.2318) | 3 |
| `#c39c6d` | yellow | secondary | 0.0814 (0.0-0.3288) | 0.485 (0.0-1.0) | 0.0945 (0.0-0.2082) | 0.1447 (0.0855-0.2477) | 3 |
| `#e66b52` | red | secondary | 0.0664 (0.0-0.2017) | 0.3176 (0.0-1.0) | 0.057 (0.0-0.073) | 0.1464 (0.0736-0.2101) | 3 |
| `#56bf59` | green | secondary | 0.0572 (0.0-0.1685) | 0.6553 (0.0-0.9028) | 0.0507 (0.0-0.1329) | 0.1261 (0.1047-0.1487) | 3 |

Role confidence: `{"default_ink": {"top_text_pen_in_videos": "3/5", "video_model_named_same_hue_in": "3/5"}, "thing_to_watch": {"score": 452.4, "runner_up_score": 343.5, "in_videos": "4/5", "video_model_named_same_hue_in": "2/5", "confidence": "low", "note": "no single fixed emphasis colour across videos: pens rotate, and what marks the thing to watch is a switch to a pen not used for the surrounding marks"}}`

## Evidence frames

Build (one typical new element per video at +0, +1.5, +3, +6 s): ![build](../../runs/_cache/profile/_report/lecturer/build.jpg)

Text density (median and p90 keyframe per video, OCR boxes in green): ![text](../../runs/_cache/profile/_report/lecturer/text.jpg)

Rhythm (frame held during a p95 frozen hold): ![rhythm](../../runs/_cache/profile/_report/lecturer/rhythm.jpg)

## Text layout heatmap (share of text coverage, rows top→bottom)

```
0.032  0.033  0.016  0.028  0.057  0.057  0.020  0.010
0.024  0.078  0.041  0.022  0.021  0.031  0.030  0.020
0.018  0.028  0.021  0.015  0.016  0.022  0.035  0.012
0.020  0.034  0.026  0.025  0.025  0.019  0.021  0.007
0.016  0.022  0.021  0.015  0.010  0.011  0.008  0.004
0.002  0.006  0.005  0.004  0.004  0.004  0.003  0.002
```

## Video-model answers per video

| video | build mode | shares d/r/m/s | accumulates | clear | camera | default ink | emphasis | devices |
|---|---|---|---|---|---|---|---|---|
| `rAof9Ld5sOg` | drawn_live | 1.00/0.00/0.00/0.00 | True | never_clears | static | yellow | green | circling:frequent, colour_change:frequent, cursor_pointing:frequent |
| `bRZmfc1YFsQ` | drawn_live | 1.00/0.00/0.00/0.00 | True | never_clears | static | yellow | purple | circling:occasional, underline:occasional, colour_change:frequent |
| `N2PpRnFqnqY` | drawn_live | 0.95/0.05/0.00/0.00 | True | never_clears | occasional_pan_or_scroll | white | orange | colour_change:frequent, zoom:rare |
| `-rsYk4eCKnA` | drawn_live | 1.00/0.00/0.00/0.00 | True | never_clears | static | yellow | purple | colour_change:frequent, box_or_bracket:occasional |
| `BDWqwcTtZa0` | drawn_live | 0.85/0.05/0.05/0.05 | True | never_clears | occasional_pan_or_scroll | green | yellow | box_or_bracket:occasional, cursor_pointing:frequent, underline:occasional |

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
