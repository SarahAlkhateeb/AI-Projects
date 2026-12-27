/**
 * Loudness for social feeds: about -16 LUFS integrated, true peak <= -1 dBTP (ffmpeg loudnorm, two passes).
 *   npx tsx scripts/loudness.ts --run proto1     # masters the narration clips -> assets/audio/master/, used by the web lesson and the MP4
 * render.ts calls normaliseVideo() on the finished MP4 (video stream copied, audio only).
 * One gain is used for all clips, so the balance between scenes and every timestamp stay as recorded.
 */
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { args, assetsDir } from "./lib";

export const TARGET = { I: -16, TP: -1.5, LRA: 11 };
const ff = (a: string[]) => { const r = spawnSync("ffmpeg", ["-hide_banner", "-nostats", "-y", ...a], { encoding: "utf8", maxBuffer: 1 << 26 }); if (r.status !== 0) throw new Error(r.stderr.slice(-600)); return r.stderr; };
const spec = `loudnorm=I=${TARGET.I}:TP=${TARGET.TP}:LRA=${TARGET.LRA}`;
export function measure(input: string[]): { input_i: string; input_tp: string; input_lra: string; input_thresh: string; target_offset: string } {
  const err = ff([...input, "-af", `${spec}:print_format=json`, "-f", "null", "-"]); return JSON.parse(err.slice(err.lastIndexOf("{"), err.lastIndexOf("}") + 1));
}
export function normaliseVideo(file: string) {
  const m = measure(["-i", file]); const tmp = file.replace(/\.mp4$/, ".loud.mp4");
  ff(["-i", file, "-c:v", "copy", "-af", `${spec}:measured_I=${m.input_i}:measured_TP=${m.input_tp}:measured_LRA=${m.input_lra}:measured_thresh=${m.input_thresh}:offset=${m.target_offset}:linear=true`, "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp]);
  fs.renameSync(tmp, file); const o = measure(["-i", file]); return { before_lufs: Number(m.input_i), lufs: Number(o.input_i), true_peak_db: Number(o.input_tp) };
}
export function masterClips(run: string) {
  const dir = path.join(assetsDir(run), "audio"); const out = path.join(dir, "master"); fs.mkdirSync(out, { recursive: true });
  const clips = fs.readdirSync(dir).filter((f) => f.endsWith(".mp3")); const list = path.join(out, `_list.${process.pid}.txt`);
  const concat = (d: string) => { fs.writeFileSync(list, clips.map((c) => `file '${path.join(d, c).replace(/'/g, "'\\''")}'`).join("\n")); return Number(measure(["-f", "concat", "-safe", "0", "-i", list]).input_i); };
  let gain = TARGET.I - concat(dir); let got = 0;
  for (let pass = 0; pass < 2; pass++) { // the limiter takes a little loudness back; one correction is enough
    for (const c of clips) { const tmp = path.join(out, `_${process.pid}.${c}`); ff(["-i", path.join(dir, c), "-af", `volume=${gain.toFixed(2)}dB,alimiter=limit=0.8:level=false:latency=true`, "-ar", "44100", "-b:a", "128k", tmp]); fs.renameSync(tmp, path.join(out, c)); }
    got = concat(out); if (Math.abs(got - TARGET.I) < 0.3) break; gain += TARGET.I - got;
  }
  fs.unlinkSync(list); return { clips: clips.length, gain_db: +gain.toFixed(2), lufs: got };
}
if (process.argv[1]?.endsWith("loudness.ts")) console.log(masterClips(args().run ?? "proto1"));
