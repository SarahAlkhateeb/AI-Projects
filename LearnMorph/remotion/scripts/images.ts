/**
 * Unlabelled illustrations from a Google image model, one art direction per style pack.
 *   npx tsx scripts/images.ts --run proto1 [--only gm_hero,gm_fish]
 * Reads runs/<run>/images/plan.json: { model, cap, packs: { <pack>: { art_direction, images: [{ key, subject, aspect, size, anchor? }] } } }.
 * The first image of a pack is its anchor; every other image is conditioned on it (sent as a reference image).
 * A ledger (runs/<run>/images/ledger.json) counts every successful generation and refuses to go past `cap`.
 * Words, labels, numbers and arrows are never requested here: they are drawn in code.
 * API verified against Google's image-generation docs (Interactions API, 27 Dec 2026).
 */
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { args, assetsDir, loadEnv, readJson, runDir, writeJson } from "./lib";

const a = args(); loadEnv();
const run = a.run ?? "proto1"; const only = a.only ? new Set(a.only.split(",")) : null; const force = a.force === "true";
const key = process.env.GOOGLE_API_KEY; if (!key) throw new Error("GOOGLE_API_KEY missing");
const dir = path.join(runDir(run), "images"); const plan = readJson(path.join(dir, "plan.json"));
if (process.env.LM_IMAGE_MODEL) plan.model = process.env.LM_IMAGE_MODEL;
const ledgerFile = path.join(dir, "ledger.json");
const ledger: { generated: { key: string; model: string; size: string; usage?: unknown; at: string }[] } = fs.existsSync(ledgerFile) ? readJson(ledgerFile) : { generated: [] };
const outDir = path.join(assetsDir(run), "img"); fs.mkdirSync(outDir, { recursive: true }); fs.mkdirSync(path.join(dir, "raw"), { recursive: true });

const NO_TEXT = "The image must contain no text of any kind: no letters, words, numbers, labels, captions, arrows, callouts, logos, signatures, watermarks or interface elements.";

async function generate(img: any, art: string, anchorPng?: Buffer) {
  const text = [
    anchorPng ? "Use the attached image only as a style reference: match its art style, palette, line quality, texture and background exactly. Do not copy its subject." : "",
    `Art direction: ${art}`, `Subject: ${img.subject}`, NO_TEXT,
  ].filter(Boolean).join("\n\n");
  const input: any[] = [{ type: "text", text }];
  if (anchorPng) input.push({ type: "image", mime_type: "image/jpeg", data: anchorPng.toString("base64") });
  const res = await fetch("https://generativelanguage.googleapis.com/v1beta/interactions", {
    method: "POST", headers: { "x-goog-api-key": key!, "Content-Type": "application/json", "Api-Revision": "2026-05-20" },
    body: JSON.stringify({ model: plan.model, input, response_format: { type: "image", mime_type: "image/jpeg", aspect_ratio: img.aspect, image_size: img.size } }),
  });
  const raw = await res.text();
  if (!res.ok) throw new Error(`${img.key}: Google ${res.status} ${raw.slice(0, 600)}`);
  fs.writeFileSync(path.join(dir, "raw", `${img.key}.json`), raw); // keep the raw answer: a parse bug must never cost a second generation
  const j = JSON.parse(raw);
  const parts = (j.steps ?? []).filter((s: any) => s.type === "model_output").flatMap((s: any) => s.content ?? []);
  const image = parts.find((p: any) => p.type === "image" && p.data) ?? j.output_image;
  if (!image?.data) throw new Error(`${img.key}: no image in response; raw saved. Top-level keys: ${Object.keys(j).join(", ")}`);
  ledger.generated.push({ key: img.key, model: plan.model, size: img.size, usage: j.usage, at: new Date().toISOString() }); writeJson(ledgerFile, ledger);
  return Buffer.from(image.data, "base64");
}

async function main() {
  for (const [pack, p] of Object.entries<any>(plan.packs)) {
    let anchor: Buffer | undefined;
    for (const [i, img] of p.images.entries()) {
      const src = path.join(dir, `${img.key}.src.jpg`); const out = path.join(outDir, `${img.key}.jpg`);
      const wanted = !only || only.has(img.key);
      if (wanted && (force || !fs.existsSync(src))) {
        if (ledger.generated.length >= plan.cap) throw new Error(`image cap reached (${plan.cap}); not generating ${img.key}`);
        if (i > 0 && !anchor) throw new Error(`${pack}: anchor image missing; generate ${p.images[0].key} first`);
        console.log(`generating ${img.key} (${img.aspect}, ${img.size})${i > 0 ? " conditioned on the anchor" : " as the anchor"} ...`);
        fs.writeFileSync(src, await generate(img, p.art_direction, i > 0 ? anchor : undefined));
      }
      if (fs.existsSync(src)) {
        const [w, h] = img.aspect === "16:9" ? [1920, 1080] : [1024, 1024];
        execFileSync("ffmpeg", ["-y", "-v", "error", "-i", src, "-vf", `scale=${w}:${h}:force_original_aspect_ratio=increase,crop=${w}:${h}`, "-q:v", "3", out]);
        if (i === 0) anchor = fs.readFileSync(out);
      }
    }
  }
  console.log(`images generated so far: ${ledger.generated.length}/${plan.cap}`);
}
main().catch((e) => { console.error(String(e.message ?? e)); process.exit(1); });
