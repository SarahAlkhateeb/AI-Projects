# lesson_web

The page around the lesson: a Remotion Player that plays a compiled scene spec, stops at each checkpoint until the
learner answers or skips, explains a wrong answer (the option's `why` in the spec), and shows the phrase being spoken as a
caption. While a question is open the caption is the question, never the answer.

- `src/main.tsx`: the shell. It imports the same `SceneLesson` composition the MP4 is rendered from
  (`remotion/src/v3/SceneLesson.tsx`), so the two exports cannot drift apart. No lesson content lives here.
- `src/shell.css`: page styles; colours come from the style pack's palette.
- `fonts/`: a local cache, not in git. The first build downloads the Outfit woff2 files here (so it needs a network) and inlines them into the page.
- `src/no_google_fonts.ts`: replaces the Google Fonts loader in the page. The build stops if a Google Fonts address gets into the page.

## Fonts

| font | used for | licence |
|---|---|---|
| Outfit | the page, and lettering in the clean looks | SIL Open Font License 1.1 |
| EMS Tech | handwriting in the pen looks; stored as strokes in `remotion/src/v3/strokeFont.json` | SIL Open Font License 1.1 |

## Build

From `remotion/`: `npx tsx scripts/build_web.ts --run <run> --pack <pack>` writes
`runs/<run>/<pack>/lesson.html`: one self-contained file with the player, lesson JSON, narration audio, pictures and
fonts inlined (about 5 MB). Type check: `npx tsc -p ../lesson_web`.
