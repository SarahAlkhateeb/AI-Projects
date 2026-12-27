/**
 * One-off: convert a single-stroke SVG font (EMS Tech, SIL OFL, shipped in the `hersheytext` npm package)
 * into the JSON the draw-on templates use. Single-stroke glyphs are centre lines, so they can be revealed
 * along their length like any other pen stroke.
 *   npx tsx scripts/make_stroke_font.ts
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = path.join(here, "../node_modules/hersheytext/svg_fonts/EMSTech.svg");
const out = path.join(here, "../src/v3/strokeFont.json");
const xml = fs.readFileSync(src, "utf8");

const decode = (s: string) =>
  s.replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'");

const face = xml.match(/<font-face[^>]*>/)![0];
const attr = (tag: string, name: string) => tag.match(new RegExp(`${name}="([^"]*)"`))?.[1];
const glyphs: Record<string, { adv: number; d: string }> = {};
for (const tag of xml.match(/<glyph[^>]*\/>/g) ?? []) {
  const u = attr(tag, "unicode"); if (u === undefined) continue;
  const ch = decode(u); if ([...ch].length !== 1) continue;
  const d = attr(tag, "d") ?? "";
  if (/[^MLC0-9eE.\-\s]/.test(d)) throw new Error(`glyph ${ch}: unsupported path command in ${d.slice(0, 60)}`);
  glyphs[ch] = { adv: Number(attr(tag, "horiz-adv-x") ?? 378), d };
}
const ys = (d: string) => (d.match(/-?\d+(\.\d+)?/g) ?? []).map(Number).filter((_, i) => i % 2 === 1);
const top = (c: string) => Math.max(...ys(glyphs[c].d));
const json = {
  name: "EMS Tech", license: "SIL Open Font License 1.1", source: "hersheytext/svg_fonts/EMSTech.svg",
  unitsPerEm: Number(attr(face, "units-per-em")), ascent: Number(attr(face, "ascent")), descent: Number(attr(face, "descent")),
  capHeight: top("H"), xHeight: top("x"), glyphs,
};
fs.writeFileSync(out, JSON.stringify(json));
console.log(`wrote ${out}: ${Object.keys(glyphs).length} glyphs, capHeight ${json.capHeight}, xHeight ${json.xHeight}`);
