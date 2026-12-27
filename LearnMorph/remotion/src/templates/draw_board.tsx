/**
 * draw_board: a board that is drawn on, mark by mark, on the spoken word.
 * Props (JSON only): { continues?, marks[] }. Events: draw | erase | emphasize, each tied to an anchor phrase.
 * A scene that `continues` another starts with that scene's surviving marks already on the board, so the board accumulates.
 * How a mark is built (pen strokes with a cursor, or eased-in clean shapes) comes from the style pack, not from the lesson.
 */
import React, { useMemo } from "react";
import { carriedMarks } from "../v3/compile";
import { MarkLayer, useKit } from "../v3/kit";
import type { DrawBoardProps } from "../v3/schema";
import type { V3TemplateProps } from "./v3_types";

export const DrawBoard: React.FC<V3TemplateProps> = ({ scene, chain }) => {
  const props = scene.props as DrawBoardProps; const kit = useKit();
  const carried = useMemo(() => (kit.pack.build.accumulates ? carriedMarks(chain as any) : []), [chain, kit]);
  return <MarkLayer marks={props.marks} carried={carried} events={scene.events} duration={scene.duration} />;
};
