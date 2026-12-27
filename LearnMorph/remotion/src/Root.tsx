import { Composition, staticFile, CalculateMetadataFunction } from "remotion";
import { Lesson } from "./Lesson";
import type { Storyboard } from "./types";
import { SceneLesson, type LessonProps } from "./v3/SceneLesson";
import type { Compiled } from "./v3/compile";

const calc: CalculateMetadataFunction<{ sb: Storyboard | null; file?: string }> = async ({ props }) => {
  const sb: Storyboard = await fetch(staticFile(props.file || "storyboard.json")).then((r) => r.json());
  const fps = sb.fps || 30;
  const frames = sb.beats.reduce((n, b) => n + Math.round(b.duration_s * fps), 0);
  return { props: { sb }, fps, durationInFrames: Math.max(frames, fps) };
};

/** v3: a compiled scene spec, passed as input props by scripts/render.ts (or loaded from the public dir by `file`). */
const calcV3: CalculateMetadataFunction<LessonProps> = async ({ props }) => {
  const lesson: Compiled | null = props.lesson ?? (props.file ? await fetch(staticFile(props.file)).then((r) => r.json()) : null);
  if (!lesson) return { props, durationInFrames: 30 };
  return { props: { ...props, lesson }, fps: lesson.fps, width: lesson.width, height: lesson.height, durationInFrames: lesson.durationInFrames };
};

/** Utility: rasterise a piece of SVG markup (used for code-drawn stand-in pictures). */
const SvgStill = ({ svg }: { svg: string }) => <div style={{ position: "absolute", inset: 0 }} dangerouslySetInnerHTML={{ __html: svg }} />;

export const Root = () => (
  <>
    <Composition id="Lesson" component={Lesson} width={1920} height={1080} fps={30} durationInFrames={300}
      defaultProps={{ sb: null, file: "storyboard.json" } as any} calculateMetadata={calc} />
    <Composition id="SceneLesson" component={SceneLesson} width={1920} height={1080} fps={30} durationInFrames={300}
      defaultProps={{ lesson: null } as LessonProps} calculateMetadata={calcV3} />
    <Composition id="SvgStill" component={SvgStill} width={1920} height={1080} fps={30} durationInFrames={1}
      defaultProps={{ svg: "", width: 1920, height: 1080 } as any} calculateMetadata={({ props }: any) => ({ width: props.width, height: props.height })} />
  </>
);
