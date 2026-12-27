# Style eval v2

Measures whether a generated lesson sounds like the real teacher, using authorship verifiers that are not LLMs,
real-text anchors, and controls. An LLM judge is included only as a diagnostic. Results and thresholds: `report.md`.

## Commands (run from the repo root)

```bash
uv run python eval/v2/validate.py                 # 1. validity on real text only -> results/validity.json
uv run python eval/v2/run.py --scripts runs/demo2/scripts/3b1b.md runs/demo3/scripts/3b1b.md \
    --teacher 3b1b --topic "How to spot a misleading chart" --tag baseline_3b1b \
    --pipeline-videos WUvTyaaNkzM aircAruvnKk spUNpyF58BY                            # 2. score scripts
uv run python eval/v2/run.py --scripts runs/*/scripts/*.md --teacher auto --topic "..."   # teacher from file name
uv run python eval/v2/run.py --scripts s.md --teacher 3b1b --reference-video <video_id>   # topic-matched mode
uv run python eval/v2/cross_topic.py              # does validity survive a change of subject?
uv run python eval/v2/thresholds.py --teacher 3b1b   # where real text lands, for setting bars
uv run --script eval/v2/luar.py                   # optional LUAR verifier, own throwaway environment
uv run python eval/v2/report.py                   # render report.md from results/ (--show <tag> prints one result)
uv run python eval/v2/human_kit.py build --scripts a.md=<video_id> ... --teacher 3b1b --tag kit1   # human test page
uv run python eval/v2/human_kit.py score --key eval/v2/human/kit1.key.json answers_*.json
uv run python eval/v2/test_v2.py                  # sanity checks, no corpus or network needed
```

`--no-llm` makes no API calls (no controls, no judge). `--no-judge` keeps the controls and skips Gemini.
Run one process per teacher side by side (about 80 s each without the judge). The judge is limited by the Gemini
free tier to about 12 calls a minute in total: with two processes set `LM_V2_GEMINI_RPM=6` for each.
Every LLM reply is cached in `cache/`, so a rerun with the same inputs is free and repeatable.

## What a run does

1. **Corpus.** Reads every transcript through `tools/corpus/load.py`, with `LM_ALLOW_FROZEN=1` set for that one call
   and restored after it. If the loader raises, or any manifest video is missing or empty, the run stops. The
   manifest's sha1 is stored in every result, and `report.py` refuses to mix results from different manifests.
2. **Topic masking** (`text.py`). Function words are kept; every other word becomes `*`, `*ing`, `*ed`, `*ly` or
   `*s`; numbers become `#`; ALL punctuation is dropped, because every transcript is an auto-caption that a model
   re-punctuated, so sentence ends reflect that step, not the speaker. No POS tagger is installed, so this is the tagger-free form of
   POSNoise / TextDistortion.
3. **Reference text for the teacher.** The frozen videos, always; under 2,000 frozen words is an error.
   `--reference-subject maths|non-maths` keeps only the frozen videos on that side and restricts both anchors to it.
   `--reference-video` uses one video: that inflates the score of ANY text on its topic (see `report.md`), so read
   it only as the gap to the controls on the same topic.
4. **Verifiers** (`verifiers.py`), each scoring "how much is this text like teacher T, compared with other
   educators": `imp` / `imp_margin` (General Impostors on masked character 4-grams), `delta_cos` (Cosine Delta on
   function-word rates; `delta_burrows` is reported but rejected), `lambdag` (LambdaG-style
   Kneser-Ney grammar likelihood ratio). Every educator is represented by the same number of words, and the query's
   own video is never in any profile. `luar.py` adds LUAR embeddings.
5. **Anchors, scored with the same code at the same length as each script.** Ceiling = real windows of the
   teacher from held-out videos. Floor = real windows of every other educator. `position` = 0 at the floor median,
   1 at the ceiling median. `beats_floor_share` = share of floor windows the script outscores.
6. **Controls scored like scripts**, five texts each (`--control-samples`): `unstyled` (writer model, topic only),
   `fewshot` (plus three real 300-word excerpts from any train video) and, with `--pipeline-videos <ids>`,
   `fewshot_equal` (excerpts only from the videos the scripts under test learned from). `fewshot_equal` is the fair
   comparison for a method; the others show what the model does alone and what more input buys.
7. **Nearest-educator rank** of the target teacher among all educators, per verifier.
8. **Discriminator** (`checks.py`): logistic regression on masked 1-2-grams, real teacher vs generated, held out by
   whole script and whole video. 0.5 = indistinguishable. Two controls calibrate it: real-vs-real same teacher
   (should be near 0.5) and real teacher vs other educators (shows the power available at this data size).
9. **Verbatim lift:** longest word n-gram shared with the teacher's corpus, against the same figure for real
   videos of the teacher and of other educators.
10. **Gemini judge** (`judge.py`), diagnostic only: order-swapped pairs, `cannot_tell` allowed, names hidden.

## Reading the output

`results/<tag>.json` -> `teachers.<id>.items[]`: one entry per script, plus `pooled/<teacher>` (all scripts
joined, for a sample near 2,000 words), and `unstyled1..5`, `fewshot1..5`, `fewshot_equal1..5` (`/<teacher>`). Each verifier entry carries its own
`validity` (real-text AUC at that length, and whether it is kept). Only verifiers with `keep: true` count.
`groups` averages over scripts for each kind; its interval resamples whole scripts and is `null` under 3 scripts.

## Statistics

The unit is the script (or the real video), never a single judgement, pair or chunk. Intervals resample whole
scripts or whole videos (`stats.cluster_bootstrap`) and are omitted when there are fewer than 3.

## Settings

`LM_WRITER_MODEL` (controls; default `claude-sonnet-5-5`, the model that wrote demo1-3), `LM_V2_JUDGE_MODEL`
(default `gemini-3.5-flash-lite`), `LM_V2_JUDGE_THINKING` (`LOW`), `LM_V2_GEMINI_RPM` (12), `LM_V2_MAX_USD` (8),
`LM_V2_OFFLINE=1` (cache only), `LM_ROOT` (main checkout, from a worktree).

## Human kit

Pass each script with the frozen video it shares a topic with (`script.md=<video_id>`), so that subject cannot give
the answer away. Both passages of a pair have exactly the same number of words, end on a sentence, and use only the
punctuation real captions use. The builder prints a leak check and writes nothing when it fails; `--allow-leaky`
writes the kit anyway, for an informal look, with a warning at the top of the key file. Without `--scripts` it builds
a sanity kit, the teacher against other real educators (`--controls 8`), which shows whether a person can do the
task at all. `--passage-words 80` gives a kit of 8 pairs that takes about 5 minutes. `--spell-numbers` writes every number in
words on both sides. It only changes the display and is off by default; it was decided on 27 Dec 2026 after seeing kit
results in which digits marked the generated side, and the key file of such a kit says so. The check looks at passage length, punctuation, words that mark one side, and words per sentence; the punctuation and word
limits are what real passages against real passages by the same teacher show by chance at that kit size, so an
honest kit still fails now and then (each limit is a 95th percentile). Everything in `human/` stays out of git.
