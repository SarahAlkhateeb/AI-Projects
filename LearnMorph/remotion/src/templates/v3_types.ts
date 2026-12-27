import type { Compiled, CompiledScene } from "../v3/compile";

/** Set by the web lesson only: lets the checkpoint template take a click. Absent in the MP4 render. */
export type Interactive = { answers: Record<string, string>; onAnswer: (sceneId: string, optionId: string) => void };
/** Every v3 template gets the compiled scene (props + events with frames) and the scenes it continues from. */
export type V3TemplateProps = { scene: CompiledScene; chain: CompiledScene[]; lesson: Compiled; assetUrl: (key: string) => string; interactive?: Interactive };
