/**
 * The v3 composition: plays a compiled scene spec. Used unchanged by the MP4 render, the web lesson's Player and the layout gate.
 * No lesson-specific code here or in the templates: everything on screen comes from the compiled JSON.
 */
import React, { useEffect, useMemo } from "react";
import { AbsoluteFill, Html5Audio, Sequence, continueRender, delayRender, interpolate, staticFile, useCurrentFrame } from "remotion";
import { SCENE_FADE, chainOf, parseProps, type Compiled, type CompiledScene } from "./compile";
import { ensureFonts } from "./fonts";
import { KitCtx, Stage, makeKit } from "./kit";
import { issuesOf } from "./schema";
import { V3_TEMPLATES } from "../templates/v3";
import type { Interactive } from "../templates/v3_types";

ensureFonts();

export type LessonProps = { lesson: Compiled | null; file?: string; interactive?: Interactive; gate?: { hideText?: boolean; probe?: boolean } };
const url = (p: string) => (/^(data:|blob:|https?:)/.test(p) ? p : staticFile(p));

/** Between scenes the old picture fades out first (OUT frames), then the new one comes in, so two pictures are never seen on top of each other. */
const OUT = 5; const IN_AT = 3;
const Fade: React.FC<{ scene: CompiledScene; tail: number; first: boolean; children: React.ReactNode }> = ({ scene, tail, first, children }) => {
  const f = useCurrentFrame(); const d = scene.duration;
  const o = Math.min(scene.fadeIn ? interpolate(f, first ? [0, SCENE_FADE] : [IN_AT, SCENE_FADE], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 1,
    tail ? interpolate(f, [d - 1, d + tail - 1], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 1);
  return <AbsoluteFill data-lm-scene={scene.id} style={{ opacity: o }}>{children}</AbsoluteFill>;
};

/** Layout gate probe: after fonts and layout settle, print what is on screen as one console line the gate script reads. */
const GateProbe: React.FC = () => {
  const frame = useCurrentFrame();
  useEffect(() => {
    const handle = delayRender("layout gate probe");
    document.fonts.ready.then(() => requestAnimationFrame(() => requestAnimationFrame(() => {
      const root = document.querySelector("[data-lm-root]")!.getBoundingClientRect(); const k = 1920 / root.width;
      const X = (x: number) => Math.round((x - root.left) * k), Y = (y: number) => Math.round((y - root.top) * k);
      const els = Array.from(document.querySelectorAll<HTMLElement | SVGGraphicsElement>("[data-lm]")).map((el) => {
        const r = el.getBoundingClientRect(); const ds = (el as HTMLElement).dataset; let scale = 1; let pts: number[] | undefined;
        if (el instanceof SVGGraphicsElement) { const m = el.getScreenCTM(); if (m) scale = Math.hypot(m.a, m.b) * k; }
        else { const z = el.offsetWidth ? r.width / el.offsetWidth : 1; scale = z * k; }
        let opacity = 1; for (let n: Element | null = el; n && n !== document.body; n = n.parentElement) opacity *= Number(getComputedStyle(n).opacity);
        if (ds.lm === "stroke" && Number(ds.lmP) > 0.02) {
          pts = []; el.querySelectorAll("path").forEach((p) => { const L = p.getTotalLength(); const m = p.getScreenCTM(); if (!m) return;
            for (let l = 0; l <= L; l += 10) { const q = p.getPointAtLength(l).matrixTransform(m); pts!.push(X(q.x), Y(q.y)); } });
        }
        return { kind: ds.lm, id: ds.lmId, scene: el.closest<HTMLElement>("[data-lm-scene]")?.dataset.lmScene, shape: ds.lmShape, words: ds.lmWords, color: ds.lmColor, size: ds.lmSize ? Number(ds.lmSize) * scale : undefined, p: Number(ds.lmP ?? 1), anim: ds.lmAnim === "1",
          on: ds.lmOn ? ds.lmOn.split(",") : [], dim: Number(ds.lmDim ?? 1), bleed: ds.lmBleed === "1", rect: [X(r.left), Y(r.top), Math.round(r.width * k), Math.round(r.height * k)], opacity: Math.round(opacity * 100) / 100, pts };
      });
      console.log("LMGATE " + JSON.stringify({ frame, els })); continueRender(handle);
    })));
  }, [frame]);
  return null;
};

export const SceneLesson: React.FC<LessonProps> = ({ lesson, interactive, gate }) => {
  const kit = useMemo(() => (lesson ? makeKit(lesson.pack, lesson.fps, !!gate?.hideText, (key) => { const p = lesson.assets[key]; if (!p) throw new Error(`asset "${key}" missing`); return url(p); }) : null), [lesson, gate?.hideText]);
  // Unknown or malformed props are an error here too, not only in the compiler.
  useMemo(() => { for (const s of lesson?.scenes ?? []) { const r = parseProps(s); if (!r.success) throw new Error(issuesOf(r.error, `scene ${s.id}.props`).join("; ")); } }, [lesson]);
  if (!lesson || !kit) return null;
  const assetUrl = kit.assetUrl;
  return (
    <KitCtx.Provider value={kit}>
      <AbsoluteFill data-lm-root="1" style={{ background: kit.bg }}>
        <style>{`.lm-opt:hover{background:${kit.hex("ink")}14!important}.lm-opt:focus-visible{outline:4px solid ${kit.hex("accent")};outline-offset:4px}`}</style>
        <Stage>
          {lesson.scenes.map((s, i) => {
            const tail = s.fadeOut && i < lesson.scenes.length - 1 ? OUT : 0;
            const Tpl = V3_TEMPLATES[s.template]; const chain = chainOf(lesson.scenes as any, s as any) as unknown as CompiledScene[];
            return (
              <Sequence key={s.id} from={s.from} durationInFrames={s.duration + tail} name={`${s.id} · ${s.template}`}>
                {!gate?.probe && s.audio.segments.map((seg, i) => (
                  <Sequence key={i} from={seg.from} durationInFrames={seg.duration} layout="none" name="narration">
                    <Html5Audio src={url(s.audio.src)} trimBefore={seg.trimBefore || undefined} />
                  </Sequence>
                ))}
                <Fade scene={s} tail={tail} first={i === 0}><Tpl scene={s} chain={chain} lesson={lesson} assetUrl={assetUrl} interactive={interactive} /></Fade>
              </Sequence>
            );
          })}
        </Stage>
        {gate?.probe && <GateProbe />}
      </AbsoluteFill>
    </KitCtx.Provider>
  );
};
