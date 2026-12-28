/**
 * Narration first. One ElevenLabs call per scene, with character timestamps.
 *   npx tsx scripts/tts.ts --run proto1 --pack geometric-morph
 * Writes runs/<run>/assets/audio/<scene>.mp3 + <scene>.json (text, alignment, duration, model, voice, cost).
 * Resumable: a scene whose stored text, voice, model and speed already match is skipped.
 * LM_TTS_SPEED (0.7-1.2, default 1.0) is sent as voice_settings.speed. eleven_v4 ignores it without an error (measured 28 Dec 2026); the docs say v3 has no Speed either.
 * Voice: a stock ElevenLabs voice only. Never pass a cloned voice id here (CLAUDE.md rule 5).
 * API verified against elevenlabs.io/docs/api-reference/text-to-speech/convert-with-timestamps (27 Dec 2026).
 */
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { args, assetsDir, ffprobeDuration, loadEnv, loadSpec, readJson, writeJson } from "./lib";

const a = args(); loadEnv();
const run = a.run ?? "proto1"; const pack = a.pack ?? "geometric-morph";
const VOICE = process.env.LM_TTS_VOICE ?? "JBFqnCBsd6RMkjVDRZzb"; // "George", a stock voice used in ElevenLabs' own docs examples
const MODEL = process.env.LM_TTS_MODEL ?? "eleven_v4";
const SPEED = Number(process.env.LM_TTS_SPEED || 1);
if (!(SPEED >= 0.7 && SPEED <= 1.2)) throw new Error(`LM_TTS_SPEED is "${process.env.LM_TTS_SPEED}"; it must be a number from 0.7 to 1.2`);
if (SPEED !== 1 && MODEL.startsWith("eleven_v4")) console.warn(`warning: eleven_v4 ignores speed; measured 28 Dec 2026: no change. LM_TTS_SPEED=${SPEED} will re-record the clips at the same pace.`);
if (SPEED !== 1 && MODEL.startsWith("eleven_v3")) console.warn(`warning: ElevenLabs' docs say Speed is not available for ${MODEL}; LM_TTS_SPEED=${SPEED} may have no effect.`);
const key = process.env.ELEVENLABS_API_KEY; if (!key) throw new Error("ELEVENLABS_API_KEY missing");

const scenes: { id: string; narration: string }[] = loadSpec(run, pack).raw.scenes;
const dir = path.join(assetsDir(run), "audio"); fs.mkdirSync(dir, { recursive: true });
/** Measured silences [start, end] in seconds. Character timings smear a pause over the neighbouring letters; a checkpoint cut needs the real gap. */
function silences(mp3: string): [number, number][] {
  const r = spawnSync("ffmpeg", ["-v", "info", "-i", mp3, "-af", "silencedetect=noise=-35dB:d=0.2", "-f", "null", "-"], { encoding: "utf8" });
  const starts = [...r.stderr.matchAll(/silence_start: ([\d.]+)/g)].map((m) => Number(m[1])); const ends = [...r.stderr.matchAll(/silence_end: ([\d.]+)/g)].map((m) => Number(m[1]));
  return ends.map((e, i) => [starts[i], e] as [number, number]);
}
async function main() {
let cost = 0; let made = 0;
for (let i = 0; i < scenes.length; i++) {
  const s = scenes[i]; const meta = path.join(dir, `${s.id}.json`); const mp3 = path.join(dir, `${s.id}.mp3`);
  if (fs.existsSync(meta) && fs.existsSync(mp3)) { const m = readJson(meta); if (m.text === s.narration && m.voice_id === VOICE && m.model_id === MODEL && (m.speed ?? 1) === SPEED) { if (!m.silences) writeJson(meta, { ...m, silences: silences(mp3) }); console.log(`= ${s.id} (cached)`); continue; } }
  const res = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${VOICE}/with-timestamps?output_format=mp3_44100_128`, {
    method: "POST", headers: { "xi-api-key": key!, "Content-Type": "application/json" },
    body: JSON.stringify({ text: s.narration, model_id: MODEL, seed: 7, previous_text: scenes[i - 1]?.narration, next_text: scenes[i + 1]?.narration, ...(SPEED !== 1 ? { voice_settings: { speed: SPEED } } : {}) }),
  });
  if (!res.ok) throw new Error(`${s.id}: ElevenLabs ${res.status} ${(await res.text()).slice(0, 300)}`);
  const j: any = await res.json(); const al = j.alignment;
  if (!al || al.characters.join("") !== s.narration) throw new Error(`${s.id}: alignment does not match the narration text`);
  fs.writeFileSync(mp3, Buffer.from(j.audio_base64, "base64"));
  const c = Number(res.headers.get("character-cost") ?? s.narration.length); cost += c; made++;
  writeJson(meta, { text: s.narration, voice_id: VOICE, model_id: MODEL, speed: SPEED, character_cost: c, duration_s: ffprobeDuration(mp3), silences: silences(mp3),
    alignment: { characters: al.characters, starts: al.character_start_times_seconds, ends: al.character_end_times_seconds } });
  console.log(`+ ${s.id}: ${c} chars, ${ffprobeDuration(mp3).toFixed(2)} s`);
}
const ledger = path.join(assetsDir(run), "audio", "_usage.json"); const prev = fs.existsSync(ledger) ? readJson(ledger) : { characters: 0, calls: 0 };
writeJson(ledger, { characters: prev.characters + cost, calls: prev.calls + made, model: MODEL, voice: VOICE, usd_per_1k_chars: 0.08 });
console.log(`done: ${made} calls, ${cost} characters this run (${prev.characters + cost} total)`);
}
main().catch((e) => { console.error(e); process.exit(1); });
