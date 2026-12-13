'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');

const catalog = require('../src/model/catalog.js');
const orbits = require('../src/model/orbits.js');
const frames = require('../src/model/frames.js');
const trails = require('../src/model/trails.js');
const scale = require('../src/view/scale.js');
const appearance = require('../src/view/appearance.js');
const mat4 = require('../src/view/mat4.js');
const { OrbitCamera, LIMITS } = require('../src/view/camera.js');

const YEAR = catalog.constants.DAYS_PER_YEAR;
const close = (actual, expected, tol, msg) =>
  assert.ok(Math.abs(actual - expected) <= tol, `${msg || 'value'}: ${actual} vs ${expected} (tol ${tol})`);

test('distance compression keeps direction and order, and clears the Sun', () => {
  const out = [0, 0, 0];
  scale.compressOrbit([3, 4, 12], out); // r = 13
  const r = Math.hypot(out[0], out[1], out[2]);
  close(r, scale.orbitRadiusUnits(13), 1e-12);
  close(out[0] / r, 3 / 13, 1e-12); close(out[2] / r, 12 / 13, 1e-12);
  assert.deepEqual(scale.compressOrbit([0, 0, 0], out), [0, 0, 0]);
  close(scale.orbitRadiusUnits(1), scale.EARTH_ORBIT_UNITS, 1e-12);

  let prev = scale.SUN_RADIUS_UNITS;
  for (const p of catalog.planets) {
    const el = p.motion.elements;
    const peri = scale.orbitRadiusUnits(el.a[0] * (1 - el.e[0]));
    const aph = scale.orbitRadiusUnits(el.a[0] * (1 + el.e[0]));
    assert.ok(peri > prev, `${p.id} perihelion ${peri} clears ${prev}`);
    prev = aph + scale.bodyRadiusUnits(p);
  }
  // Mercury at perihelion still clears the solar surface with room for its own disc.
  const m = catalog.planets[0].motion.elements;
  assert.ok(scale.orbitRadiusUnits(m.a[0] * (1 - m.e[0])) > scale.SUN_RADIUS_UNITS * 1.8);
});

test('body sizes keep the true ranking while staying small next to the Sun', () => {
  const r = Object.fromEntries(catalog.planets.map((p) => [p.id, scale.bodyRadiusUnits(p)]));
  assert.ok(r.jupiter > r.saturn && r.saturn > r.uranus && r.uranus > r.neptune);
  assert.ok(r.neptune > r.earth && r.earth > r.venus && r.venus > r.mars && r.mars > r.mercury);
  assert.ok(r.jupiter < 0.25 * scale.bodyRadiusUnits(catalog.sun));
});

test('display position: frames agree at the present and differ by the scaled drift in the past', () => {
  const tNow = 9838, tPast = tNow - 2 * YEAR;
  const h = orbits.positionOf(catalog.planets[4], tPast, [0, 0, 0]);
  const helio = scale.displayPosition(h, tPast, tNow, 0, [0, 0, 0]);
  const gal = scale.displayPosition(h, tPast, tNow, 1, [0, 0, 0]);
  assert.deepEqual(helio, scale.compressOrbit(h, [0, 0, 0]));

  // Same construction as the physical frame transform, with the drift scaled.
  const sunAu = frames.sunDisplacement(frames.FRAME.GALACTIC, tPast, tNow, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(gal[k] - helio[k], sunAu[k] * scale.DRIFT_UNITS_PER_AU, 1e-9, 'drift');
  close(Math.hypot(gal[0] - helio[0], gal[1] - helio[1], gal[2] - helio[2]),
    2 * YEAR * scale.driftUnitsPerDay(), 1e-9, 'two years of travel');

  const hNow = orbits.positionOf(catalog.planets[4], tNow, [0, 0, 0]);
  assert.deepEqual(scale.displayPosition(hNow, tNow, tNow, 1, [0, 0, 0]),
    scale.displayPosition(hNow, tNow, tNow, 0, [0, 0, 0]));

  // Halfway through the switch animation the offset is halved.
  const mid = scale.displayPosition(h, tPast, tNow, 0.5, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(mid[k], (gal[k] + helio[k]) / 2, 1e-9, 'blend');
});

test('legend numbers follow the scale constants', () => {
  const f = scale.legendFacts();
  assert.equal(f.distanceExponent, scale.DISTANCE_EXPONENT);
  assert.equal(f.driftCompression, scale.DRIFT_COMPRESSION);
  assert.equal(f.sunSpeedKmPerS, 200);
  close(scale.EARTH_ORBIT_UNITS / scale.DRIFT_UNITS_PER_AU, f.driftCompression, 1e-12);
  // True solar radius is 0.00465 au; drawn at 1 unit against a 4-unit Earth orbit.
  close(f.sunEnlargement, 54, 1);
});

test('trail windows: one closed revolution heliocentric, bounded history galactic', () => {
  const maxDays = scale.TRAIL.GALACTIC_MAX_YEARS * YEAR;
  const times = new Float64Array(scale.TRAIL.MAX_SAMPLES);
  for (const p of catalog.planets) {
    const period = orbits.siderealPeriodDays(p.motion.elements);
    close(scale.trailWindowDays(p, 0), period, 1e-9, `${p.id} heliocentric window`);
    const w = scale.trailWindowDays(p, 1);
    assert.ok(w <= maxDays + 1e-9 && w >= scale.TRAIL.GALACTIC_MIN_YEARS * YEAR - 1e-9, `${p.id} window ${w}`);
    for (const blend of [0, 0.5, 1]) {
      const n = trails.sampleTimes(9838.3, scale.trailWindowDays(p, blend), scale.trailStepDays(p),
        scale.TRAIL.MAX_SAMPLES, times);
      assert.ok(n <= scale.TRAIL.MAX_SAMPLES, `${p.id} samples ${n}`);
      assert.ok(n >= scale.TRAIL.SAMPLES_PER_ORBIT * 0.2, `${p.id} has a usable trail (${n})`);
    }
  }
  assert.equal(scale.trailWindowDays(catalog.sun, 0), 0);
  close(scale.trailWindowDays(catalog.sun, 1), maxDays, 1e-9);
});

test('trail opacity fades with age; the heliocentric tail stays visible', () => {
  for (const blend of [0, 1]) {
    let prev = Infinity;
    for (let a = 0; a <= 1.0001; a += 0.05) {
      const v = scale.trailAlpha(a, blend);
      assert.ok(v <= prev + 1e-12 && v >= 0 && v <= 1);
      prev = v;
    }
  }
  close(scale.trailAlpha(0, 1), 1, 1e-12);
  close(scale.trailAlpha(1, 1), 0, 1e-12);
  assert.ok(scale.trailAlpha(1, 0) > 0.1);
});

test('every planet has a complete appearance recipe', () => {
  for (const p of catalog.planets) {
    const look = appearance[p.id];
    assert.ok(look, p.id);
    assert.ok(Number.isInteger(look.kind) && look.kind >= 0 && look.kind <= 4);
    for (const key of ['colA', 'colB', 'colC', 'tint']) assert.equal(look[key].length, 3, `${p.id}.${key}`);
    assert.equal(look.atmo.length, 4);
  }
  assert.ok(appearance.saturn.ring.outer > appearance.saturn.ring.inner);
  assert.equal(catalog.planets.filter((p) => appearance[p.id].ring).length, 1);
});

test('projection: the orbit target lands on the lens shift; depth is the eye distance', () => {
  const cam = new OrbitCamera({ yaw: 0.7, pitch: 0.3, dist: 16 });
  const eye = cam.eye([0, 0, 0]);
  close(Math.hypot(eye[0], eye[1], eye[2]), 16, 1e-12);
  const view = mat4.create(), proj = mat4.create(), vp = mat4.create();
  mat4.lookAt(view, eye, [0, 0, 0], [0, 0, 1]);
  mat4.perspective(proj, 0.87, 390 / 844, 0.1, 3000, 0.08, 0.4);
  mat4.multiply(vp, proj, view);
  const c = mat4.transformPoint([0, 0, 0, 0], vp, [0, 0, 0]);
  close(c[0] / c[3], 0.08, 1e-5); close(c[1] / c[3], 0.4, 1e-5); close(c[3], 16, 1e-5);
  // +z (ecliptic north) points up on screen.
  const up = mat4.transformPoint([0, 0, 0, 0], vp, [0, 0, 1]);
  assert.ok(up[1] / up[3] > c[1] / c[3]);
});

test('camera: limits, cancellable tween, shortest-way yaw', () => {
  const cam = new OrbitCamera({ yaw: 0, pitch: 0, dist: 16 });
  cam.zoomBy(1e-6);
  assert.equal(cam.dist, LIMITS.minDist);
  cam.zoomBy(1e9);
  assert.equal(cam.dist, LIMITS.maxDist);
  cam.rotateBy(0, 1e6);
  assert.equal(cam.pitch, LIMITS.maxPitch);

  cam.set({ yaw: 0.1, pitch: 0, dist: 10 });
  cam.animateTo({ yaw: 2 * Math.PI - 0.1, pitch: 0.5, dist: 40 }, 2);
  cam.update(1);
  close(cam.yaw, 0, 1e-9, 'halfway, across zero');
  close(cam.dist, 20, 1e-9, 'log-space midpoint');
  cam.update(5);
  close(cam.pitch, 0.5, 1e-12); close(cam.dist, 40, 1e-9);
  assert.equal(cam.tween, null);

  cam.animateTo({ yaw: 1, pitch: 0, dist: 10 }, 2);
  cam.rotateBy(10, 0);
  assert.equal(cam.tween, null, 'user input cancels the tween');
});
