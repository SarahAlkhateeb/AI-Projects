/**
 * Layout gate only: how much of a picture's drawing is cut off by a box around it (its own frame, rounded corners, a crop or a zoom).
 * It compares the picture's own pixels with every box that clips it, so empty margins may be cut and drawn lines may not.
 */
type Box = { l: number; t: number; r: number; b: number; rad: number };
/** Drawn pixels of each picture file, as x, y shares of its size; null for a photo or a filled panel, which a box may crop. */
const drawnPixels = new Map<string, Float32Array | null>();
const MIN_ALPHA = 64, /** a picture whose edge is mostly painted is a panel, not a drawing */ PANEL = 0.5;

function pixelsOf(img: HTMLImageElement): Float32Array | null {
  const known = drawnPixels.get(img.src); if (known !== undefined) return known;
  const k = 800 / Math.max(img.naturalWidth, img.naturalHeight); const w = Math.round(img.naturalWidth * k), h = Math.round(img.naturalHeight * k);
  const c = document.createElement("canvas"); c.width = w; c.height = h; const ctx = c.getContext("2d", { willReadFrequently: true })!; ctx.drawImage(img, 0, 0, w, h);
  const a = ctx.getImageData(0, 0, w, h).data; const out: number[] = []; let edge = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (a[(y * w + x) * 4 + 3] >= MIN_ALPHA) { out.push((x + 0.5) / w, (y + 0.5) / h); if (!x || !y || x === w - 1 || y === h - 1) edge++; }
  const px = edge > PANEL * 2 * (w + h) ? null : Float32Array.from(out); drawnPixels.set(img.src, px); return px;
}
const boxOf = (el: HTMLElement): Box => { const r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, rad: (parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0) * (el.offsetWidth ? r.width / el.offsetWidth : 1) }; };
/** How far a point lies outside a box with rounded corners; 0 or less = inside. */
function outside(x: number, y: number, b: Box) {
  const dx = Math.max(b.l + b.rad - x, x - b.r + b.rad), dy = Math.max(b.t + b.rad - y, y - b.b + b.rad);
  return (dx > 0 && dy > 0 ? Math.hypot(dx, dy) : Math.max(dx, dy)) - b.rad;
}

/** `px`: how far the drawing reaches past the box, `share`: the part of the drawing that is lost, in percent. `k` turns page px into 1080p px. */
export function cutOff(el: Element, k: number): { px: number; share: number } | undefined {
  let worst: { px: number; share: number } | undefined;
  for (const img of Array.from(el.querySelectorAll("img"))) {
    if (Number(getComputedStyle(img).opacity) < 0.05 || !img.naturalWidth) continue; const pts = pixelsOf(img); if (!pts?.length) continue;
    const own = boxOf(img); const boxes = [own]; // an img always clips to itself: that is what object-fit: cover crops against
    for (let n = img.parentElement; n && !n.dataset.lmScene; n = n.parentElement) if (getComputedStyle(n).overflow !== "visible") boxes.push(boxOf(n));
    const W = own.r - own.l, H = own.b - own.t; const fit = getComputedStyle(img).objectFit; const sx = W / img.naturalWidth, sy = H / img.naturalHeight;
    const s = fit === "cover" ? Math.max(sx, sy) : fit === "contain" ? Math.min(sx, sy) : 0; const w = s ? s * img.naturalWidth : W, h = s ? s * img.naturalHeight : H;
    const x0 = own.l + (W - w) / 2, y0 = own.t + (H - h) / 2; let lost = 0, far = 0;
    for (let i = 0; i < pts.length; i += 2) { const d = Math.max(...boxes.map((b) => outside(x0 + pts[i] * w, y0 + pts[i + 1] * h, b))) * k; if (d > 1) { lost++; far = Math.max(far, d); } }
    if (lost && far > (worst?.px ?? 0)) worst = { px: Math.round(far * 10) / 10, share: Math.round((lost / (pts.length / 2)) * 10000) / 100 };
  }
  return worst;
}
