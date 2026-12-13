#!/usr/bin/env node
/*
 * Browser smoke check (development aid, no dependencies).
 * Drives an already-installed Chromium/Chrome over the DevTools protocol:
 * loads index.html from file:// and over HTTP, exercises drag, wheel, pinch,
 * pause, speed and the frame switch, then travels the whole zoom ladder
 * (wheel, pinch, rail, keyboard) out to the observable universe and back,
 * and writes screenshots of every stop.
 *
 *   CHROME_BIN=/path/to/chrome node tools/browser-check.js [outDir]
 */
'use strict';
const { execFileSync, spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { pathToFileURL } = require('node:url');

const ROOT = path.resolve(__dirname, '..');
function defaultOutput() {
  let workspace = path.dirname(ROOT);
  try {
    const common = execFileSync('git', ['rev-parse', '--path-format=absolute', '--git-common-dir'],
      { cwd: ROOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    workspace = path.dirname(common);
  } catch { /* Standalone copy, outside the workspace. */ }
  return path.join(workspace, '_data', 'solar-system-3d', 'browser-check');
}
const OUT = path.resolve(process.argv[2] || defaultOutput());
const CHROME = process.env.CHROME_BIN;
const PORT = 9300 + Math.floor(Math.random() * 400);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const results = [];
function check(name, ok, detail) {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

function serveStatic() {
  const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css' };
  const server = http.createServer((req, res) => {
    let rel;
    try {
      rel = decodeURIComponent(req.url.split('?')[0]);
    } catch {
      res.writeHead(400); res.end(); return;
    }
    if (rel.includes('\0')) { res.writeHead(400); res.end(); return; }
    const file = path.join(ROOT, rel === '/' ? 'index.html' : rel);
    const relative = path.relative(ROOT, file);
    if (path.isAbsolute(relative) || relative.split(path.sep)[0] === '..') {
      res.writeHead(404); res.end(); return;
    }
    fs.readFile(file, (error, content) => {
      if (error) { res.writeHead(404); res.end(); return; }
      res.writeHead(200, { 'content-type': types[path.extname(file)] || 'application/octet-stream' });
      res.end(content);
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

async function getJson(url) {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(url);
      if (r.ok) return await r.json();
    } catch (e) { /* not up yet */ }
    await sleep(150);
  }
  throw new Error('DevTools endpoint did not come up: ' + url);
}

class Page {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.logs = []; this.requests = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
      } else if (msg.method === 'Runtime.consoleAPICalled') {
        this.logs.push(msg.params.type + ': ' + msg.params.args.map((a) => a.value || a.description).join(' '));
      } else if (msg.method === 'Runtime.exceptionThrown') {
        this.logs.push('exception: ' + (msg.params.exceptionDetails.exception || {}).description);
      } else if (msg.method === 'Log.entryAdded') {
        this.logs.push(msg.params.entry.level + ': ' + msg.params.entry.text);
      } else if (msg.method === 'Network.requestWillBeSent') {
        this.requests.push(msg.params.request.url);
      }
    });
  }
  send(method, params) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception.description || r.exceptionDetails.text);
    return r.result.value;
  }
  async viewport(width, height, scale, mobile) {
    await this.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: scale, mobile: !!mobile });
    await this.send('Emulation.setTouchEmulationEnabled', { enabled: !!mobile });
  }
  async goto(url) {
    this.requests.length = 0;
    await this.send('Page.navigate', { url });
    for (let i = 0; i < 100; i++) {
      await sleep(100);
      const s = await this.eval('document.readyState === "complete" ? (document.documentElement.dataset.status || "") : ""').catch(() => '');
      if (s) return s;
    }
    return 'timeout';
  }
  async shot(name) {
    const r = await this.send('Page.captureScreenshot', { format: 'png' });
    const file = path.join(OUT, name);
    fs.writeFileSync(file, Buffer.from(r.data, 'base64'));
    return file;
  }
  state() { return this.eval('SolarSim.app.state()'); }
  zoom() { return this.eval('SolarSim.app.zoomState()'); }
  /** Wait until a camera flight has finished. */
  async settle() {
    await sleep(250); // a tap becomes a click a moment later
    for (let i = 0; i < 80; i++) {
      await sleep(100);
      if (!(await this.eval('SolarSim.app.zoomState().tweening'))) break;
    }
    await sleep(120);
    return this.zoom();
  }
  async wheel(x, y, deltaY) {
    await this.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y, deltaX: 0, deltaY });
  }
  /** Two fingers on a horizontal line around (cx, cy): gap0 -> gap1 px. Closing the gap zooms out. */
  async pinch(cx, cy, gap0, gap1) {
    const pts = (gap) => [[cx - gap / 2, cy], [cx + gap / 2, cy]];
    await this.touch('touchStart', pts(gap0));
    for (let i = 1; i <= 6; i++) await this.touch('touchMove', pts(gap0 + ((gap1 - gap0) * i) / 6));
    await this.touch('touchEnd', []);
  }
  async key(key, code, vk) {
    await this.send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk });
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk });
  }
  async drag(x0, y0, x1, y1) {
    const ev = (type, x, y) => this.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 });
    await ev('mousePressed', x0, y0);
    for (let i = 1; i <= 8; i++) await ev('mouseMoved', x0 + ((x1 - x0) * i) / 8, y0 + ((y1 - y0) * i) / 8);
    await ev('mouseReleased', x1, y1);
  }
  async touch(type, points) {
    await this.send('Input.dispatchTouchEvent', { type, touchPoints: points.map((p, i) => ({ x: p[0], y: p[1], id: i })) });
  }
  async tap(selector) {
    const r = await this.eval(`(() => { const b = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
    await this.touch('touchStart', [r]);
    await this.touch('touchEnd', []);
  }
  async click(selector) {
    const r = await this.eval(`(() => { const b = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
    await this.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: r[0], y: r[1], button: 'left', buttons: 1, clickCount: 1 });
    await this.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: r[0], y: r[1], button: 'left', clickCount: 1 });
  }
}

/** Layout audit: controls on screen, big enough to tap, not overlapping each other. */
const LAYOUT_PROBE = `(() => {
  const vw = innerWidth, vh = innerHeight;
  const items = Array.from(document.querySelectorAll('.segmented button, .controls button, .zoom button, #zoom-rail'))
    .filter((el) => getComputedStyle(el).display !== 'none' && el.getClientRects().length).map((el) => {
      const b = el.getBoundingClientRect();
      return { id: el.id || el.dataset.frame, x: b.x, y: b.y, w: b.width, h: b.height };
    });
  const offscreen = items.filter((i) => i.x < 0 || i.y < 0 || i.x + i.w > vw || i.y + i.h > vh).map((i) => i.id);
  const small = items.filter((i) => i.w < 40 || i.h < 40).map((i) => i.id + ':' + Math.round(i.w) + 'x' + Math.round(i.h));
  const overlaps = [];
  for (let a = 0; a < items.length; a++) for (let b = a + 1; b < items.length; b++) {
    const p = items[a], q = items[b];
    if (p.x < q.x + q.w - 0.5 && p.x + p.w - 0.5 > q.x && p.y < q.y + q.h - 0.5 && p.y + p.h - 0.5 > q.y) overlaps.push(p.id + '/' + q.id);
  }
  const bars = ['.top .segmented', '.date', '.controls'].map((s) => document.querySelector(s).getBoundingClientRect());
  const covered = bars.reduce((s, b) => s + b.height, 0) / vh;
  return { offscreen, small, overlaps, covered, scroll: document.documentElement.scrollWidth > vw };
})()`;

/** Fraction of non-dark pixels and mean colour inside a CSS-pixel box of the WebGL canvas. */
const pixelProbe = (x, y, w, h) => `(() => {
  SolarSim.app.step(0);
  const c = document.getElementById('scene'), gl = c.getContext('webgl');
  const k = c.width / c.clientWidth;
  const px = Math.round(${x} * k), py = Math.round(c.height - (${y} + ${h}) * k), pw = Math.round(${w} * k), ph = Math.round(${h} * k);
  const buf = new Uint8Array(pw * ph * 4);
  gl.readPixels(px, py, pw, ph, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  let lit = 0, r = 0, g = 0, b = 0;
  for (let i = 0; i < buf.length; i += 4) { r += buf[i]; g += buf[i + 1]; b += buf[i + 2]; if (buf[i] + buf[i + 1] + buf[i + 2] > 90) lit++; }
  const n = buf.length / 4;
  return { lit: lit / n, r: r / n, g: g / n, b: b / n };
})()`;

async function main() {
  if (!CHROME || !fs.existsSync(CHROME)) {
    console.error('Set CHROME_BIN to an installed Chromium/Chrome executable.');
    process.exit(2);
  }
  fs.mkdirSync(OUT, { recursive: true });
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'solar3d-profile-'));
  const server = await serveStatic();
  const httpUrl = `http://127.0.0.1:${server.address().port}/index.html`;
  const fileUrl = pathToFileURL(path.join(ROOT, 'index.html')).href;

  const chrome = spawn(CHROME, [
    '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    '--no-sandbox', 'about:blank',
  ], { stdio: 'ignore' });

  try {
    const targets = await getJson(`http://127.0.0.1:${PORT}/json/list`);
    const target = targets.find((t) => t.type === 'page');
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { ws.addEventListener('open', resolve); ws.addEventListener('error', reject); });
    const page = new Page(ws);
    await page.send('Page.enable');
    await page.send('Runtime.enable');
    await page.send('Log.enable');
    await page.send('Network.enable');

    // ---- 1. file:// on a portrait phone ------------------------------------
    await page.viewport(390, 844, 2, true);
    let status = await page.goto(fileUrl);
    check('file:// loads and starts (double-click entry)', status === 'ready', `status=${status} ${await page.eval('document.documentElement.dataset.error || ""')}`);
    let s = await page.state();
    check('default view is the galactic (travelling) frame', s.frame === 'galactic' && s.blend === 1);
    check('trail history exists at first paint', s.trailCounts.every((n) => n >= 2) && s.trailCounts.slice(1).every((n) => n > 20), s.trailCounts.join(','));
    check('eight planets positioned', s.planets.length === 8 && s.planets.every((p) => p.center.every(Number.isFinite)));
    await page.shot('phone-390-galactic.png');

    const sunBox = await page.eval(pixelProbe(390 * 0.54 - 30, 844 * 0.3 - 30, 60, 60));
    check('Sun disc is drawn warm where the lens shift puts it', sunBox.lit > 0.95 && sunBox.r > sunBox.g && sunBox.g > sunBox.b, JSON.stringify(sunBox));
    const sky = await page.eval(pixelProbe(0, 420, 390, 330));
    check('trails drawn below the Sun, sky mostly dark', sky.lit > 0.003 && sky.lit < 0.35, `lit=${sky.lit.toFixed(4)}`);

    let layout = await page.eval(LAYOUT_PROBE);
    check('390x844 layout: on screen, tappable, no overlap', !layout.offscreen.length && !layout.small.length && !layout.overlaps.length && !layout.scroll, JSON.stringify(layout));
    check('UI covers little of the sky', layout.covered < 0.16, `bars=${(layout.covered * 100).toFixed(1)}% of height`);
    const labels = await page.eval(`Array.from(document.querySelectorAll('.label:not(.atlas-label)'), (el) => el.textContent)`);
    const planetNames = ['水星', '金星', '地球', '火星', '木星', '土星', '天王星', '海王星'];
    check('eight Japanese planet labels exist', labels.length === planetNames.length
      && planetNames.every((name) => labels.includes(name)), labels.join(' '));

    // ---- 2. time: runs, pauses, speed has no FPS dependence -----------------
    const t0 = await page.state(); await sleep(1000); const t1 = await page.state();
    const rate = t1.tDays - t0.tDays;
    check('time advances at ~30 days per real second', rate > 20 && rate < 40, `${rate.toFixed(1)} days in ~1 s`);
    await page.tap('#play');
    const p0 = await page.state(); await sleep(400); const p1 = await page.state();
    check('pause holds simulated time', p0.paused && p1.tDays === p0.tDays, await page.eval(`document.getElementById('play').getAttribute('aria-label')`));
    await page.tap('#faster'); await page.tap('#faster');
    const sp = await page.eval(`document.getElementById('speed').textContent`);
    check('speed stepper shows units', sp === '1年/秒' && (await page.state()).daysPerSecond === 365.25, sp);
    check('speed change while paused does not move time', (await page.state()).tDays === p0.tDays);
    await page.tap('#slower'); await page.tap('#slower');
    await page.tap('#play');
    await sleep(300);
    check('resume continues', (await page.state()).tDays > p0.tDays && !(await page.state()).paused);

    // ---- 3. camera: touch drag, pinch --------------------------------------
    const c0 = (await page.state()).camera;
    await page.touch('touchStart', [[200, 520]]);
    for (let i = 1; i <= 6; i++) await page.touch('touchMove', [[200 + i * 15, 520 + i * 8]]);
    await page.touch('touchEnd', []);
    const c1 = (await page.state()).camera;
    check('one-finger drag orbits the camera', Math.abs(c1.yaw - c0.yaw) > 0.3 && Math.abs(c1.pitch - c0.pitch) > 0.15 && c1.dist === c0.dist, `yaw ${c0.yaw.toFixed(2)}→${c1.yaw.toFixed(2)} pitch ${c0.pitch.toFixed(2)}→${c1.pitch.toFixed(2)}`);
    await page.touch('touchStart', [[150, 500], [250, 500]]);
    for (let i = 1; i <= 6; i++) await page.touch('touchMove', [[150 - i * 10, 500], [250 + i * 10, 500]]);
    await page.touch('touchEnd', []);
    const c2 = (await page.state()).camera;
    check('pinch out zooms in', c2.dist < c1.dist * 0.6, `dist ${c1.dist.toFixed(1)}→${c2.dist.toFixed(1)}`);
    await page.shot('phone-390-after-drag-pinch.png');

    // ---- 4. frame switch ----------------------------------------------------
    await page.tap('#play'); // pause so the comparison is exact
    const before = await page.state();
    await page.tap('[data-frame="heliocentric"]');
    await sleep(2200);
    const helio = await page.state();
    check('switch to heliocentric preserves time', helio.frame === 'heliocentric' && helio.blend === 0 && helio.tDays === before.tDays);
    const sameNow = helio.planets.every((p, i) => p.center.every((v, k) => Math.abs(v - before.planets[i].center[k]) < 1e-4));
    check('present planet positions are identical in both frames', sameNow);
    check('history is re-derived per frame (one revolution each)', helio.trailCounts.slice(1).every((n) => n >= 180 && n <= 184) && helio.trailCounts[0] === 2, helio.trailCounts.join(','));
    const centre = await page.eval(pixelProbe(195 - 4, 422 - 4, 8, 8));
    check('Sun sits at the screen centre in the heliocentric view', centre.lit === 1 && centre.r > centre.b, JSON.stringify(centre));
    await page.shot('phone-390-heliocentric.png');
    await page.tap('[data-frame="galactic"]');
    await sleep(2200);
    const backState = await page.state();
    check('switch back restores the galactic view and the user camera', backState.frame === 'galactic' && backState.blend === 1 && backState.tDays === before.tDays && Math.abs(backState.camera.dist - before.camera.dist) < 1e-6);
    await page.tap('#play');

    // ---- 5. legend ----------------------------------------------------------
    await page.tap('#about-toggle');
    const aboutText = await page.eval(`document.getElementById('about').hidden ? '' : document.getElementById('about').innerText`);
    check('legend states adjusted scales and the short-interval approximation',
      /0\.55 乗/.test(aboutText) && /1\/14/.test(aboutText) && /短い区間/.test(aboutText)
      && aboutText.includes('1800〜2050年') && aboutText.includes('模式'), aboutText.replace(/\s+/g, ' ').slice(0, 80));
    const aboutBox = await page.eval(`(() => { const b = document.getElementById('about').getBoundingClientRect(); return [b.x, b.y, b.right, b.bottom, innerWidth, innerHeight]; })()`);
    check('legend fits the phone screen', aboutBox[0] >= 0 && aboutBox[1] >= 0 && aboutBox[2] <= aboutBox[4] && aboutBox[3] <= aboutBox[5], aboutBox.map(Math.round).join(','));
    await page.shot('phone-390-legend.png');
    await page.tap('#about-close');

    // ---- 5b. zoom ladder on the phone: pinch, rail, home ---------------------
    await page.tap('#play'); // pause: zooming must not be what moves the date
    const z0 = await page.zoom();
    const s0 = await page.state();
    const timeUi = (shown) => `['#play', '.speed', '.segmented', '.date'].every((s) => (getComputedStyle(document.querySelector(s)).display !== 'none') === ${shown})`;
    const noteText = () => page.eval(`document.getElementById('region-note').textContent`);
    const railInfo = await page.eval(`(() => { const r = document.getElementById('zoom-rail'), b = r.getBoundingClientRect();
      return { role: r.getAttribute('role'), text: r.getAttribute('aria-valuetext'), tab: r.tabIndex, x: b.x, y: b.y, w: b.width, h: b.height, vw: innerWidth, vh: innerHeight,
        home: document.getElementById('zoom-home').getAttribute('aria-label') }; })()`);
    check('zoom rail is an accessible slider on screen', railInfo.role === 'slider' && railInfo.tab === 0 && /太陽系/.test(railInfo.text)
      && railInfo.w >= 44 && railInfo.h >= 150 && railInfo.x >= 0 && railInfo.x + railInfo.w <= railInfo.vw && railInfo.home === '太陽系に戻る', JSON.stringify(railInfo));
    check('rail has stops from the solar system to the observable universe', z0.stops.length >= 7 && z0.stops[0].id === 'solar'
      && z0.stops[z0.stops.length - 1].id === 'universe' && z0.stops[z0.stops.length - 1].fraction === 1, z0.stops.map((m) => m.id).join(' '));

    const pinchRegions = [z0.region];
    let pinchPrev = z0.dist, pinchMonotonic = true, pinchLit = 1;
    const PINCHES = 14;
    for (let i = 0; i < PINCHES; i++) {
      await page.pinch(170, 500, 300, 40);
      const z = await page.zoom();
      if (!(z.dist > pinchPrev)) pinchMonotonic = false;
      pinchPrev = z.dist;
      if (pinchRegions[pinchRegions.length - 1] !== z.region) pinchRegions.push(z.region);
      pinchLit = Math.min(pinchLit, (await page.eval(pixelProbe(0, 0, 390, 844))).lit);
    }
    const zPinched = await page.zoom();
    check('pinching together zooms out through every scale', pinchMonotonic && zPinched.dist > z0.dist * 1e9, `dist ${z0.dist.toFixed(1)}→${zPinched.dist.toExponential(2)} via ${pinchRegions.join('>')}`);
    check('never a blank screen while pinching out', pinchLit > 0.0004, `least lit share ${pinchLit.toFixed(5)}`);
    check('time controls and date leave the map when zoomed out', zPinched.cosmic && await page.eval(timeUi(false)));
    for (let i = 0; i < PINCHES; i++) await page.pinch(170, 500, 40, 300);
    const zBack = await page.zoom();
    const sBack = await page.state();
    check('pinching apart the same amount returns to the start', Math.abs(zBack.dist / z0.dist - 1) < 1e-6 && !zBack.cosmic, `dist ${zBack.dist}`);
    check('zoom keeps the direction of view and the date', sBack.camera.yaw === s0.camera.yaw && sBack.camera.pitch === s0.camera.pitch && sBack.tDays === s0.tDays);
    check('time controls are back in the close-up', await page.eval(timeUi(true)));

    // Rail: one tap at the top reaches the far end; each stop gets a screenshot.
    const railBox = await page.eval(`(() => { const b = document.getElementById('zoom-rail').getBoundingClientRect(); return [b.x + b.width / 2, b.y, b.height]; })()`);
    const railTap = async (fraction) => {
      const p = [railBox[0], railBox[1] + railBox[2] * (1 - fraction)];
      await page.touch('touchStart', [p]);
      await page.touch('touchEnd', []);
      return page.settle();
    };
    const zEnd = await railTap(1);
    check('one tap on the rail reaches the whole observable universe', zEnd.dist === zEnd.maxDist && zEnd.region === 'universe' && zEnd.fraction === 1, `${zEnd.regionJa} ${zEnd.scaleJa}`);
    const fits = (z, w, h) => z.horizonOutline && z.horizonOutline.x < 0.9 && z.horizonOutline.y < 0.9
      && Math.abs(z.horizonOutline.x * w - z.horizonOutline.y * h) < 0.01 * w && Math.abs(z.shift[0]) < 1e-9 && Math.abs(z.shift[1]) < 1e-9;
    check('390x844: the entire horizon sphere is framed, centred on us', fits(zEnd, 390, 844) && zEnd.horizonOutline.opacity > 0.8, JSON.stringify(zEnd.horizonOutline));
    check('horizon is labelled as an upper bound with its radius', zEnd.names.some((n) => /上限/.test(n) && /465億光年/.test(n))
      && /上限/.test(await noteText()) && /模式/.test(await noteText()) && zEnd.layers.includes('horizon'), zEnd.names.join('、'));
    const ringEdge = await page.eval(pixelProbe(195 - 60, 422 - zEnd.horizonOutline.y * 422 - 6, 120, 12));
    const outside = await page.eval(pixelProbe(0, 110, 390, 40));
    check('horizon outline is drawn; nothing is drawn far outside it', ringEdge.lit > 0.01 && outside.lit < 0.02, `edge ${ringEdge.lit.toFixed(3)} outside ${outside.lit.toFixed(3)}`);
    await page.shot('phone-390-zoom-universe.png');
    for (const stop of zEnd.stops.slice(1, -1)) {
      const z = await railTap(stop.fraction);
      check(`rail stop ${stop.id}: arrives and shows content`, Math.abs(z.dist / stop.dist - 1) < 1e-9 && z.region === stop.id && z.layers.length > 0, `${z.regionJa}｜${z.scaleJa}｜${z.layers.join(',')}｜${z.names.join('、')}`);
      await page.shot(`phone-390-zoom-${stop.id}.png`);
    }
    const mw = await railTap(zEnd.stops.find((m) => m.id === 'milkyway').fraction);
    check('Milky Way view: disc recentred with the Sun off-centre, sketch labelled as such', Math.hypot(mw.shift[0], mw.shift[1]) > 0.05 && mw.layers.includes('milkyWay')
      && mw.names.includes('太陽系') && /模式/.test(await noteText()), `shift ${mw.shift.map((v) => v.toFixed(3))}`);
    // Drag along the rail scrubs continuously.
    const dragY = (f) => railBox[1] + railBox[2] * (1 - f);
    await page.touch('touchStart', [[railBox[0], dragY(mw.fraction)]]);
    let scrubPrev = mw.dist, scrubOk = true;
    for (let i = 1; i <= 8; i++) {
      await page.touch('touchMove', [[railBox[0], dragY(mw.fraction) - i * 6]]);
      const d = (await page.zoom()).dist; // moves are delivered with the next frame
      if (!(d >= scrubPrev) || d > scrubPrev * 30) scrubOk = false;
      scrubPrev = d;
    }
    await page.touch('touchEnd', []);
    await sleep(120);
    scrubPrev = (await page.zoom()).dist;
    check('dragging the rail scrubs the scale without steps', scrubOk && scrubPrev > mw.dist * 2 && scrubPrev < mw.dist * 1e4, `${mw.dist.toExponential(2)}→${scrubPrev.toExponential(2)}`);
    await page.tap('#zoom-home');
    const zHome = await page.settle();
    const sHome = await page.state();
    check('home button returns to the opening view of the solar system', Math.abs(zHome.dist - 16) < 1e-9 && zHome.region === 'solar' && !zHome.cosmic
      && Math.abs(sHome.camera.pitch - 12 * Math.PI / 180) < 1e-9 && sHome.tDays === s0.tDays, `dist ${zHome.dist}`);
    const sunAgain = await page.eval(pixelProbe(390 * 0.54 - 30, 844 * 0.3 - 30, 60, 60));
    check('close-up Sun is back where it was', sunAgain.lit > 0.95 && sunAgain.r > sunAgain.g && sunAgain.g > sunAgain.b, JSON.stringify(sunAgain));
    await page.tap('#play');

    // ---- 6. 320 px wide -----------------------------------------------------
    await page.viewport(320, 568, 2, true);
    status = await page.goto(fileUrl);
    layout = await page.eval(LAYOUT_PROBE);
    check('320x568 layout: on screen, tappable, no overlap', status === 'ready' && !layout.offscreen.length && !layout.small.length && !layout.overlaps.length && !layout.scroll, JSON.stringify(layout));
    await page.tap('#about-toggle');
    const box320 = await page.eval(`(() => { const b = document.getElementById('about').getBoundingClientRect(); return [b.x, b.y, b.right, b.bottom, innerWidth, innerHeight]; })()`);
    check('320 px: legend fits', box320[0] >= 0 && box320[1] >= 0 && box320[2] <= box320[4] && box320[3] <= box320[5], box320.map(Math.round).join(','));
    await page.shot('phone-320-legend.png');
    await page.tap('#about-close');
    await page.shot('phone-320-galactic.png');
    await page.eval('SolarSim.app.zoomToDist(Infinity)');
    const z320 = await page.settle();
    check('320x568: the entire horizon sphere is framed', z320.dist === z320.maxDist && z320.horizonOutline.x < 0.9 && z320.horizonOutline.y < 0.9
      && Math.abs(z320.horizonOutline.x * 320 - z320.horizonOutline.y * 568) < 3.2, JSON.stringify(z320.horizonOutline));
    layout = await page.eval(LAYOUT_PROBE);
    const readout320 = await page.eval(`(() => { const b = document.querySelector('.readout').getBoundingClientRect(); return [b.x, b.right, innerWidth, document.getElementById('region').textContent, document.getElementById('scale-text').textContent]; })()`);
    check('320x568 overview: controls and readout on screen', !layout.offscreen.length && !layout.overlaps.length && !layout.scroll && readout320[0] >= 0 && readout320[1] <= readout320[2]
      && readout320[3] === '観測可能な宇宙' && /億光年$/.test(readout320[4]), JSON.stringify(layout) + ' ' + readout320.slice(3).join(' '));
    await page.shot('phone-320-zoom-universe.png');

    // ---- 7. desktop over HTTP ----------------------------------------------
    await page.viewport(1440, 900, 1, false);
    status = await page.goto(httpUrl);
    check('static HTTP loads and starts', status === 'ready', status);
    const external = page.requests.filter((u) => !u.startsWith(`http://127.0.0.1:${server.address().port}/`) && !u.startsWith('data:'));
    check('no external requests at runtime', external.length === 0, external.join(' '));
    layout = await page.eval(LAYOUT_PROBE);
    check('1440x900 layout ok', !layout.offscreen.length && !layout.overlaps.length && !layout.scroll, JSON.stringify(layout));
    await sleep(600);
    await page.shot('desktop-1440-galactic.png');
    const d0 = (await page.state()).camera;
    await page.drag(600, 600, 760, 520);
    const d1 = (await page.state()).camera;
    check('mouse drag orbits the camera', Math.abs(d1.yaw - d0.yaw) > 0.5 && Math.abs(d1.pitch - d0.pitch) > 0.2);
    await page.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 700, y: 500, deltaX: 0, deltaY: 600 });
    await sleep(100);
    const d2 = (await page.state()).camera;
    check('wheel zooms out', d2.dist > d1.dist * 1.5, `dist ${d1.dist.toFixed(1)}→${d2.dist.toFixed(1)}`);
    await page.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
    await page.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
    check('space key pauses', (await page.state()).paused);
    await page.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
    await page.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
    await page.click('[data-frame="heliocentric"]');
    await sleep(2200);
    check('desktop click switches frame', (await page.state()).frame === 'heliocentric');
    await page.shot('desktop-1440-heliocentric.png');

    // ---- 8. desktop: wheel through the whole ladder, keyboard on the rail ---
    await page.click('[data-frame="galactic"]');
    await sleep(2200);
    await page.click('#play'); // pause
    check('paused for the zoom checks', (await page.state()).paused);
    await page.click('#zoom-home');
    const w0 = await page.settle();
    const ws0 = await page.state();
    for (let i = 0; i < 30; i++) await page.wheel(700, 500, 120);
    const wMid = await page.zoom();
    for (let i = 0; i < 30; i++) await page.wheel(700, 500, -120);
    const wBack = await page.zoom();
    check('wheel zoom is reversible', wMid.dist > w0.dist * 1000 && Math.abs(wBack.dist / w0.dist - 1) < 1e-9, `${w0.dist.toFixed(2)}→${wMid.dist.toExponential(2)}→${wBack.dist.toFixed(2)}`);
    const wheelRegions = [w0.region];
    let wheelLit = 1, wheelDark = '', wheelSteps = 0, wheelMonotonic = true, wheelPrev = wBack.dist, biggestStep = 0;
    for (; wheelSteps < 400; wheelSteps++) {
      await page.wheel(700, 500, 120);
      const z = await page.zoom();
      if (!(z.dist >= wheelPrev)) wheelMonotonic = false;
      biggestStep = Math.max(biggestStep, z.dist / wheelPrev);
      wheelPrev = z.dist;
      if (wheelRegions[wheelRegions.length - 1] !== z.region) wheelRegions.push(z.region);
      const lit = (await page.eval(pixelProbe(0, 0, 1440, 900))).lit;
      if (lit < wheelLit) { wheelLit = lit; wheelDark = `${z.regionJa} ${z.scaleJa}`; }
      if (z.dist >= z.maxDist) break;
    }
    const wEnd = await page.zoom();
    check('wheel alone travels from the planets to the observable universe', wEnd.dist === wEnd.maxDist && wheelMonotonic && wheelSteps < 200, `${wheelSteps + 1} notches, largest step x${biggestStep.toFixed(2)}`);
    check('every region is passed in order', wheelRegions.join('>') === 'solar>outskirts>oort>stars>neighborhood>milkyway>localgroup>galaxies>universe', wheelRegions.join('>'));
    check('never a blank screen on the way out', wheelLit > 0.0004, `least lit share ${wheelLit.toFixed(5)} at ${wheelDark}`);
    check('1440x900: the entire horizon sphere is framed', wEnd.horizonOutline.x < 0.9 && wEnd.horizonOutline.y < 0.9 && Math.abs(wEnd.horizonOutline.x * 1440 - wEnd.horizonOutline.y * 900) < 14.4, JSON.stringify(wEnd.horizonOutline));
    const wsEnd = await page.state();
    check('zooming changed neither the orientation nor the date', wsEnd.camera.yaw === ws0.camera.yaw && wsEnd.camera.pitch === ws0.camera.pitch && wsEnd.tDays === ws0.tDays);
    await page.shot('desktop-1440-zoom-universe.png');
    await page.drag(600, 500, 720, 430);
    const wsTurn = await page.state();
    check('drag still rotates in the overview', Math.abs(wsTurn.camera.yaw - wsEnd.camera.yaw) > 0.3 && (await page.zoom()).dist === wEnd.dist);
    await page.shot('desktop-1440-zoom-universe-rotated.png');

    await page.eval(`document.getElementById('zoom-rail').focus()`);
    const visited = [];
    for (let i = 0; i < 12; i++) {
      await page.key('PageDown', 'PageDown', 34);
      const z = await page.settle();
      visited.push(z.region);
      if (z.region === 'solar') break;
      await page.shot(`desktop-1440-zoom-${z.region}.png`);
    }
    check('PageDown on the rail steps back through the stops to the solar system', visited.join('>') === 'galaxies>localgroup>milkyway>stars>oort>outskirts>solar', visited.join('>'));
    const kHome = await page.zoom();
    check('keyboard arrives at the opening view', Math.abs(kHome.dist - w0.dist) < 1e-9 && !kHome.cosmic, `dist ${kHome.dist}`);
    await page.key('End', 'End', 35);
    const kEnd = await page.settle();
    await page.key('Home', 'Home', 36);
    const kBack = await page.settle();
    check('End and Home jump between the two extremes', kEnd.dist === kEnd.maxDist && Math.abs(kBack.dist - w0.dist) < 1e-9, `${kEnd.regionJa} / ${kBack.regionJa}`);
    const speedBefore = await page.eval(`document.getElementById('speed').textContent`);
    await page.key('ArrowUp', 'ArrowUp', 38);
    await page.key('ArrowRight', 'ArrowRight', 39);
    check('arrow keys on the rail zoom without touching the time speed', (await page.zoom()).dist > kBack.dist && (await page.eval(`document.getElementById('speed').textContent`)) === speedBefore);
    const aboutFacts = await page.eval(`(() => { document.getElementById('about-toggle').click(); const t = document.getElementById('about').innerText; document.getElementById('about-close').click(); return t; })()`);
    check('legend explains observed samples, sketches and the horizon', /465 億光年/.test(aboutFacts) && /930 億光年/.test(aboutFacts) && /仮説/.test(aboutFacts) && /模式図/.test(aboutFacts)
      && /Hipparcos/.test(aboutFacts) && /2MRS/.test(aboutFacts) && /SDSS/.test(aboutFacts), aboutFacts.replace(/\s+/g, ' ').slice(-90));

    const problems = page.logs.filter((l) => /^(error|exception|warning)/.test(l));
    check('no console errors or warnings', problems.length === 0, problems.slice(0, 3).join(' | '));
    ws.close();
  } finally {
    chrome.kill();
    server.close();
    await sleep(300);
    fs.rmSync(profile, { recursive: true, force: true });
  }

  const failed = results.filter((r) => !r.ok);
  console.log(`\n${results.length - failed.length}/${results.length} checks passed. Screenshots: ${OUT}`);
  process.exit(failed.length ? 1 : 0);
}

if (require.main === module) main().catch((err) => { console.error(err); process.exit(1); });
else module.exports = { Page, serveStatic, getJson, sleep, ROOT };
