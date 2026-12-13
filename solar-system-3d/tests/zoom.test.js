'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');

const atlas = require('../src/model/atlas.js');
const scale = require('../src/view/scale.js');
const zoom = require('../src/view/zoom.js');
const mat4 = require('../src/view/mat4.js');
const { OrbitCamera, LIMITS } = require('../src/view/camera.js');

const FOV_Y = (50 * Math.PI) / 180;
const VIEWPORTS = [[320, 568], [360, 800], [390, 844], [768, 1024], [1440, 900], [2560, 1080]];
const close = (actual, expected, tol, msg) =>
  assert.ok(Math.abs(actual - expected) <= tol, `${msg || 'value'}: ${actual} vs ${expected} (tol ${tol})`);

test('radial map: the compressed close-up runs into the linear far field without a step or kink', () => {
  const r0 = zoom.LINEAR_FROM_AU;
  assert.ok(r0 > 31 && r0 < 120, `hand-over beyond Neptune, near the heliopause (${r0})`);
  // Inside: exactly the existing planet map.
  for (const r of [0.39, 1, 5.2, 30.1]) assert.equal(zoom.radiusUnits(r), scale.orbitRadiusUnits(r));
  // Value and slope both continue across the hand-over.
  const h = 1e-4;
  close(zoom.radiusUnits(r0 + h), zoom.radiusUnits(r0 - h), 1e-3, 'value');
  const slopeIn = (zoom.radiusUnits(r0) - zoom.radiusUnits(r0 - h)) / h;
  const slopeOut = (zoom.radiusUnits(r0 + h) - zoom.radiusUnits(r0)) / h;
  close(slopeIn, slopeOut, 1e-5, 'slope');
  close(slopeOut, zoom.FAR_UNITS_PER_AU, 1e-9, 'far-field scale');
  assert.equal(zoom.FAR_UNITS_PER_AU, scale.DRIFT_UNITS_PER_AU, 'same scale as the Sun\'s travel');

  // Strictly increasing, and the inverse returns the input over 15 decades.
  let prev = -1;
  for (let e = -1; e <= 15.5; e += 0.25) {
    const au = Math.pow(10, e);
    const u = zoom.radiusUnits(au);
    assert.ok(u > prev, `monotonic at ${au} au`);
    prev = u;
    close(zoom.radiusAu(u) / au, 1, 1e-9, `inverse at 1e${e} au`);
  }
  // Far out, proportions are true: twice as far is drawn twice as far (to 0.1 % beyond a light-year).
  const ly = atlas.AU_PER_LY;
  close(zoom.radiusUnits(8.6 * ly) / zoom.radiusUnits(4.3 * ly), 2, 2e-3);
  close(zoom.radiusUnits(46.5e9 * ly) / zoom.HORIZON_UNITS, 1, 1e-9);

  const out = zoom.displayFromAu([3000, 4000, 12000], [0, 0, 0]); // r = 13000 au
  close(Math.hypot(out[0], out[1], out[2]), zoom.radiusUnits(13000), 1e-6);
  close(out[0] / out[2], 3 / 12, 1e-12, 'direction kept');
  assert.deepEqual(zoom.displayFromAu([0, 0, 0], [1, 1, 1]), [0, 0, 0]);
});

test('log zoom: fraction and distance invert each other and stay inside the limits', () => {
  const min = LIMITS.minDist, max = zoom.maxDistance(FOV_Y, 390 / 844);
  assert.equal(zoom.fractionFromDist(min, min, max), 0);
  assert.equal(zoom.fractionFromDist(max, min, max), 1);
  assert.equal(zoom.fractionFromDist(max * 10, min, max), 1);
  assert.equal(zoom.distFromFraction(-1, min, max), min);
  close(zoom.distFromFraction(1, min, max) / max, 1, 1e-12);
  let prev = 0;
  for (let t = 0; t <= 1.0001; t += 0.01) {
    const d = zoom.distFromFraction(t, min, max);
    assert.ok(d > prev, 'monotonic');
    prev = d;
    close(zoom.fractionFromDist(d, min, max), Math.min(1, t), 1e-12, 'round trip');
  }
  // Equal steps of the control multiply the distance by the same factor: a log scale.
  const a = zoom.distFromFraction(0.2, min, max), b = zoom.distFromFraction(0.3, min, max);
  const c = zoom.distFromFraction(0.7, min, max), d = zoom.distFromFraction(0.8, min, max);
  close(b / a, d / c, 1e-9 * (b / a));
});

test('camera: wheel-style zoom is reversible and the app-wide limit reaches the full sphere', () => {
  const cam = new OrbitCamera({ yaw: 0.4, pitch: 0.2, dist: 16 });
  const max = zoom.maxDistance(FOV_Y, 390 / 844);
  cam.setLimits({ maxDist: max });
  const steps = 260;
  for (let i = 0; i < steps; i++) cam.zoomBy(1.2);
  assert.equal(cam.dist, max, 'zooming out stops at the observable sphere');
  cam.set({ yaw: 0.4, pitch: 0.2, dist: 16 });
  for (let i = 0; i < 100; i++) cam.zoomBy(1.2);
  assert.ok(cam.dist > 1e8 && cam.dist < max);
  for (let i = 0; i < 100; i++) cam.zoomBy(1 / 1.2);
  close(cam.dist / 16, 1, 1e-9, 'same number of steps back returns to the start');
  assert.equal(cam.yaw, 0.4); assert.equal(cam.pitch, 0.2);
  for (let i = 0; i < 400; i++) cam.zoomBy(1 / 1.2);
  assert.equal(cam.dist, LIMITS.minDist);

  // A tween to a stop moves evenly in log distance and keeps the direction of view.
  cam.set({ yaw: 0.4, pitch: 0.2, dist: 100 });
  cam.animateTo({ yaw: 0.4, pitch: 0.2, dist: 1e10 }, 2);
  cam.update(1);
  close(Math.log10(cam.dist), 6, 1e-9);
  assert.equal(cam.yaw, 0.4);
  cam.animateTo({ yaw: 0, pitch: 0, dist: max * 50 }, 1);
  cam.update(2);
  assert.equal(cam.dist, max, 'tween targets are clamped');
  cam.setLimits({ maxDist: max / 2 });
  assert.equal(cam.dist, max / 2, 'a smaller viewport limit pulls the camera in');
  cam.setDist(1);
  assert.equal(cam.dist, LIMITS.minDist);
});

test('final framing: the whole observable sphere fits every viewport, with room to spare', () => {
  for (const [w, h] of VIEWPORTS) {
    const aspect = w / h;
    const max = zoom.maxDistance(FOV_Y, aspect);
    const o = zoom.sphereOutlineNdc(zoom.HORIZON_UNITS, max, FOV_Y, aspect);
    const widest = Math.max(o.x, o.y);
    close(widest, zoom.HORIZON_FILL, 1e-9, `${w}x${h} outline fills the planned share`);
    assert.ok(o.x < 0.9 && o.y < 0.9, `${w}x${h} outline inside the screen (${o.x.toFixed(3)}, ${o.y.toFixed(3)})`);
    // Circle on screen: equal pixel radii horizontally and vertically.
    close(o.x * w, o.y * h, 1e-6 * w, `${w}x${h} round`);

    // Independent check: project points of the sphere's outline through the layer matrix.
    const eyeN = [Math.cos(0.3) * Math.cos(1.1), Math.cos(0.3) * Math.sin(1.1), Math.sin(0.3)];
    const m = zoom.layerMatrix(new Float64Array(16), eyeN, FOV_Y, aspect, 0, 0, zoom.HORIZON_UNITS / max);
    let far = 0;
    const p = [0, 0, 0], q = [0, 0, 0];
    for (let i = 0; i < 4000; i++) { // unit sphere, quasi-uniform
      const z = 1 - (2 * (i + 0.5)) / 4000, th = i * 2.399963, s = Math.sqrt(1 - z * z);
      p[0] = s * Math.cos(th); p[1] = s * Math.sin(th); p[2] = z;
      zoom.projectPoint(q, m, p);
      assert.ok(q[2] > 0, 'in front of the camera');
      far = Math.max(far, Math.abs(q[0]), Math.abs(q[1]));
    }
    assert.ok(far <= widest + 1e-9 && far > widest * 0.97, `${w}x${h} sphere points stay inside the outline (${far})`);
  }
  assert.equal(zoom.sphereOutlineNdc(zoom.HORIZON_UNITS, zoom.HORIZON_UNITS * 0.5, FOV_Y, 1), null, 'no outline from inside');
  close(zoom.fitDistance(10, FOV_Y, 1, 0.5) / zoom.fitDistance(1, FOV_Y, 1, 0.5), 10, 1e-9);
});

test('layer matrix agrees with the close-up camera, and stays well-conditioned at every scale', () => {
  const cam = new OrbitCamera({ yaw: 2.2, pitch: 0.21, dist: 16 });
  for (const [aspect, shiftX, shiftY] of [[390 / 844, 0.08, 0.4], [1.6, 0.2, 0.3], [1, 0, 0]]) {
    const eye = cam.eye([0, 0, 0]);
    const view = mat4.create(), proj = mat4.create(), vp = mat4.create();
    mat4.lookAt(view, eye, [0, 0, 0], [0, 0, 1]);
    mat4.perspective(proj, FOV_Y, aspect, 0.1, 3000, shiftX, shiftY);
    mat4.multiply(vp, proj, view);
    const eyeN = eye.map((v) => v / cam.dist);
    const m = zoom.layerMatrix(new Float64Array(16), eyeN, FOV_Y, aspect, shiftX, shiftY, 1 / cam.dist);
    for (const p of [[0, 0, 0], [4, 0, 0], [-3, 7, 2], [10, -20, 5], [0, 0, 9]]) {
      const c = mat4.transformPoint([0, 0, 0, 0], vp, p);
      const q = zoom.projectPoint([0, 0, 0], m, p);
      close(q[0], c[0] / c[3], 2e-5, 'ndc x'); close(q[1], c[1] / c[3], 2e-5, 'ndc y');
      close(q[2] * cam.dist, c[3], 2e-4, 'depth');
    }
  }
  // The Sun stays put (at the lens shift, depth 1) at any distance; matrix entries stay O(1)
  // for a layer whose size matches the view, i.e. float32 on the GPU has full precision to spare.
  const eyeN = [0.6, 0.64, 0.48];
  for (let e = 1; e <= 15.5; e += 0.5) {
    const dist = Math.pow(10, e);
    const unit = dist; // a layer drawn in units of the current camera distance
    const m = zoom.layerMatrix(new Float64Array(16), eyeN, FOV_Y, 0.46, 0.05, -0.1, unit / dist);
    const sun = zoom.projectPoint([0, 0, 0], m, [0, 0, 0]);
    close(sun[0], 0.05, 1e-15); close(sun[1], -0.1, 1e-15); close(sun[2], 1, 1e-15);
    for (const v of m) assert.ok(Number.isFinite(v) && Math.abs(v) < 8, `entry ${v} at 1e${e}`);
    const f32 = new Float32Array(m);
    const a = zoom.projectPoint([0, 0, 0], m, [0.31, -0.22, 0.4]);
    const b = zoom.projectPoint([0, 0, 0], f32, [0.31, -0.22, 0.4]);
    close(a[0], b[0], 1e-6, 'float32 copy'); close(a[1], b[1], 1e-6, 'float32 copy');
  }
});

test('layers cross-fade smoothly: no blank span and no sudden change anywhere on the way', () => {
  const extents = [{ starsLy: atlas.survey().stars.quantile(0.9) }, { starsLy: 0 }, { starsLy: 40 }, { starsLy: 5000 }];
  const min = Math.log10(LIMITS.minDist), max = Math.log10(zoom.maxDistance(FOV_Y, 320 / 568));
  const step = 0.02; // 4.7 % in distance
  for (const extent of extents) {
    let prev = null;
    for (let x = min; x <= max; x += step) {
      const op = zoom.layerOpacities(Math.pow(10, x), extent);
      for (const [id, v] of Object.entries(op)) {
        assert.ok(v >= 0 && v <= 1, `${id} in range at ${x}`);
        if (prev) assert.ok(Math.abs(v - prev[id]) < 0.09, `${id} jumps at log ${x.toFixed(2)}: ${prev[id]} -> ${v}`);
      }
      const shown = zoom.CONTENT_LAYERS.reduce((s, id) => Math.max(s, op[id]), 0);
      assert.ok(shown > 0.6, `something is on screen at log ${x.toFixed(2)} (max ${shown})`);
      prev = op;
    }
  }
  const at = (d) => zoom.layerOpacities(d, extents[0]);
  // Both ends: the close-up is untouched, the overview holds the survey layers and the horizon.
  const home = at(16);
  assert.equal(home.solar, 1); assert.equal(home.solarShift, 1); assert.equal(home.sky, 1);
  for (const id of ['kuiper', 'oort', 'stars', 'local0', 'local1', 'milkyWay', 'galaxies', 'quasars', 'haze', 'horizon', 'sunMarker']) {
    assert.equal(home[id], 0, `${id} is not drawn in the close-up`);
  }
  const end = at(zoom.maxDistance(FOV_Y, 390 / 844));
  assert.equal(end.solar, 0); assert.equal(end.sky, 0); assert.equal(end.solarShift, 0); assert.equal(end.galaxyRecenter, 0);
  assert.equal(end.galaxies, 1); assert.equal(end.quasars, 1); assert.equal(end.horizon, 1); assert.equal(end.sunMarker, 1);
  // The decorative sky is gone before the measured stars are the main content.
  assert.ok(at(1e5).sky < 0.02 && at(1e5).stars === 1);
  // The same distance always gives the same picture: zooming back retraces the fades.
  assert.deepEqual(at(3.3e7), at(3.3e7));
});

test('regions and rail stops are ordered and end at the two extremes', () => {
  let prev = 0;
  for (const r of zoom.REGIONS) {
    assert.ok(r.untilUnits > prev, r.id);
    prev = r.untilUnits;
    assert.ok(/[぀-ヿ一-鿿]/.test(r.nameJa), `${r.id} has a Japanese name`);
  }
  assert.equal(zoom.regionAt(3).id, 'solar');
  assert.equal(zoom.regionAt(zoom.radiusUnits(50000)).id, 'oort');
  assert.equal(zoom.regionAt(30 * zoom.UNITS_PER_LY).id, 'stars');
  assert.equal(zoom.regionAt(40000 * zoom.UNITS_PER_LY).id, 'milkyway');
  assert.equal(zoom.regionAt(2e6 * zoom.UNITS_PER_LY).id, 'localgroup');
  assert.equal(zoom.regionAt(3e8 * zoom.UNITS_PER_LY).id, 'galaxies');
  assert.equal(zoom.regionAt(zoom.HORIZON_UNITS).id, 'universe');
  // Honest wording where a layer is not observed.
  const note = (id) => zoom.REGIONS.find((r) => r.id === id).note;
  assert.match(zoom.REGIONS.find((r) => r.id === 'oort').nameJa, /仮説/);
  assert.match(note('oort'), /観測されていない/); assert.match(note('milkyway'), /模式/);
  assert.match(note('universe'), /地球から観測できる範囲の上限/); assert.match(note('universe'), /模式/);

  for (const [w, h] of VIEWPORTS) {
    const max = zoom.maxDistance(FOV_Y, w / h);
    for (const home of [12.5, 16, 110]) {
      const stops = zoom.milestones(FOV_Y, w / h, home, max);
      assert.equal(stops[0].id, 'solar'); assert.equal(stops[0].dist, home);
      assert.equal(stops[stops.length - 1].id, 'universe'); assert.equal(stops[stops.length - 1].dist, max);
      for (let i = 1; i < stops.length; i++) assert.ok(stops[i].dist > stops[i - 1].dist * 1.5, `${w}x${h} ${stops[i].id} after ${stops[i - 1].id}`);
      assert.ok(stops.length >= 7 && stops.length <= 9, 'a short rail');
      // Each stop shows the region it is named after.
      for (const s of stops.slice(1)) {
        assert.equal(zoom.regionAt(zoom.viewHalfUnits(s.dist, FOV_Y, w / h)).id, s.id, `${w}x${h} stop ${s.id}`);
      }
    }
  }
});

test('scale readout: round Japanese units, a ruler only where proportions are true', () => {
  const ly = atlas.AU_PER_LY;
  assert.equal(zoom.formatLengthJa(30), '30 au');
  assert.equal(zoom.formatLengthJa(4.2465 * ly), '4.2 光年');
  assert.equal(zoom.formatLengthJa(26000 * ly), '2.6 万光年');
  assert.equal(zoom.formatLengthJa(2.5e6 * ly), '250 万光年');
  assert.equal(zoom.formatLengthJa(46.5e9 * ly, 3), '465 億光年');
  assert.equal(zoom.formatLengthJa(93e9 * ly, 3), '930 億光年');
  const facts = zoom.legendFacts();
  assert.equal(facts.horizonRadiusJa, '465 億光年'); assert.equal(facts.horizonDiameterJa, '930 億光年');
  assert.equal(facts.sunGalactocentricJa, '2.6 万光年'); assert.equal(facts.diskDiameterJa, '10 万光年');
  assert.equal(facts.starCount, atlas.survey().stars.count.toLocaleString('en-US'), 'counts come from the data');

  for (let i = 1; i < zoom.BAR_STEPS.length; i++) {
    const ratio = zoom.BAR_STEPS[i].au / zoom.BAR_STEPS[i - 1].au;
    assert.ok(ratio > 1.2 && ratio <= 2.6, `ruler steps are close together (${zoom.BAR_STEPS[i].labelJa}: x${ratio.toFixed(2)})`);
  }
  assert.equal(zoom.scaleReadout(10, 30, 100).kind, 'note', 'close-up: no single length applies');
  const range = zoom.scaleReadout(300, 1, 100);
  assert.equal(range.kind, 'range'); assert.match(range.labelJa, /au（距離は圧縮表示）/);

  // Sweep every zoom level: the ruler always fits, never collapses, and names a round length.
  const aspect = 390 / 844, viewH = 844, maxBar = 100;
  const seen = new Set();
  for (let x = 2; x <= Math.log10(zoom.maxDistance(FOV_Y, aspect)); x += 0.01) {
    const dist = Math.pow(10, x);
    const half = zoom.viewHalfUnits(dist, FOV_Y, aspect);
    const r = zoom.scaleReadout(half, (viewH / 2) / Math.tan(FOV_Y / 2) / dist, maxBar);
    if (r.kind !== 'bar') { assert.ok(half < zoom.BAR_MIN_VIEW_UNITS); continue; }
    assert.ok(r.px <= maxBar + 1e-9 && r.px >= maxBar / 2.6, `ruler ${r.labelJa} is ${r.px.toFixed(1)} px at log ${x.toFixed(2)}`);
    assert.match(r.labelJa, /^[\d.,]+( au|光年|万光年|億光年)$/);
    seen.add(r.labelJa);
  }
  for (const label of ['1,000 au', '1光年', '100光年', '1万光年', '100万光年', '1億光年', '100億光年']) assert.ok(seen.has(label), label);
  // The ruler measures what it says: its pixel length matches the projected far-field scale.
  const dist = 1e10, pxPerUnit = (viewH / 2) / Math.tan(FOV_Y / 2) / dist;
  const r = zoom.scaleReadout(zoom.viewHalfUnits(dist, FOV_Y, aspect), pxPerUnit, maxBar);
  const step = zoom.BAR_STEPS.find((s) => s.labelJa === r.labelJa);
  close(r.px, (step.au / ly) * zoom.UNITS_PER_LY * pxPerUnit, 1e-9);
});
