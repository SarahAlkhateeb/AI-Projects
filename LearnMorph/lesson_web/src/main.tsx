/**
 * Web lesson shell: plays a compiled scene spec with the Remotion Player and stops at each checkpoint until the
 * learner answers (or skips). The lesson itself is the same SceneLesson composition the MP4 is rendered from; this file
 * only adds the page around it. No lesson content lives here: everything is read from the JSON embedded in the page.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Player, type CallbackListener, type PlayerRef } from "@remotion/player";
import { SceneLesson } from "../../remotion/src/v3/SceneLesson";
import type { Compiled, CompiledScene } from "../../remotion/src/v3/compile";

const SKIP = "__skip";
/** Time to read why an answer was wrong before the narration goes on; the Continue button skips the wait. */
const READ_MS = 6000;
const lesson: Compiled = JSON.parse(document.getElementById("lm-data")!.textContent!);
const role = (r: string) => lesson.pack.canvas.palette.find((p) => p.role === r)?.hex ?? "#fff";
/** A measured accent can be too dark for button text on the page background (4.5:1); then the everyday ink takes its place. */
const luminance = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)).reduce((n, c, i) => n + c * [0.2126, 0.7152, 0.0722][i], 0);
const pageAccent = () => { const [a, b] = [role("accent"), lesson.pack.canvas.background].map(luminance).sort((x, y) => y - x); return lesson.pack.behaviour && (a + 0.05) / (b + 0.05) < 4.5 ? role("ink") : role("accent"); };
const cps = lesson.scenes.filter((s) => s.cp);

const App: React.FC = () => {
  const ref = useRef<PlayerRef>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [frame, setFrame] = useState(0);
  const [started, setStarted] = useState(false);
  const [ended, setEnded] = useState(false);
  const answersRef = useRef(answers); answersRef.current = answers;
  const resumeTimer = useRef<number | undefined>(undefined);

  const scene: CompiledScene = useMemo(() => lesson.scenes.find((s) => frame >= s.from && frame < s.from + s.duration) ?? lesson.scenes[lesson.scenes.length - 1], [frame]);
  /** The checkpoint we are stopped at, if its question is still open. */
  const blockedAt = (f: number, a: Record<string, string>) => cps.find((s) => a[s.id] === undefined && f >= s.from + s.cp!.pauseFrame && f < s.from + s.duration);
  const waiting = blockedAt(frame, answers);

  useEffect(() => {
    const p = ref.current; if (!p) return;
    const hold = (f: number) => { const s = blockedAt(f, answersRef.current); if (!s) return false; p.pause(); const at = s.from + s.cp!.pauseFrame; if (f !== at) p.seekTo(at); return true; };
    const onFrame: CallbackListener<"frameupdate"> = (e) => { setFrame(e.detail.frame); hold(e.detail.frame); };
    const onPlay: CallbackListener<"play"> = () => { setStarted(true); setEnded(false); hold(p.getCurrentFrame()); };
    const onEnded: CallbackListener<"ended"> = () => setEnded(true);
    const onSeek: CallbackListener<"seeked"> = (e) => { if (e.detail.frame < lesson.durationInFrames - 1) setEnded(false); };
    p.addEventListener("frameupdate", onFrame); p.addEventListener("play", onPlay); p.addEventListener("ended", onEnded); p.addEventListener("seeked", onSeek);
    return () => { p.removeEventListener("frameupdate", onFrame); p.removeEventListener("play", onPlay); p.removeEventListener("ended", onEnded); p.removeEventListener("seeked", onSeek); };
  }, []);

  const onAnswer = useCallback((sceneId: string, optionId: string) => {
    if (answersRef.current[sceneId] !== undefined) return;
    setAnswers((a) => ({ ...a, [sceneId]: optionId }));
    // show the verdict for a moment, then let the narration give the answer
    window.clearTimeout(resumeTimer.current);
    resumeTimer.current = window.setTimeout(() => ref.current?.play(), optionId === SKIP ? 150 : optionId === lesson.scenes.find((s) => s.id === sceneId)?.cp?.correct ? 1100 : READ_MS);
  }, []);
  const goOn = () => { window.clearTimeout(resumeTimer.current); ref.current?.play(); };
  const restart = () => { window.clearTimeout(resumeTimer.current); setAnswers({}); ref.current?.seekTo(0); ref.current?.play(); };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const s = blockedAt(ref.current?.getCurrentFrame() ?? 0, answersRef.current);
      const i = Number(e.key) - 1;
      if (s && i >= 0 && i < s.cp!.options.length) { e.preventDefault(); onAnswer(s.id, s.cp!.options[i].id); }
    };
    window.addEventListener("keydown", onKey); return () => window.removeEventListener("keydown", onKey);
  }, [onAnswer]);

  const inputProps = useMemo(() => ({ lesson, interactive: { answers, onAnswer } }), [answers, onAnswer]);
  const verdict = (s: CompiledScene) => { const a = answers[s.id]; return a === undefined ? "" : a === SKIP ? "skip" : a === s.cp!.correct ? "right" : "wrong"; };
  const last = scene.cp ? verdict(scene) : "";
  const why = scene.cp?.options.find((o) => o.id === answers[scene.id])?.why;
  /** Only the phrase being spoken: while a question is open that is the question itself, never the answer that follows it. */
  const local = Math.min(frame - scene.from, waiting ? waiting.cp!.pauseFrame : Infinity);
  const caption = scene.captions.find((c) => local >= c.from && local < c.to)?.text ?? scene.captions[scene.captions.length - 1].text;
  const correctText = scene.cp?.options.find((o) => o.id === scene.cp!.correct)?.text;
  const reading = last === "wrong" && frame <= scene.from + scene.cp!.pauseFrame;
  const n = waiting ? cps.indexOf(waiting) + 1 : 0;
  const score = cps.filter((s) => verdict(s) === "right").length;
  const left = cps.filter((s) => answers[s.id] === undefined && s.from + s.cp!.pauseFrame > frame).length;

  return (
    <div className="wrap" style={{ "--bg": lesson.pack.canvas.background, "--ink": role("ink"), "--muted": role("muted"), "--accent": pageAccent(), "--support": role("support"), "--warm": role("warm") } as React.CSSProperties}>
      <h1>{lesson.title ?? "Lesson"}</h1>
      <p className="sub">{Math.floor(lesson.durationInFrames / lesson.fps)} seconds · {cps.length} questions along the way · sound on</p>
      <div className="stage">
        <Player ref={ref} component={SceneLesson} inputProps={inputProps} durationInFrames={lesson.durationInFrames} fps={lesson.fps}
          compositionWidth={lesson.width} compositionHeight={lesson.height} style={{ width: "100%", aspectRatio: `${lesson.width} / ${lesson.height}` }}
          controls={started && !ended} clickToPlay={!waiting && !ended} doubleClickToFullscreen allowFullscreen spaceKeyToPlayOrPause={!waiting} showVolumeControls moveToBeginningWhenEnded={false} />
        {ended && <div className="start end">
          <div><p>That is the lesson.</p><p className="score">You got {score} of {cps.length} right.</p>
            <button className="btn big" type="button" onClick={restart}>Watch again</button></div>
        </div>}
        {!started && <button className="start" type="button" onClick={() => ref.current?.play()} aria-label="Start the lesson">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15a1 1 0 0 0 1.5.86l12.5-7.5a1 1 0 0 0 0-1.72L8.5 3.64A1 1 0 0 0 7 4.5z" /></svg>Start the lesson</span>
        </button>}
      </div>
      <div className={`bar ${waiting ? "wait" : last}`} role="status" aria-live="polite">
        <div className="msg">
          {waiting ? <><b>Question {n} of {cps.length}.</b> Pick an answer above, or press <kbd>1</kbd>–<kbd>{waiting.cp!.options.length}</kbd>. The lesson waits for you.</>
            : last === "right" ? <><b>Correct.</b> {correctText}.</>
            : last === "wrong" ? <><b>Not quite.</b> {why ?? `The answer is: ${correctText}.`}</>
            : last === "skip" ? <><b>Skipped.</b> The answer is: {correctText}.</>
            : !started ? <>The lesson will stop to ask what you think ({cps.length} questions).</>
            : ended ? <>Finished: {score} of {cps.length} right.</>
            : left ? <>{left === 1 ? "One question" : `${left} questions`} still to come.</>
            : <>No more questions. Watch to the end.</>}
        </div>
        <div className="dots" aria-label="Questions answered">{cps.map((s) => <span key={s.id} className={`dot ${verdict(s)}`} />)}</div>
        {waiting && <button className="btn" type="button" onClick={() => onAnswer(waiting.id, SKIP)}>Skip</button>}
        {reading && <button className="btn" type="button" onClick={goOn}>Continue</button>}
        {started && !waiting && !ended && !reading && <button className="btn" type="button" onClick={restart}>Start over</button>}
      </div>
      <p className="cap"><small>Narration</small>{started ? caption : ""}</p>
    </div>
  );
};

createRoot(document.getElementById("app")!).render(<App />);
