# lesson_web

The page around the lesson: a Remotion Player that plays a compiled scene spec, stops at each checkpoint until the
learner answers or skips, explains a wrong answer (the option's `why` in the spec), and shows the phrase being spoken as a
caption. While a question is open the caption is the question, never the answer.

- `src/main.tsx`: the shell. It imports the same `SceneLesson` composition the MP4 is rendered from
  (`remotion/src/v3/SceneLesson.tsx`), so the two exports cannot drift apart. No lesson content lives here.
- `src/shell.css`: page styles; colours come from the style pack's palette.
- `fonts/`: the Outfit woff2 files (SIL Open Font License), cached by the first build and inlined into the page.

Build (from `remotion/`): `npx tsx scripts/build_web.ts --run <run> --pack <pack>` writes
`runs/<run>/<pack>/lesson.html`: one self-contained file with the player, lesson JSON, narration audio, pictures and
fonts inlined (about 5 MB). Type check: `npx tsc -p ../lesson_web`.
