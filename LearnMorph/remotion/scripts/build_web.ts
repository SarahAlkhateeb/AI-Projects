/**
 * Web lesson: one self-contained HTML file (player, lesson JSON, narration audio, pictures and fonts all inlined).
 *   npx tsx scripts/build_web.ts --run proto1 --pack geometric-morph      -> runs/proto1/geometric-morph/lesson.html
 * It opens from disk with a double click: no server, no network.
 */
import fs from "node:fs";
import path from "node:path";
import { build } from "esbuild";
import { imageKeys } from "../src/v3/compile";
import { fontFiles } from "../src/v3/fonts";
import { REMOTION_DIR, ROOT, args, assetsDir, compileRun, runDir, writeJson } from "./lib";

const WEB = path.join(ROOT, "lesson_web");
const MIME: Record<string, string> = { ".mp3": "audio/mpeg", ".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".svg": "image/svg+xml" };
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");

async function main() {
  const a = args(); const run = a.run ?? "proto1"; const pack = a.pack ?? "geometric-morph";
  const { compiled, issues } = compileRun(run, pack, "web");
  if (!compiled) { console.error(issues.join("\n")); process.exit(1); }
  const dataUri = (rel: string) => { const f = path.join(assetsDir(run), rel); return `data:${MIME[path.extname(f)]};base64,${fs.readFileSync(f).toString("base64")}`; };
  // only what this lesson uses goes into the page
  const used = new Set(compiled.scenes.flatMap((s) => imageKeys(s.props)));
  const lesson = { ...compiled, assets: Object.fromEntries([...used].map((k) => [k, dataUri(compiled.assets[k])])), scenes: compiled.scenes.map((s) => ({ ...s, audio: { ...s.audio, src: dataUri(s.audio.src) } })) };

  // fonts: the same files the renderer loads, cached next to the shell so the build works offline after the first run
  let fontCss = "";
  for (const f of fontFiles()) {
    const file = path.join(WEB, "fonts", `${f.family}-${f.weight}.woff2`);
    if (!fs.existsSync(file)) { const r = await fetch(f.url); if (!r.ok) throw new Error(`font ${f.url}: HTTP ${r.status}`); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, Buffer.from(await r.arrayBuffer())); }
    fontCss += `@font-face{font-family:"${f.family}";font-style:normal;font-weight:${f.weight};font-display:block;src:url(data:font/woff2;base64,${fs.readFileSync(file).toString("base64")}) format("woff2")}\n`;
  }
  const js = await build({
    entryPoints: [path.join(WEB, "src/main.tsx")], bundle: true, write: false, format: "iife", platform: "browser", target: "es2020", minify: true, legalComments: "none",
    jsx: "automatic", nodePaths: [path.join(REMOTION_DIR, "node_modules")], alias: { "@remotion/google-fonts/Outfit": path.join(WEB, "src/no_google_fonts.ts") }, define: { "process.env.NODE_ENV": '"production"' }, logLevel: "warning",
  });
  const code = js.outputFiles[0].text.replace(/<\/script/gi, "<\\/script");
  const css = fs.readFileSync(path.join(WEB, "src/shell.css"), "utf8");
  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(compiled.title ?? "Lesson")}</title>
<style>
${fontCss}${css}
body{background:${compiled.pack.canvas.background}}
</style>
</head>
<body>
<div id="app"></div>
<noscript>This lesson needs JavaScript. The video file next to it plays without.</noscript>
<script id="lm-data" type="application/json">${JSON.stringify(lesson).replace(/</g, "\\u003c")}</script>
<script>window.__LM_FONTS_EMBEDDED__ = true;</script>
<script>
${code}
</script>
</body>
</html>
`;
  if (/fonts\.(gstatic|googleapis)\.com/.test(html)) throw new Error("the page mentions Google Fonts; it must carry its own fonts");
  const out = path.join(runDir(run), pack, "lesson.html"); fs.mkdirSync(path.dirname(out), { recursive: true }); fs.writeFileSync(out, html);
  writeJson(path.join(runDir(run), pack, "compiled.web.json"), compiled);
  const mb = (n: number) => (n / 1e6).toFixed(2);
  console.log(`wrote ${out}  (${mb(html.length)} MB: player ${mb(code.length)}, data ${mb(JSON.stringify(lesson).length)}, fonts ${mb(fontCss.length)})`);
}
main().catch((e) => { console.error(e); process.exit(1); });
