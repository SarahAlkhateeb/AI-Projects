/**
 * The v3 composition: plays a compiled scene spec. Used unchanged by the MP4 render, the web lesson's Player and the layout gate.
 * No lesson-specific code here or in the templates: everything on screen comes from the compiled JSON.
 */
import React, { useEffect, useMemo } from "react";
import { AbsoluteFill, Freeze, Html5Audio, Sequence, continueRender, delayRender, interpolate, staticFile, useCurrentFrame } from "remotion";
import { SCENE_FADE, chainOf, parseProps, type Compiled, type CompiledScene } from "./compile";
import { cutOff } from "./cut";
import { ensureFonts } from "./fonts";
import { KitCtx, SceneInfoCtx, Stage, makeKit, smooth, SCROLL_AT, SCROLL_END } from "./kit";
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

/** Packs with `board: "scroll"`: on one long board (`scrollOut`) it moves up by what the next scene asks for. Otherwise the page moves instead of fading, in the pause before the cut (from SCROLL_AT to SCROLL_END frames before it), so the pen starts on a page at rest. `out`/`into`: 1 = on to new space, -1 = back up to an earlier board. */
const Page: React.FC<{ scene: CompiledScene; out: number; into: number; at: number; preroll?: boolean; children: React.ReactNode }> = ({ scene, out, into, at, preroll, children }) => {
  const f = useCurrentFrame() - at; const d = scene.duration; const moved = (t: number) => 1080 * smooth((t + SCROLL_AT) / (SCROLL_AT - SCROLL_END));
  const dy = scene.scrollOut && f > d - SCROLL_AT ? (-scene.scrollOut / 1080) * moved(f - d) : out && f > d - SCROLL_AT ? -out * moved(f - d) : into && f < 0 ? into * (1080 - moved(f)) : 0;
  return <SceneInfoCtx.Provider value={{ from: scene.from, pointer: scene.pointer, secretUntil: scene.cp?.resumeFrame, dy, penHidden: !!preroll || f >= d }}>
    <AbsoluteFill data-lm-scene={scene.id} style={{ transform: dy ? `translateY(${dy}px)` : undefined }}>{preroll ? <Freeze frame={0}>{children}</Freeze> : children}</AbsoluteFill>
  </SceneInfoCtx.Provider>;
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
        return { kind: ds.lm, id: ds.lmId, scene: el.closest<HTMLElement>("[data-lm-scene]")?.dataset.lmScene, shape: ds.lmShape, words: ds.lmWords, color: ds.lmColor, size: ds.lmSize ? Number(ds.lmSize) * scale : undefined, p: Number(ds.lmP ?? 1), anim: ds.lmAnim === "1", moved: ds.lmMoved ? true : undefined,
          on: ds.lmOn ? ds.lmOn.split(",") : [], dim: Number(ds.lmDim ?? 1), bleed: ds.lmBleed === "1", lag: ds.lmLag?.split(",").map(Number), cut: ds.lm === "image" && ds.lmBleed !== "1" ? cutOff(el, k) : undefined, rect: [X(r.left), Y(r.top), Math.round(r.width * k), Math.round(r.height * k)], opacity: Math.round(opacity * 100) / 100, pts };
      });
      console.log("LMGATE " + JSON.stringify({ frame, els })); continueRender(handle);
    })));
  }, [frame]);
  return null;
};

export const SceneLesson: React.FC<LessonProps> = ({ lesson, interactive, gate }) => {
  const kit = useMemo(() => (lesson ? makeKit(lesson.pack, lesson.fps, !!gate?.hideText, (key) => { const p = lesson.assets[key]; if (!p) throw new Error(`asset "${key}" missing`); return url(p); }, lesson.drawings) : null), [lesson, gate?.hideText]);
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
            const scroll = lesson.pack.behaviour?.board === "scroll"; const way = (n?: CompiledScene) => (n && (n.props as { continues?: string }).continues ? -1 : 1);
            const tail = s.fadeOut && i < lesson.scenes.length - 1 ? (scroll ? 0 : OUT) : 0;
            const Tpl = V3_TEMPLATES[s.template]; const chain = chainOf(lesson.scenes as any, s as any) as unknown as CompiledScene[];
            const tpl = <Tpl scene={s} chain={chain} lesson={lesson} assetUrl={assetUrl} interactive={interactive} />;
            const page = { scene: s, out: s.fadeOut && i < lesson.scenes.length - 1 ? way(lesson.scenes[i + 1]) : 0, into: s.fadeIn && i > 0 ? way(s) : 0 };
            return (<React.Fragment key={s.id}>
              {scroll && page.into !== 0 && <Sequence from={s.from - SCROLL_AT} durationInFrames={SCROLL_AT} name={`${s.id} scrolls in`}><Page {...page} at={SCROLL_AT} preroll>{tpl}</Page></Sequence>}
              <Sequence from={s.from} durationInFrames={s.duration + tail} name={`${s.id} · ${s.template}`}>
                {!gate?.probe && s.audio.segments.map((seg, i) => (
                  <Sequence key={i} from={seg.from} durationInFrames={seg.duration} layout="none" name="narration">
                    <Html5Audio src={url(s.audio.src)} trimBefore={seg.trimBefore || undefined} />
                  </Sequence>
                ))}
                {scroll ? <Page {...page} at={0}>{tpl}</Page>
                  : <SceneInfoCtx.Provider value={{ from: s.from, pointer: s.pointer, secretUntil: s.cp?.resumeFrame, dy: 0, penHidden: false }}><Fade scene={s} tail={tail} first={i === 0}>{tpl}</Fade></SceneInfoCtx.Provider>}
              </Sequence>
            </React.Fragment>);
          })}
        </Stage>
        {gate?.probe && <GateProbe />}
      </AbsoluteFill>
    </KitCtx.Provider>
  );
};
