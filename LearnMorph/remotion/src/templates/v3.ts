/** Registry of the v3 (scene spec) templates. The model fills JSON props for these; all animation code lives in this folder. */
import type React from "react";
import { CheckpointScene } from "./checkpoint";
import { DrawBoard } from "./draw_board";
import { Illustration } from "./illustration";
import { MorphObject } from "./morph_object";
import type { TemplateName } from "../v3/schema";
import type { V3TemplateProps } from "./v3_types";

export const V3_TEMPLATES: Record<TemplateName, React.FC<V3TemplateProps>> = {
  draw_board: DrawBoard, morph_object: MorphObject, illustration: Illustration, checkpoint: CheckpointScene,
};
