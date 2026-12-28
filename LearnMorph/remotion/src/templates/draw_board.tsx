/**
 * draw_board: a board that is drawn on, mark by mark, on the spoken word.
 * Props (JSON only): { continues?, scroll?, prepared?, marks[] }. Events: draw | erase | emphasize | swing | point, each tied to an anchor phrase.
 * A scene that `continues` another starts with that scene's surviving marks already on the board, so the board accumulates.
 * How a mark is built (pen strokes with a cursor, or eased-in clean shapes) comes from the style pack, not from the lesson.
 */
import React, { useMemo } from "react";
import { boardOf } from "../v3/timeline";
import { MarkLayer, useKit } from "../v3/kit";
import type { V3TemplateProps } from "./v3_types";

export const DrawBoard: React.FC<V3TemplateProps> = ({ scene, chain, interactive }) => {
  const kit = useKit(); const answers = interactive?.answers;
  const b = useMemo(() => boardOf(scene, chain, kit, answers), [scene, chain, kit, answers]);
  return <MarkLayer marks={b.marks} carried={b.carried} events={b.events} duration={scene.duration} />;
};
