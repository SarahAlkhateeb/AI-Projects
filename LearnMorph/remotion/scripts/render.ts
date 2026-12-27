/**
 * MP4 + representative stills from a scene spec (checkpoints become a timed "pause and think").
 *   npx tsx scripts/render.ts --run proto1 --pack geometric-morph
 *   npx tsx scripts/render.ts --run proto1 --pack geometric-morph --peek 120,480 --out /tmp/x   # quick half-size frames, no MP4
 * Flags: --mode video|web  --no-video  --stills s1_hook,s2_fish,...
 */
import fs from "node:fs";
import path from "node:path";
import { args, assetsDir, compileRun, loadSpec, runDir, writeJson } from "./lib";
import { normaliseVideo } from "./loudness";
import { openSession } from "./remotion";

async function main() {
  const a = args(); const run = a.run ?? "proto1"; const pack = a.pack ?? "geometric-morph"; const mode = (a.mode ?? "video") as "video" | "web";
  const { compiled, issues } = compileRun(run, pack, mode);
  if (!compiled) { console.error(issues.join("\n")); process.exit(1); }
  const outDir = path.join(runDir(run), pack); fs.mkdirSync(path.join(outDir, "stills"), { recursive: true });
  const sess = await openSession(assetsDir(run)); const props = { lesson: compiled }; const comp = await sess.comp("SceneLesson", props);
  console.log(`${pack} (${mode}): ${compiled.scenes.length} scenes, ${(compiled.durationInFrames / compiled.fps).toFixed(1)} s`);
  if (a.peek) {
    const dir = a.out ?? outDir; fs.mkdirSync(dir, { recursive: true });
    for (const tok of a.peek.split(",")) {
      // "123" = global frame; "s2_fish@0.8" = fraction of a scene
      let frame = Number(tok); let name = `f${tok}`;
      if (tok.includes("@")) { const [id, fr] = tok.split("@"); const s = compiled.scenes.find((q) => q.id === id)!; frame = s.from + Math.round(Number(fr) * (s.duration - 1)); name = `${id}_${fr}`; }
      await sess.still(comp, props, frame, path.join(dir, `${pack}_${name}.jpg`), "jpeg", 0.5); console.log(`peek ${name} -> frame ${frame}`);
    }
    await sess.close(); return;
  }
  writeJson(path.join(outDir, "compiled.video.json"), compiled);
  fs.copyFileSync(loadSpec(run, pack).specFile, path.join(outDir, "scene_spec.json")); fs.copyFileSync(loadSpec(run, pack).packFile, path.join(outDir, "style_pack.json"));
  const n = compiled.scenes.length; const ids = a.stills ? a.stills.split(",") : [...new Set([0, 1, 2, 3, 4, 5].map((i) => compiled.scenes[Math.round((i * (n - 1)) / 5)].id))];
  for (const [i, tok] of ids.entries()) {
    const [id, at] = tok.split("@"); // "s2_fish" = the finished scene; "s2_fish@0.6" = that fraction of it
    const s = compiled.scenes.find((q) => q.id === id); if (!s) throw new Error(`no scene ${id}`);
    const frame = s.from + (at ? Math.round(Number(at) * (s.duration - 1)) : s.cp ? s.cp.pauseFrame + Math.round(s.cp.holdFrames * 0.5) : s.duration - 10);
    await sess.still(comp, props, frame, path.join(outDir, "stills", `${String(i + 1).padStart(2, "0")}_${id}.png`)); console.log(`still ${id} @ frame ${frame}`);
  }
  if (a["no-video"] !== "true") {
    let last = -1; await sess.video(comp, props, path.join(outDir, "lesson.mp4"), (p) => { const pc = Math.floor(p * 10); if (pc !== last) { last = pc; console.log(`render ${pc * 10}%`); } });
    const loud = normaliseVideo(path.join(outDir, "lesson.mp4")); writeJson(path.join(outDir, "loudness.json"), loud);
    console.log(`wrote ${path.join(outDir, "lesson.mp4")} (${loud.lufs} LUFS, true peak ${loud.true_peak_db} dB; was ${loud.before_lufs})`);
  }
  await sess.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
