/** Contact sheet of every drawn picture, one row per look, for a quick visual check.  npx tsx scripts/picture_sheet.ts --run proto1 --out /tmp/sheet.png */
import fs from "node:fs";
import path from "node:path";
import { args, assetsDir, runDir } from "./lib";
import { openSession } from "./remotion";

async function main() {
  const a = args(); const run = a.run ?? "proto1"; const dir = path.join(assetsDir(run), "img");
  const rows = [...new Set(fs.readdirSync(dir).filter((f) => f.endsWith(".svg")).map((f) => f.split("_")[0]))]; const H = 330; let y = 0; let body = "";
  for (const r of rows) {
    const files = fs.readdirSync(dir).filter((f) => f.startsWith(`${r}_`) && f.endsWith(".svg")); const w = 1920 / files.length;
    const bg = r === "pn" ? "#F6EEDC" : r === "gm" ? "#10131C" : "#0A0A0B"; body += `<rect y="${y}" width="1920" height="${H}" fill="${bg}"/>`;
    files.forEach((f, i) => { body += `<image x="${i * w + 4}" y="${y + 6}" width="${w - 8}" height="${H - 12}" href="data:image/svg+xml;base64,${fs.readFileSync(path.join(dir, f)).toString("base64")}"/>`; }); y += H;
  }
  const props = { svg: `<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="${y}">${body}</svg>`, width: 1920, height: y };
  const s = await openSession(assetsDir(run)); await s.still(await s.comp("SvgStill", props), props, 0, a.out ?? path.join(runDir(run), "images", "sheet.png")); await s.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
