'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');

const catalog = require('../src/model/catalog.js');
const orbits = require('../src/model/orbits.js');
const frames = require('../src/model/frames.js');
const { SimClock, daysFromDate, dateFromDays } = require('../src/model/clock.js');
const trails = require('../src/model/trails.js');

const { FRAME } = frames;
const YEAR = catalog.constants.DAYS_PER_YEAR;
const byId = (id) => catalog.planets.find((p) => p.id === id);
const elementsOf = (id) => byId(id).motion.elements;
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const close = (actual, expected, tol, msg) =>
  assert.ok(Math.abs(actual - expected) <= tol, `${msg || 'value'}: ${actual} vs ${expected} (tol ${tol})`);

test('catalog lists the eight planets in order with Japanese names', () => {
  assert.deepEqual(catalog.planets.map((p) => p.id),
    ['mercury', 'venus', 'earth', 'mars', 'jupiter', 'saturn', 'uranus', 'neptune']);
  assert.deepEqual(catalog.planets.map((p) => p.nameJa),
    ['水星', '金星', '地球', '火星', '木星', '土星', '天王星', '海王星']);
});

test('sidereal periods match the textbook values', () => {
  const expectedYears = {
    mercury: 0.2408, venus: 0.6152, earth: 1.0000, mars: 1.8808,
    jupiter: 11.862, saturn: 29.457, uranus: 84.02, neptune: 164.79,
  };
  for (const p of catalog.planets) {
    const years = orbits.siderealPeriodDays(p.motion.elements) / YEAR;
    close(years / expectedYears[p.id], 1, 2e-3, `${p.id} period [yr]`);
  }
});

test('periods and semi-major axes obey Kepler\'s third law', () => {
  for (const p of catalog.planets) {
    const years = orbits.siderealPeriodDays(p.motion.elements) / YEAR;
    const a = p.motion.elements.a[0];
    close((years * years) / (a * a * a), 1, 4e-3, `${p.id} T^2/a^3`);
  }
});

test('Kepler solver satisfies its equation for all eccentricities in use', () => {
  for (const e of [0, 0.0068, 0.0934, 0.2056, 0.6]) {
    for (let M = -Math.PI; M <= Math.PI; M += 0.37) {
      const E = orbits.solveKepler(M, e);
      close(E - e * Math.sin(E), M, 1e-10, `e=${e} M=${M}`);
    }
  }
});

test('heliocentric positions at J2000 agree with published values', () => {
  const p = [0, 0, 0];
  // Earth: three days before perihelion, heliocentric longitude ~100.4 deg.
  let s = frames.cartesianToSpherical(orbits.heliocentricPosition(elementsOf('earth'), 0, p));
  close(s.r, 0.9833, 2e-3, 'Earth distance');
  close(s.lonDeg, 100.4, 0.3, 'Earth longitude');
  close(s.latDeg, 0, 0.01, 'Earth latitude');
  s = frames.cartesianToSpherical(orbits.heliocentricPosition(elementsOf('jupiter'), 0, p));
  close(s.r, 4.965, 0.01, 'Jupiter distance');
  close(s.lonDeg, 36.3, 0.3, 'Jupiter longitude');
  s = frames.cartesianToSpherical(orbits.heliocentricPosition(elementsOf('mars'), 0, p));
  close(s.r, 1.391, 0.005, 'Mars distance');
  close(s.lonDeg, 359.45, 0.3, 'Mars longitude');
});

test('distance stays between perihelion and aphelion; inclination bounds latitude', () => {
  const p = [0, 0, 0];
  for (const body of catalog.planets) {
    const el = body.motion.elements;
    const period = orbits.siderealPeriodDays(el);
    const a = el.a[0], e = el.e[0];
    let rMin = Infinity, rMax = 0, latMax = 0;
    for (let i = 0; i < 400; i++) {
      const s = frames.cartesianToSpherical(orbits.heliocentricPosition(el, (i / 400) * period, p));
      rMin = Math.min(rMin, s.r); rMax = Math.max(rMax, s.r); latMax = Math.max(latMax, Math.abs(s.latDeg));
    }
    close(rMin / (a * (1 - e)), 1, 2e-3, `${body.id} perihelion`);
    close(rMax / (a * (1 + e)), 1, 2e-3, `${body.id} aphelion`);
    assert.ok(latMax <= Math.abs(el.I[0]) + 0.01, `${body.id} latitude ${latMax}`);
  }
});

test('orbits close in the heliocentric frame after one sidereal period', () => {
  const t0 = daysFromDate(new Date(Date.UTC(2026, 11, 8)));
  const a = [0, 0, 0], b = [0, 0, 0];
  for (const body of catalog.planets) {
    const el = body.motion.elements;
    const period = orbits.siderealPeriodDays(el);
    orbits.heliocentricPosition(el, t0, a);
    orbits.heliocentricPosition(el, t0 + period, b);
    assert.ok(dist(a, b) / el.a[0] < 0.01, `${body.id} gap ${dist(a, b) / el.a[0]}`);
    orbits.heliocentricPosition(el, t0 + period / 2, b);
    assert.ok(dist(a, b) / el.a[0] > 1.5, `${body.id} is on the far side at half a period`);
  }
});

test('galactic and equatorial rotations are orthonormal and hit known directions', () => {
  const ex = frames.galacticToEcliptic([1, 0, 0], [0, 0, 0]);
  const ey = frames.galacticToEcliptic([0, 1, 0], [0, 0, 0]);
  const ez = frames.galacticToEcliptic([0, 0, 1], [0, 0, 0]);
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  for (const v of [ex, ey, ez]) close(dot(v, v), 1, 1e-8, 'unit length');
  close(dot(ex, ey), 0, 1e-8); close(dot(ey, ez), 0, 1e-8); close(dot(ez, ex), 0, 1e-8);

  // Galactic centre (Sgr A*): RA 266.4 deg, Dec -28.9 deg.
  const gc = frames.cartesianToSpherical(frames.galacticToEquatorial([1, 0, 0], [0, 0, 0]));
  close(gc.lonDeg, 266.40, 0.05, 'GC right ascension');
  close(gc.latDeg, -28.94, 0.05, 'GC declination');
  // North galactic pole in ecliptic coordinates: latitude ~29.8 deg, so the
  // ecliptic is tilted ~60 deg against the galactic plane.
  close(frames.cartesianToSpherical(ez).latDeg, 29.81, 0.05, 'NGP ecliptic latitude');
  // The north celestial pole sits 23.44 deg from the ecliptic pole.
  close(frames.cartesianToSpherical(frames.eclipticFromRaDec(0, 90, [0, 0, 0])).latDeg, 90 - 23.4393, 1e-3);
});

test('solar velocity: 200 km/s towards galactic rotation, steeply out of the ecliptic', () => {
  const v = frames.sunVelocity();
  const s = frames.cartesianToSpherical(v);
  const kmPerS = (s.r * catalog.constants.AU_KM) / catalog.constants.SECONDS_PER_DAY;
  close(kmPerS, 200, 1e-6, 'speed'); // the rotation matrix is published to 10 digits
  close(s.r * YEAR, 42.19, 0.01, 'au per year');
  close(s.lonDeg, 347.3, 0.3, 'ecliptic longitude');
  close(s.latDeg, 59.6, 0.3, 'ecliptic latitude');
});

test('frame transforms: Sun displacement, relative positions and round trip', () => {
  const tRef = 9800, t = 9800 - 400;
  const h = orbits.heliocentricPosition(elementsOf('saturn'), t, [0, 0, 0]);
  const v = frames.sunVelocity();

  // Heliocentric frame: identity, whatever the epochs.
  assert.deepEqual(frames.toFrame(FRAME.HELIOCENTRIC, h, t, tRef, [0, 0, 0]), h);

  // Galactic frame: the Sun was v * 400 days behind its present position.
  const sunThen = frames.toFrame(FRAME.GALACTIC, [0, 0, 0], t, tRef, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(sunThen[k], -400 * v[k], 1e-12, 'sun displacement');
  assert.deepEqual(frames.toFrame(FRAME.GALACTIC, [0, 0, 0], tRef, tRef, [0, 0, 0]), [0, 0, 0]);

  // Planet minus Sun is frame independent (Galilean shift only).
  const planetThen = frames.toFrame(FRAME.GALACTIC, h, t, tRef, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(planetThen[k] - sunThen[k], h[k], 1e-12, 'relative position');

  // Changing the reference epoch shifts everything by the same vector.
  const other = frames.toFrame(FRAME.GALACTIC, h, t, tRef + 50, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(planetThen[k] - other[k], 50 * v[k], 1e-12, 'epoch shift');

  // Round trip.
  for (const f of [FRAME.HELIOCENTRIC, FRAME.GALACTIC]) {
    const back = frames.fromFrame(f, frames.toFrame(f, h, t, tRef, [0, 0, 0]), t, tRef, [0, 0, 0]);
    for (let k = 0; k < 3; k++) close(back[k], h[k], 1e-12, 'round trip');
  }
  assert.throws(() => frames.toFrame('nope', h, t, tRef, [0, 0, 0]));
});

test('in-place transforms are safe (out may alias the input)', () => {
  const h = [1, 2, 3];
  const expected = frames.toFrame(FRAME.GALACTIC, [1, 2, 3], 10, 0, [0, 0, 0]);
  frames.toFrame(FRAME.GALACTIC, h, 10, 0, h);
  assert.deepEqual(h, expected);
  const g = [0.3, -0.2, 0.9];
  const e = frames.galacticToEcliptic([0.3, -0.2, 0.9], [0, 0, 0]);
  frames.galacticToEcliptic(g, g);
  assert.deepEqual(g, e);
});

test('clock: simulated time is independent of the frame rate', () => {
  const run = (fps, seconds) => {
    const c = new SimClock({ tDays: 100, daysPerSecond: 30 });
    for (let i = 0; i < fps * seconds; i++) c.advance(1 / fps);
    return c.tDays;
  };
  close(run(144, 5), 250, 1e-9, '144 fps');
  close(run(60, 5), 250, 1e-9, '60 fps');
  close(run(12, 5), 250, 1e-9, '12 fps');
});

test('clock: pause holds time, speed changes do not jump, dates round-trip', () => {
  const c = new SimClock({ tDays: 0, daysPerSecond: 30 });
  c.advance(1);
  c.setPaused(true);
  assert.equal(c.advance(10), 0);
  assert.equal(c.tDays, 30);
  c.setSpeed(365.25);
  assert.equal(c.tDays, 30);
  c.setPaused(false);
  c.advance(1);
  close(c.tDays, 395.25, 1e-9);
  assert.equal(c.advance(-1), 0);

  assert.equal(daysFromDate(new Date(Date.UTC(2000, 0, 1, 12))), 0);
  const d = new Date(Date.UTC(2026, 11, 8, 3, 30));
  assert.equal(dateFromDays(daysFromDate(d)).getTime(), d.getTime());
});

test('trail sampling: bounded, ordered, ends pinned, interior on a stable grid', () => {
  const out = new Float64Array(64);
  const n = trails.sampleTimes(1003.7, 100, 4, 64, out);
  assert.ok(n <= 64 && n >= 2);
  assert.equal(out[0], 903.7);
  assert.equal(out[n - 1], 1003.7);
  for (let i = 1; i < n; i++) assert.ok(out[i] > out[i - 1], 'strictly increasing');
  for (let i = 1; i < n - 1; i++) assert.equal(out[i] % 4, 0, 'on grid');

  // Advancing time keeps the shared grid points fixed.
  const later = new Float64Array(64);
  const m = trails.sampleTimes(1009.1, 100, 4, 64, later);
  const interior = new Set(Array.from(out.subarray(1, n - 1)));
  const kept = Array.from(later.subarray(1, m - 1)).filter((t) => interior.has(t));
  assert.ok(kept.length >= n - 5, 'grid points persist');

  // A window far larger than the budget is thinned, never overflows.
  const small = new Float64Array(16);
  const k = trails.sampleTimes(5000, 4000, 1, 16, small);
  assert.ok(k <= 16, `count ${k}`);
  assert.equal(small[0], 1000);
  assert.equal(small[k - 1], 5000);

  // Zero window degenerates to the present.
  assert.equal(trails.sampleTimes(10, 0, 1, 16, small), 2);
  assert.equal(small[0], 10);
});

test('trail history: closed loop heliocentric, drifting helix galactic', () => {
  const tNow = daysFromDate(new Date(Date.UTC(2026, 11, 8)));
  const earth = byId('earth');
  const period = orbits.siderealPeriodDays(earth.motion.elements);
  const step = period / 96;

  const helio = trails.trailInFrame(earth, FRAME.HELIOCENTRIC, tNow, period, step, 400);
  const first = helio.positions.subarray(0, 3), last = helio.positions.subarray((helio.count - 1) * 3);
  assert.ok(dist(first, last) < 0.01, 'loop closes after one period');

  const gal = trails.trailInFrame(earth, FRAME.GALACTIC, tNow, period, step, 400);
  assert.equal(gal.count, helio.count);
  // Present position is identical in both frames (the camera rides with the Sun).
  for (let k = 0; k < 3; k++) close(gal.positions[(gal.count - 1) * 3 + k], last[k], 1e-12);
  // One year ago the same point lies a year of solar travel behind.
  const v = frames.sunVelocity();
  const back = [gal.positions[0] - first[0], gal.positions[1] - first[1], gal.positions[2] - first[2]];
  for (let k = 0; k < 3; k++) close(back[k], -v[k] * period, 1e-9, 'drift over one period');
  close(Math.hypot(back[0], back[1], back[2]), 42.19, 0.02, 'au travelled in a year');

  // The Sun's own trail is a straight line in the galactic frame and a point otherwise.
  const sunGal = trails.trailInFrame(catalog.sun, FRAME.GALACTIC, tNow, 1000, 100, 50);
  close(dist(sunGal.positions.subarray(0, 3), [0, 0, 0]), 1000 * Math.hypot(v[0], v[1], v[2]), 1e-9);
  const sunHelio = trails.trailInFrame(catalog.sun, FRAME.HELIOCENTRIC, tNow, 1000, 100, 50);
  assert.ok(sunHelio.positions.every((x) => x === 0));
});
