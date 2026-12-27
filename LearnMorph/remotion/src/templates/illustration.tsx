/**
 * illustration: one full-bleed, unlabelled picture with a slow camera move, annotated in code.
 * Props (JSON only): { image, camera: { from, to }, scrim, marks[] }. Events: draw | erase | emphasize.
 * The marks ride with the camera, so an arrow stays on the thing it points at. All words are marks; none are in the image.
 */
import React from "react";
import { Easing, Img, interpolate, useCurrentFrame } from "remotion";
import { MarkLayer, useKit } from "../v3/kit";
import type { IllustrationProps } from "../v3/schema";
import type { V3TemplateProps } from "./v3_types";

const SCRIM: Record<string, (bg: string) => string> = {
  none: () => "none",
  left: (bg) => `linear-gradient(90deg, ${bg}F2 0%, ${bg}D9 30%, ${bg}00 62%)`,
  right: (bg) => `linear-gradient(270deg, ${bg}F2 0%, ${bg}D9 30%, ${bg}00 62%)`,
  top: (bg) => `linear-gradient(180deg, ${bg}F2 0%, ${bg}CC 26%, ${bg}00 55%)`,
  bottom: (bg) => `linear-gradient(0deg, ${bg}F2 0%, ${bg}CC 26%, ${bg}00 55%)`,
  full: (bg) => `${bg}99`,
};

export const Illustration: React.FC<V3TemplateProps> = ({ scene, assetUrl }) => {
  const props = scene.props as IllustrationProps; const kit = useKit(); const f = useCurrentFrame();
  const t = interpolate(f, [0, scene.duration - 1], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.sin) });
  const a = props.camera.from, b = props.camera.to; const mix = (x: number, y: number) => x + (y - x) * t;
  const cx = mix(a.cx, b.cx), cy = mix(a.cy, b.cy), zoom = mix(a.zoom, b.zoom);
  return (
    <div style={{ position: "absolute", left: 0, top: 0, width: 1920, height: 1080, transformOrigin: "0 0", transform: `translate(960px, 540px) scale(${zoom}) translate(${-cx}px, ${-cy}px)` }}>
      <Img src={assetUrl(props.image)} data-lm="image" data-lm-id={props.image} data-lm-bleed={1} data-lm-p={1} style={{ position: "absolute", left: 0, top: 0, width: 1920, height: 1080, objectFit: "cover" }} />
      <div style={{ position: "absolute", inset: 0, background: SCRIM[props.scrim](kit.bg) }} />
      <MarkLayer marks={props.marks} events={scene.events} duration={scene.duration} />
    </div>
  );
};
