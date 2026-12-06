// Render every preset view in a real browser, save screenshots, and fail on any
// console error. Optionally write the exported GLB.
//   node e2e/shots.mjs <outDir> [glb]
// Needs `pnpm dev` (or SHURI_URL pointing at a preview build) and Google Chrome.
import { chromium } from "playwright-core";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const BASE = process.env.SHURI_URL ?? "http://localhost:5187";
const outDir = process.argv[2] ?? "shots-out";
const wantGlb = process.argv[3] === "glb";
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--mute-audio"],
});
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
const errors = [];
page.on("console", (m) => {
  if (m.type() === "error" || m.type() === "warning") errors.push(`${m.type()}: ${m.text()}`);
});
page.on("pageerror", (e) => errors.push(`pageerror: ${e}`));

await page.goto(`${BASE}/?bare`);
await page.waitForFunction(() => window.__shuri && window.__shuri.frames() > 3, null, { timeout: 60_000 });
const info = await page.evaluate(() => ({ stats: window.__shuri.stats, views: window.__shuri.views }));
console.log("stats", JSON.stringify(info.stats));

const extra = (process.env.SHURI_LOOK ?? "").split(";").filter(Boolean);
for (const name of info.views) {
  await page.evaluate((n) => window.__shuri.setView(n), name);
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(outDir, `${name}.png`) });
  console.log("shot", name);
}
// SHURI_LOOK="name:px,py,pz:tx,ty,tz;..." adds ad-hoc cameras
for (const spec of extra) {
  const [name, pos, target] = spec.split(":");
  await page.evaluate(([p, t]) => window.__shuri.look(p, t), [pos.split(",").map(Number), target.split(",").map(Number)]);
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(outDir, `${name}.png`) });
  console.log("shot", name);
}

const t0 = await page.evaluate(() => window.__shuri.frames());
await page.waitForTimeout(2000);
const fps = ((await page.evaluate(() => window.__shuri.frames())) - t0) / 2;
console.log("fps", fps.toFixed(1));

if (wantGlb) {
  const b64 = await page.evaluate(() => window.__shuri.exportGlbBase64());
  const buf = Buffer.from(b64, "base64");
  writeFileSync(join(outDir, "shurijo-seiden.glb"), buf);
  console.log("glb bytes", buf.length);
}

await browser.close();
if (errors.length) {
  console.log("CONSOLE PROBLEMS:\n" + errors.join("\n"));
  process.exit(1);
}
console.log("no console errors");
