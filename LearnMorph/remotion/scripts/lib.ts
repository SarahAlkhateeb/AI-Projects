import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { parsePath, reduceInstructions, serializeInstructions } from "@remotion/paths";
import { compileLesson, imageKeys, validateSpec, type AudioMeta, type Compiled, type Mode } from "../src/v3/compile";
import type { Drawing } from "../src/v3/kit";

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
/** The lines of a plain SVG picture (paths and circles, moved and scaled by groups), or undefined if it has anything a pen cannot draw. */
export function drawingOf(svg: string): Drawing | undefined {
  const box = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/); if (!box) return undefined;
  const lines: Drawing["lines"] = []; const stack: [number, number, number][] = [[0, 0, 1]];
  for (const [, close, tag, body] of svg.replace(/<defs>\s*<\/defs>/g, "").matchAll(/<(\/?)([a-zA-Z]+)([^>]*)>/g)) {
    if (tag === "svg" || tag === "title") continue; if (close) { if (tag === "g") stack.pop(); continue; }
    const at = Object.fromEntries([...body.matchAll(/([\w-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]])); const [x, y, k] = stack[stack.length - 1];
    if (tag === "g") { const m = (at.transform ?? "").match(/^(?:translate\(([-\d.]+)[ ,]+([-\d.]+)\))?\s*(?:scale\(([-\d.]+)\))?$/); if (!m) return undefined; stack.push([x + k * Number(m[1] ?? 0), y + k * Number(m[2] ?? 0), k * Number(m[3] ?? 1)]); continue; }
    if (tag === "circle") { const [cx, cy, r] = [at.cx, at.cy, at.r].map(Number); at.d = `M ${cx - r} ${cy} A ${r} ${r} 0 1 1 ${cx + r} ${cy} A ${r} ${r} 0 1 1 ${cx - r} ${cy} Z`; }
    else if (tag !== "path") return undefined;
    if (at.transform || /url\(/.test(at.fill ?? "")) return undefined;
    let i = 0; const d = serializeInstructions(reduceInstructions(parsePath(at.d))).replace(/-?\d*\.?\d+(?:e-?\d+)?/gi, (n) => String(Math.round(((i++ % 2 ? y : x) + Number(n) * k) * 10) / 10));
    const stroke = at.stroke && at.stroke !== "none" ? at.stroke : undefined; const fill = at.fill !== "none" ? at.fill ?? "#000000" : undefined; if (!stroke && !fill) continue;
    lines.push({ d, color: stroke ?? fill!, width: stroke ? Number(at["stroke-width"] ?? 1) * k : 0, opacity: Number(at.opacity ?? 1), ...(fill ? { fill } : {}) });
  }
  return { w: Number(box[1]), h: Number(box[2]), lines };
}
/** Validate + compile. Returns issues instead of throwing so the gate can report them all. */
export function compileRun(run: string, pack: string, mode: Mode): { compiled?: Compiled; issues: string[] } {
  const { raw, rawPack } = loadSpec(run, pack); const assets = assetMap(run);
  const v = validateSpec(raw, rawPack, assets);
  if (v.issues.length || !v.spec || !v.pack) return { issues: v.issues };
  const drawings: Record<string, Drawing> = {};
  if (v.pack.behaviour?.hand) for (const k of new Set(v.spec.scenes.flatMap((s) => imageKeys(s.props)))) if (assets[k].endsWith(".svg")) { const d = drawingOf(fs.readFileSync(path.join(assetsDir(run), assets[k]), "utf8")); if (d) drawings[k] = d; }
  try {
    return { compiled: compileLesson({ id: run, packName: pack, spec: v.spec, pack: v.pack, audio: loadAudio(run, v.spec.scenes.map((s) => s.id)), assets, mode, drawings }), issues: [] };
  } catch (e: any) { return { issues: [String(e.message ?? e)] }; }
}
