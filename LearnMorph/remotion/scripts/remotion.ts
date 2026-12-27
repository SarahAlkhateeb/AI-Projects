/** One bundle + one headless browser per script run, shared by the MP4 render, the stills and the layout gate. */
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { bundle } from "@remotion/bundler";
import { openBrowser, renderMedia, renderStill, selectComposition } from "@remotion/renderer";
import { REMOTION_DIR } from "./lib";

/**
 * The already-downloaded native browser, or null to let Remotion fetch one. Passing the path skips Remotion's version check:
 * arm64 and x64 (Rosetta) node expect different versions in one shared VERSION file, so each deletes and re-downloads its
 * browser after the other has run, even under a render in progress. After upgrading Remotion, delete node_modules/.remotion.
 */
function installedBrowser() {
  const f = path.join(REMOTION_DIR, "node_modules/.remotion/chrome-headless-shell/mac-arm64/chrome-headless-shell-mac-arm64/chrome-headless-shell");
  return process.platform === "darwin" && fs.existsSync(f) ? f : null;
}

const MIME: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".map": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".mp3": "audio/mpeg", ".woff2": "font/woff2" };
/**
 * Serve the bundle on 127.0.0.1 at a port the OS picks. Remotion's own server uses http://localhost:3000-3100 and tests each port
 * by opening it on ::1 for a moment; with two runs at once Chrome can hit the other run's test socket (ERR_CONNECTION_RESET).
 */
async function serve(dir: string) {
  const server = http.createServer((req, res) => {
    const f = path.join(dir, path.normalize("/" + decodeURIComponent(new URL(req.url ?? "/", "http://x").pathname)));
    fs.readFile(f, (err, buf) => { if (err) { res.writeHead(404).end(); return; } res.writeHead(200, { "Content-Type": MIME[path.extname(f)] ?? "application/octet-stream", "Content-Length": buf.length }).end(buf); });
  });
  await new Promise<void>((ok, fail) => { server.once("error", fail); server.listen(0, "127.0.0.1", ok); });
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, close: () => { server.closeAllConnections(); server.close(); } };
}

export type Session = Awaited<ReturnType<typeof openSession>>;
export async function openSession(publicDir: string) {
  const dir = await bundle({ entryPoint: path.join(REMOTION_DIR, "src/index.ts"), publicDir, enableCaching: false }); // own temp dir, no shared webpack cache: several runs may build at once
  const server = await serve(dir); const serveUrl = server.url;
  const browser = await openBrowser("chrome", { browserExecutable: installedBrowser() });
  const comp = (id: string, inputProps: Record<string, unknown>) => selectComposition({ serveUrl, id, inputProps, puppeteerInstance: browser });
  type Comp = Awaited<ReturnType<typeof comp>>;
  return {
    serveUrl, comp,
    /** Render one frame. Returns the PNG/JPEG bytes and every console line the page printed. */
    async still(composition: Comp, inputProps: Record<string, unknown>, frame: number, output?: string, imageFormat: "png" | "jpeg" = "png", scale = 1) {
      const logs: string[] = [];
      // the component receives composition.props (resolved once by calculateMetadata), so per-frame props are merged in here
      const r = await renderStill({ composition: { ...composition, props: { ...composition.props, ...inputProps } }, serveUrl, inputProps, frame, output: output ?? null, imageFormat, scale, puppeteerInstance: browser, onBrowserLog: (l) => logs.push(l.text), ...(imageFormat === "jpeg" ? { jpegQuality: 90 } : {}) });
      return { buffer: r.buffer, logs };
    },
    async video(composition: Comp, inputProps: Record<string, unknown>, outputLocation: string, onProgress?: (p: number) => void) {
      await renderMedia({ composition, serveUrl, inputProps, codec: "h264", outputLocation, puppeteerInstance: browser, onProgress: (p) => onProgress?.(p.progress) });
    },
    close: async () => { await browser.close({ silent: true }); server.close(); fs.rmSync(dir, { recursive: true, force: true }); },
  };
}
