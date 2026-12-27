/**
 * Real fonts, loaded properly.
 *  - Render / Studio: @remotion/google-fonts fetches the files and blocks the render until they are ready.
 *  - Single-file web lesson: the build inlines the same woff2 files as @font-face data URLs and sets
 *    window.__LM_FONTS_EMBEDDED__, so nothing is fetched and the page works offline.
 * The drawn_live build mode letters with a single-stroke font instead (strokeFont.json), written stroke by stroke.
 */
import { loadFont as loadClean, getInfo as cleanInfo } from "@remotion/google-fonts/Outfit";

export const FONT_CLEAN = "Outfit";
export const FONT_WEIGHTS = ["400", "600"] as const;

export function ensureFonts() {
  if (typeof window === "undefined" || (window as any).__LM_FONTS_EMBEDDED__) return;
  loadClean("normal", { weights: [...FONT_WEIGHTS], subsets: ["latin"] });
}
/** woff2 URLs for the web build to inline: [{family, weight, url}]. */
export function fontFiles() {
  const info = cleanInfo() as any;
  return FONT_WEIGHTS.map((w) => ({ family: FONT_CLEAN, weight: w, url: info.fonts.normal[w].latin as string }));
}
