import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { compileLesson, validateSpec, type AudioMeta, type Compiled, type Mode } from "../src/v3/compile";

export const REMOTION_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const ROOT = path.resolve(REMOTION_DIR, "..");

export function args() {
  const out: Record<string, string> = {}; const av = process.argv.slice(2);
  for (let i = 0; i < av.length; i++) if (av[i].startsWith("--")) { const k = av[i].slice(2); const v = av[i + 1] && !av[i + 1].startsWith("--") ? av[++i] : "true"; out[k] = v; }
  return out;
}
export function loadEnv() {
  const f = path.join(ROOT, ".env"); if (!fs.existsSync(f)) return;
  for (const line of fs.readFileSync(f, "utf8").split("\n")) { const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/); if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, ""); }
}
export const readJson = (f: string) => JSON.parse(fs.readFileSync(f, "utf8"));
export const writeJson = (f: string, v: unknown) => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, JSON.stringify(v, null, 2) + "\n"); };
/** `run` is a name under runs/, or an absolute path (used by the gate's own negative test). */
export const runDir = (run: string) => path.resolve(ROOT, "runs", run);
/** Everything the renderer loads by URL (audio, images) lives here; it is the Remotion public dir for this run. */
export const assetsDir = (run: string) => path.join(runDir(run), "assets");
export const ffprobeDuration = (f: string) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f]).toString().trim());

/** Map of asset key -> path relative to the run's assets dir. Images are keyed by file stem. */
export function assetMap(run: string) {
  const dir = path.join(assetsDir(run), "img"); const out: Record<string, string> = {};
  if (fs.existsSync(dir)) for (const f of fs.readdirSync(dir)) if (/\.(svg|jpg|png|webp)$/.test(f)) { const k = f.replace(/\.[^.]+$/, ""); if (!f.endsWith(".svg") || !out[k]) out[k] = `img/${f}`; } // a generated picture wins over a drawn one
  return out;
}
export function loadAudio(run: string, sceneIds: string[]) {
  const out: Record<string, AudioMeta> = {};
  for (const id of sceneIds) { const f = path.join(assetsDir(run), "audio", `${id}.json`); if (fs.existsSync(f)) { const m = readJson(f); const raw = f.replace(/json$/, "mp3"); const master = path.join(assetsDir(run), "audio", "master", `${id}.mp3`);
    const mastered = fs.existsSync(master) && fs.statSync(master).mtimeMs >= fs.statSync(raw).mtimeMs; // loudness-matched copy (scripts/loudness.ts), same timing
    out[id] = { text: m.text, duration_s: m.duration_s, src: mastered ? `audio/master/${id}.mp3` : `audio/${id}.mp3`, alignment: m.alignment, silences: m.silences }; } }
  return out;
}
export function loadSpec(run: string, pack: string) {
  const specFile = path.join(runDir(run), "scenes", `${pack}.json`); const raw = readJson(specFile);
  const packFile = path.join(runDir(run), "style_packs", `${raw.style_pack}.json`);
  return { raw, rawPack: readJson(packFile), specFile, packFile };
}
/** Validate + compile. Returns issues instead of throwing so the gate can report them all. */
export function compileRun(run: string, pack: string, mode: Mode): { compiled?: Compiled; issues: string[] } {
  const { raw, rawPack } = loadSpec(run, pack); const assets = assetMap(run);
  const v = validateSpec(raw, rawPack, assets);
  if (v.issues.length || !v.spec || !v.pack) return { issues: v.issues };
  try {
    return { compiled: compileLesson({ id: run, packName: pack, spec: v.spec, pack: v.pack, audio: loadAudio(run, v.spec.scenes.map((s) => s.id)), assets, mode }), issues: [] };
  } catch (e: any) { return { issues: [String(e.message ?? e)] }; }
}
