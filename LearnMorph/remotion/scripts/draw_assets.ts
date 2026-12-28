/**
 * Draws the label-free vector pictures a scene spec refers to, from the outlines in runs/<run>/images/shapes.json, once per look.
 *   npx tsx scripts/draw_assets.ts --run proto1
 * Output: static SVG files in runs/<run>/assets/img/<prefix>_<name>.svg. They are data, used by path exactly like a generated
 * image; a jpg/png with the same key (scripts/images.ts) takes precedence. No words, no animation.
 */
import fs from "node:fs";
import path from "node:path";
import rough from "roughjs";
import { args, assetsDir, readJson, runDir } from "./lib";

type Look = { kind: "flat" | "pen"; bg: string; ink: string; cool: string; warm: string; accent: string; support: string; muted: string; wash: number; /** For packs whose pictures are drawn on screen: each line once, no shading. */ hand?: boolean; /** Body colour for looks that must stay inside a measured palette. */ tissue?: string; /** Blood cells keep two colours even in a one-pen look. */ blood?: [string, string] };
const run = args().run ?? "proto1"; const S = readJson(path.join(runDir(run), "images", "shapes.json")); const gen = rough.generator();
const PREFIX: Record<string, string> = { "geometric-morph": "gm", "digital-blackboard": "bb", "paper-notebook": "pn", "measured-lecturer": "ml", "measured-3b1b": "mb" };

let uid = 0; let defs = "";
const lighten = (hex: string, k: number) => "#" + [1, 3, 5].map((i) => { const v = parseInt(hex.slice(i, i + 2), 16); return Math.round(k >= 0 ? v + (255 - v) * k : v * (1 + k)).toString(16).padStart(2, "0"); }).join("");
const seedOf = (d: string) => { let h = 7; for (const c of d) h = (h * 31 + c.charCodeAt(0)) % 2147483646; return h + 1; };

/** One closed shape: soft gradient body in the flat look, outline plus hatching (and an optional wash) in the pen look. */
function area(L: Look, d: string, color: string, o: { fill?: number; line?: number; gap?: number; solid?: boolean } = {}) {
  if (L.kind === "flat") {
    const id = `a${uid++}`; const f = o.fill ?? 1;
    defs += `<linearGradient id="${id}" x1="0" y1="0" x2="0.35" y2="1"><stop offset="0" stop-color="${lighten(color, 0.22)}" stop-opacity="${f}"/><stop offset="1" stop-color="${lighten(color, -0.3)}" stop-opacity="${f}"/></linearGradient>`;
    return `<path d="${d}" fill="url(#${id})" stroke="${lighten(color, 0.3)}" stroke-width="${o.line ?? 5}" stroke-linejoin="round"/>`;
  }
  if (L.hand) return `<path d="${d}" fill="${L.bg}"/>` + line(L, d, color, o.line ?? 7);
  const dr = gen.path(d, { seed: seedOf(d), roughness: 1.1, bowing: 0.8, stroke: color, strokeWidth: o.line ?? 7, ...(o.gap ? { fill: color, fillStyle: "hachure", hachureGap: o.gap, fillWeight: 3.4, hachureAngle: -40 } : {}) });
  const base = `<path d="${d}" fill="${o.solid ? color : L.bg}"/>` + (L.wash && !o.solid ? `<path d="${d}" fill="${color}" opacity="${L.wash}"/>` : "");
  return base + gen.toPaths(dr).map((p, i, all) => `<path d="${p.d}" stroke="${color}" stroke-width="${p.strokeWidth}" fill="none" stroke-linecap="round" stroke-linejoin="round" opacity="${all.length > 1 && i === 0 ? 0.7 : 1}"/>`).join("");
}
function line(L: Look, d: string, color: string, width = 8, op = 1) {
  if (L.kind === "flat") return `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" opacity="${op}"/>`;
  return gen.toPaths(gen.path(d, { seed: seedOf(d), roughness: 0.9, bowing: 0.7, stroke: color, strokeWidth: width, disableMultiStroke: !!L.hand })).map((p) => `<path d="${p.d}" stroke="${color}" stroke-width="${width}" fill="none" stroke-linecap="round" opacity="${op}"/>`).join("");
}
/** A tube: a wide stroke with a lighter core, or two pen edges. */
const tube = (L: Look, d: string, color: string, w: number) => L.hand ? line(L, d, color) : L.kind === "flat"
  ? `<path d="${d}" fill="none" stroke="${lighten(color, -0.25)}" stroke-width="${w}" stroke-linecap="round"/><path d="${d}" fill="none" stroke="${lighten(color, 0.12)}" stroke-width="${w * 0.55}" stroke-linecap="round"/>`
  : `<path d="${d}" fill="none" stroke="${color}" stroke-width="${w}" stroke-linecap="round"/><path d="${d}" fill="none" stroke="${L.bg}" stroke-width="${w - 14}" stroke-linecap="round"/>${L.wash ? `<path d="${d}" fill="none" stroke="${color}" opacity="${L.wash}" stroke-width="${w - 14}" stroke-linecap="round"/>` : ""}`;
const place = (body: string, x: number, y: number, k: number) => `<g transform="translate(${x} ${y}) scale(${k})">${body}</g>`;
const halo = (L: Look, cx: number, cy: number, r: number, color: string, op: number) => {
  if (L.kind !== "flat" || L.tissue) return ""; const id = `a${uid++}`; defs += `<radialGradient id="${id}"><stop offset="0" stop-color="${color}" stop-opacity="${op}"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></radialGradient>`;
  return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="url(#${id})"/>`;
};
const cell = (L: Look, x: number, y: number, r: number, color: string) => L.kind === "flat"
  ? `<circle cx="${x}" cy="${y}" r="${r}" fill="${color}" stroke="${L.bg}" stroke-width="4"/><circle cx="${x - r * 0.3}" cy="${y - r * 0.3}" r="${r * 0.28}" fill="#fff" opacity="0.5"/>`
  : `<circle cx="${x}" cy="${y}" r="${r}" fill="${color}" stroke="${L.bg}" stroke-width="5"/>`;

function heart(L: Look, o: { hole?: boolean; cells?: "apart" | "mixed" } = {}) {
  const h = S.heart; const pen = L.kind === "pen"; const muscle = pen ? L.ink : L.tissue ?? "#5B3550";
  const chamber = (d: string, c: string) => area(L, d, c, pen ? { gap: 15, line: 6 } : { line: 4 });
  if (L.hand && !o.hole) return line(L, h.muscle, muscle); // inside a small sketch the outline is enough
  let s = L.hand ? area(L, h.muscle, muscle) : tube(L, h.vena, L.cool, 74) + tube(L, h.pulm, L.cool, 66) + tube(L, h.aorta, L.warm, 76) + area(L, h.muscle, muscle, { line: 8 });
  s += (L.hand ? "" : chamber(h.ra, L.cool)) + chamber(h.rv, L.cool) + (L.hand ? "" : chamber(h.la, L.warm)) + chamber(h.lv, L.warm);
  if (o.hole) s += `<path d="M 440 560 C 480 545 540 545 590 556 L 594 640 C 550 652 500 652 470 642 Z" fill="${L.bg}"/>` + line(L, "M 458 556 C 500 544 540 544 566 552 M 480 646 C 520 656 552 656 584 646", L.accent, 9);
  const apart = [[330, 560, 0], [385, 620, 0], [430, 700, 0], [340, 640, 0], [640, 560, 1], [690, 600, 1], [640, 690, 1], [688, 520, 1]];
  const mixed = [[330, 560, 0], [530, 598, 0], [640, 640, 0], [385, 640, 1], [640, 550, 1], [470, 590, 1], [440, 700, 1], [690, 600, 0], [630, 720, 1], [350, 620, 0]];
  for (const [x, y, c] of o.cells ? (o.cells === "mixed" ? mixed : apart) : []) s += cell(L, x, y, 21, c ? L.blood?.[1] ?? L.warm : L.blood?.[0] ?? L.cool);
  return s;
}
function lungs(L: Look) {
  const c = L.kind === "flat" ? L.tissue ?? "#C98BA6" : L.ink; const l = S.lungs;
  return area(L, l.left, c, { line: 8 }) + area(L, l.right, c, { line: 8 }) + line(L, l.pipe, L.kind === "flat" ? L.ink : L.muted, 20) + (L.hand ? "" : line(L, l.twigs, L.kind === "flat" ? L.ink : L.muted, 9, 0.8));
}
function person(L: Look, vessels = true) {
  const c = L.kind === "flat" ? L.tissue ?? "#566384" : L.ink; const p = S.person;
  let s = area(L, p.head, c, { line: 7 }) + area(L, p.body, c, { line: 7 });
  if (vessels) s += line(L, "M 236 300 L 232 560 C 222 700 196 800 182 920 M 232 330 C 160 360 110 450 86 556", L.cool, 9) + line(L, "M 284 300 L 288 560 C 298 700 324 800 338 920 M 288 330 C 360 360 410 450 434 556", L.warm, 9) + cell(L, 262, 318, 26, L.warm);
  return s;
}
function fish(L: Look) {
  const f = S.fish; const flat = L.kind === "flat"; const c = flat ? L.tissue ?? "#1D3156" : L.ink; const fin = flat ? L.cool : L.ink;
  return area(L, f.tail, fin, { line: 7, gap: flat ? undefined : 26 }) + area(L, f.dorsal, fin, { line: 7, gap: flat ? undefined : 26 }) + area(L, f.belly, fin, { line: 7, gap: flat ? undefined : 26 }) + area(L, f.body, c, { line: 8 }) +
    (L.hand ? "" : line(L, f.scales, flat ? L.cool : L.muted, 6, flat ? 0.3 : 0.55)) + line(L, f.gills, L.accent, 11) + area(L, f.eye, L.ink, { solid: true, line: 4 }) + area(L, f.pupil, L.kind === "flat" ? "#10131C" : L.bg, { solid: true, line: 2 }) + line(L, f.mouth, L.ink, 7);
}
function frog(L: Look) {
  const g = S.frog; const c = L.support; const flat = L.kind === "flat"; const eye = flat ? "#F2EFE6" : L.bg;
  let s = area(L, `${g.legs.split(" M 738")[0]} Z`, c, { line: 8 }) + area(L, `M 738${g.legs.split(" M 738")[1]} Z`, c, { line: 8 }) + area(L, g.bump_l, c, { line: 8 }) + area(L, g.bump_r, c, { line: 8 }) + area(L, g.body, c, { line: 8 });
  s += flat ? `<path d="${g.belly}" fill="#F2EFE6" opacity="0.35"/>` : line(L, g.belly, c, 5, 0.6);
  for (const k of ["l", "r"]) s += area(L, g[`eye_${k}`], flat ? eye : L.ink, { line: 6 }) + `<path d="${g[`pupil_${k}`]}" fill="${flat ? "#10131C" : L.ink}"/><circle cx="${k === "l" ? 345 : 633}" cy="226" r="9" fill="${flat ? "#fff" : L.bg}"/>`;
  return s + line(L, g.mouth, flat ? "#123B31" : L.ink, 11) + line(L, g.nose, flat ? "#123B31" : L.ink, 9) + line(L, g.arms, flat ? lighten(c, 0.3) : c, flat ? 14 : 8) + `<path d="${g.spots}" fill="${lighten(c, -0.35)}" opacity="0.6"/>`;
}
/** Both loops: a small one up to the lungs, a big one down through the body, the heart where they meet. */
function loops(L: Look) {
  const up = (dx: number, c: string, dir: 1 | -1) => line(L, dir > 0 ? `M ${470 - dx} 360 C ${330 - dx} 330 ${330 - dx} 200 ${430 - dx} 170` : `M ${570 + dx} 170 C ${670 + dx} 200 ${670 + dx} 330 ${530 + dx} 360`, c, 20);
  const down = line(L, "M 560 440 C 820 480 860 900 600 1000", L.warm, 24) + line(L, "M 400 1000 C 140 900 180 480 440 440", L.cool, 24);
  return halo(L, 500, 400, 420, L.cool, 0.22) + up(0, L.cool, 1) + up(0, L.warm, -1) + down + place(lungs(L), 380, 20, 0.24) + place(person(L, false), 362, 500, 0.53) + place(heart(L), 385, 290, 0.23);
}

const out = path.join(assetsDir(run), "img"); fs.mkdirSync(out, { recursive: true });
for (const file of fs.readdirSync(path.join(runDir(run), "style_packs"))) {
  const name = file.replace(/\.json$/, ""); const pre = PREFIX[name]; if (!pre) continue; const pack = readJson(path.join(runDir(run), "style_packs", file));
  const hex = Object.fromEntries(pack.canvas.palette.map((p: any) => [p.role, p.hex])); const paper = pack.canvas.texture === "paper";
  const L = { kind: pack.build.mode === "drawn_live" ? "pen" : "flat", bg: pack.canvas.background, ...hex, wash: paper ? 0.16 : pack.behaviour ? 0 : 0.1, hand: !!pack.behaviour?.hand, ...(pack.behaviour ? { tissue: lighten(hex.muted, -0.45) } : {}), ...(pack.behaviour?.pen ? { blood: [hex.cool, hex.warm], cool: hex.ink, warm: hex.ink, accent: hex.ink, support: hex.ink, muted: hex.ink } : {}) } as Look;
  const save = (key: string, w: number, h: number, draw: () => string) => { uid = 0; defs = ""; const body = draw(); fs.writeFileSync(path.join(out, `${pre}_${key}.svg`), `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><defs>${defs}</defs>${body}</svg>`); };
  save("heart", 1000, 1000, () => heart(L)); save("lungs", 1000, 900, () => lungs(L)); save("person", 520, 1000, () => person(L)); save("fish", 1000, 660, () => fish(L)); save("frog", 1000, 800, () => frog(L));
  save("hero", 1920, 1080, () => halo(L, 1330, 540, 760, L.cool, 0.3) + halo(L, 1450, 560, 560, L.warm, 0.24) + place(heart(L), 860, 50, 0.98));
  save("fish_panel", 1000, 1083, () => halo(L, 500, 540, 520, L.cool, 0.3) + place(fish(L), 40, 235, 0.92));
  save("hole", 1000, 1083, () => halo(L, 500, 560, 560, L.cool, 0.25) + place(heart(L, { hole: true, cells: "apart" }), 10, 40, 0.98));
  save("hole_mix", 1000, 1083, () => halo(L, 500, 560, 560, L.cool, 0.25) + place(heart(L, { hole: true, cells: "mixed" }), 10, 40, 0.98));
  save("loops", 1000, 1083, () => loops(L));
  console.log(`${name}: 10 pictures`);
}
