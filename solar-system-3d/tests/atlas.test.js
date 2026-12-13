'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');

const frames = require('../src/model/frames.js');
const atlas = require('../src/model/atlas.js');
const samples = require('../src/model/survey-samples.js');

const DEG = Math.PI / 180;
const close = (actual, expected, tol, msg) =>
  assert.ok(Math.abs(actual - expected) <= tol, `${msg || 'value'}: ${actual} vs ${expected} (tol ${tol})`);
const norm = (v) => Math.hypot(v[0], v[1], v[2]);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const angleDeg = (a, b) => Math.acos(Math.min(1, Math.max(-1, dot(a, b) / (norm(a) * norm(b))))) / DEG;

test('reference lengths: light-year, galactic offset of the Sun, disc and horizon', () => {
  close(atlas.AU_PER_LY, 63241.077, 0.001, 'au per light-year');
  assert.equal(atlas.SUN_GALACTOCENTRIC_LY, 26000);
  assert.equal(2 * atlas.MILKY_WAY_DISK_RADIUS_LY, 100000);
  assert.equal(atlas.HORIZON_RADIUS_LY, 46.5e9);
  assert.equal(2 * atlas.HORIZON_RADIUS_LY, 93e9);
});

test('galactic axes are orthonormal, right-handed and tilted against the ecliptic as observed', () => {
  const b = atlas.galacticBasis();
  for (const k of ['x', 'y', 'z']) close(norm(b[k]), 1, 1e-9, k);
  close(dot(b.x, b.y), 0, 1e-9); close(dot(b.y, b.z), 0, 1e-9); close(dot(b.x, b.z), 0, 1e-9);
  const cross = [b.x[1] * b.y[2] - b.x[2] * b.y[1], b.x[2] * b.y[0] - b.x[0] * b.y[2], b.x[0] * b.y[1] - b.x[1] * b.y[0]];
  for (let k = 0; k < 3; k++) close(cross[k], b.z[k], 1e-9, 'x cross y = z');
  // The galactic plane is inclined about 60.2 deg to the ecliptic.
  close(angleDeg(b.z, [0, 0, 1]), 60.19, 0.05, 'inclination');

  const v = [3.5, -1.25, 0.75];
  const back = atlas.toGalactic(atlas.fromGalactic(v[0], v[1], v[2], [0, 0, 0]), [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(back[k], v[k], 1e-8, 'round trip'); // the published matrix has 10 digits
});

test('the galactic centre sits 26,000 ly away, where Sagittarius A* is observed', () => {
  const gc = atlas.galacticCenterLy([0, 0, 0]);
  close(norm(gc), 26000, 1e-4);
  // Sgr A* (ICRS 17h45m40.04s, -29d00'28.1") lies 0.07 deg from l = 0, b = 0.
  const sgrA = atlas.positionFromRaDec(266.41683, -29.00781, 26000, [0, 0, 0]);
  assert.ok(angleDeg(gc, sgrA) < 0.1, `offset ${angleDeg(gc, sgrA)} deg`);
  // The Sun travels at right angles to that direction (galactic rotation).
  close(angleDeg(gc, frames.sunVelocity()), 90, 1e-6);
});

test('survey rows keep their catalogue direction and distance; bad rows are dropped, not moved', () => {
  const p = atlas.positionFromRaDec(101.28716, -16.71612, 8.6, [0, 0, 0]); // Sirius
  close(norm(p), 8.6, 1e-12);
  const unit = frames.eclipticFromRaDec(101.28716, -16.71612, [0, 0, 0]);
  for (let k = 0; k < 3; k++) close(p[k], unit[k] * 8.6, 1e-12);
  const s = frames.cartesianToSpherical(p);
  close(s.lonDeg, 104.08, 0.02, 'ecliptic longitude of Sirius'); close(s.latDeg, -39.6, 0.02, 'ecliptic latitude of Sirius');
  // The north ecliptic pole (RA 18h, Dec +66.56 deg) maps to +z.
  close(frames.eclipticFromRaDec(270, 66.5607, [0, 0, 0])[2], 1, 1e-8);

  const rows = [[10, 20, 5], [0, 0, 0], [10, 95, 3], [NaN, 1, 2], [1, 2], null, [200, -45, 9], [5, 5, 1e30], [30, 10, -4]];
  const out = atlas.projectRows(rows, 100);
  assert.equal(out.count, 2); assert.equal(out.dropped, 7);
  assert.equal(out.positions.length, 6);
  close(Math.hypot(out.positions[0], out.positions[1], out.positions[2]), 5, 1e-5);
  close(Math.hypot(out.positions[3], out.positions[4], out.positions[5]), 9, 1e-5);
  assert.equal(out.quantile(0), 5); assert.equal(out.quantile(1), 9);

  for (const empty of [undefined, null, [], 'x']) {
    const e = atlas.projectRows(empty, 10);
    assert.equal(e.count, 0); assert.equal(e.positions.length, 0); assert.equal(e.quantile(0.9), 0);
  }
  assert.deepEqual(atlas.landmarkList(undefined), []);
  assert.deepEqual(atlas.landmarkList([{ nameJa: 'x', kind: 'planet', raDeg: 1, decDeg: 1, distanceLy: 1 }, { kind: 'star' }]), []);
});

test('the supplied samples load as given: every usable row is drawn inside the horizon', () => {
  const s = atlas.survey();
  for (const [key, unitLy] of [['stars', 1], ['galaxies', 1e6], ['quasars', 1e6]]) {
    const rows = Array.isArray(samples[key]) ? samples[key] : [];
    const layer = s[key];
    assert.equal(layer.count + layer.dropped, rows.length, key);
    assert.equal(layer.positions.length, layer.count * 3);
    assert.ok(layer.quantile(1) * unitLy <= atlas.HORIZON_RADIUS_LY, `${key} inside the horizon`);
    let max = 0;
    for (let i = 0; i < layer.count; i++) {
      const r = Math.hypot(layer.positions[i * 3], layer.positions[i * 3 + 1], layer.positions[i * 3 + 2]);
      assert.ok(Number.isFinite(r) && r > 0);
      max = Math.max(max, r);
    }
    if (layer.count) {
      close(max / layer.quantile(1), 1, 1e-6, `${key} farthest point`);
      // Spot-check one row against the frame helper.
      const row = rows.find((r) => r && r[2] > 0 && Number.isFinite(r[0] + r[1] + r[2]) && r[2] * unitLy <= atlas.HORIZON_RADIUS_LY);
      const want = frames.eclipticFromRaDec(row[0], row[1], [0, 0, 0]);
      for (let k = 0; k < 3; k++) close(layer.positions[k], want[k] * row[2], Math.abs(row[2]) * 1e-6, `${key}[0]`);
    }
  }
  if (s.stars.count && s.galaxies.count && s.quasars.count) {
    // Units as documented: stars in ly, galaxies and quasars in Mly; the three samples nest outwards.
    assert.ok(s.stars.quantile(1) < s.galaxies.quantile(0) * 1e6);
    assert.ok(s.galaxies.quantile(0.5) < s.quasars.quantile(0.5));
  }
  for (const lm of s.landmarks) {
    assert.ok(atlas.LANDMARK_KINDS.includes(lm.kind), lm.id);
    close(norm(lm.positionLy) / lm.distanceLy, 1, 1e-9, lm.id);
    assert.ok(lm.distanceLy < atlas.HORIZON_RADIUS_LY);
  }
  assert.equal(atlas.survey(), s, 'projected once');
});

test('named landmarks land where the sky says (when supplied)', () => {
  const by = Object.fromEntries(atlas.survey().landmarks.map((l) => [l.id, l]));
  const gal = (lm) => {
    const g = atlas.toGalactic(lm.positionLy, [0, 0, 0]);
    return { l: (Math.atan2(g[1], g[0]) / DEG + 360) % 360, b: Math.asin(g[2] / norm(g)) / DEG };
  };
  // Galactic coordinates from the literature (deg), tolerance 0.3 deg.
  const expected = { m31: [121.17, -21.57], lmc: [280.47, -32.89], virgo: [283.78, 74.49], coma: [58.08, 87.96] };
  for (const [id, [l, b]] of Object.entries(expected)) {
    if (!by[id]) continue;
    const g = gal(by[id]);
    close(g.b, b, 0.3, `${id} latitude`);
    close(((g.l - l + 540) % 360) - 180, 0, 0.3 / Math.max(0.05, Math.cos(b * DEG)), `${id} longitude`);
  }
});

test('schematic layers are deterministic (fixed seeds)', () => {
  const same = (a, b) => assert.deepEqual(Array.from(a.subarray(0, 600)), Array.from(b.subarray(0, 600)));
  same(atlas.buildKuiperBelt(), atlas.buildKuiperBelt());
  same(atlas.buildOortCloud(), atlas.buildOortCloud());
  same(atlas.buildMilkyWay().positions, atlas.buildMilkyWay().positions);
  same(atlas.buildMilkyWayLocal(2, 500, 7).positions, atlas.buildMilkyWayLocal(2, 500, 7).positions);
  same(atlas.buildCosmicHaze().positions, atlas.buildCosmicHaze().positions);
  assert.notDeepEqual(Array.from(atlas.buildOortCloud(200, 1)), Array.from(atlas.buildOortCloud(200, 2)));
});

test('solar outskirts: belt beyond Neptune near the ecliptic, Oort cloud within its hypothesised bounds', () => {
  const belt = atlas.buildKuiperBelt();
  let nearPlane = 0;
  for (let i = 0; i < belt.length; i += 3) {
    const r = Math.hypot(belt[i], belt[i + 1], belt[i + 2]);
    assert.ok(r >= atlas.KUIPER.INNER_AU - 1e-3 && r <= atlas.KUIPER.SCATTERED_OUTER_AU + 1e-3, `belt radius ${r}`);
    if (Math.abs(belt[i + 2]) < 0.2 * r) nearPlane++;
  }
  assert.ok(nearPlane / (belt.length / 3) > 0.85, 'a flattened belt');

  const oort = atlas.buildOortCloud();
  let outer = 0, outerNorth = 0, innerFlat = 0, inner = 0;
  for (let i = 0; i < oort.length; i += 3) {
    const r = Math.hypot(oort[i], oort[i + 1], oort[i + 2]);
    assert.ok(r >= atlas.OORT.INNER_AU * 0.999 && r <= atlas.OORT.OUTER_AU * 1.001, `Oort radius ${r}`);
    if (r > atlas.OORT.HILLS_OUTER_AU) { outer++; if (oort[i + 2] > 0.5 * r) outerNorth++; }
    else if (r < 0.25 * atlas.OORT.HILLS_OUTER_AU) { inner++; if (Math.abs(oort[i + 2]) < 0.5 * r) innerFlat++; }
  }
  assert.ok(outer > 300, 'outer cloud populated');
  close(outerNorth / outer, 0.25, 0.06, 'outer cloud is spherical (a quarter of a sphere lies above 30 deg)');
  assert.ok(innerFlat / inner > 0.7, 'inner cloud is flattened');
  // Farther than the planets, nearer than the nearest star.
  assert.ok(atlas.OORT.OUTER_AU / atlas.AU_PER_LY < 4.2);
});

test('Milky Way sketch: disc in the galactic plane, 100,000 ly across, Sun 26,000 ly off-centre', () => {
  const K = atlas.MW_KIND;
  const mw = atlas.buildMilkyWay();
  const n = mw.kinds.length;
  assert.equal(mw.positions.length, n * 3);
  const g = [0, 0, 0];
  let far = 0, thin = 0, discLike = 0, sx = 0, sy = 0, sz = 0, bulge = 0, bulgeNear = 0;
  for (let i = 0; i < n; i++) {
    atlas.toGalactic([mw.positions[i * 3], mw.positions[i * 3 + 1], mw.positions[i * 3 + 2]], g);
    const c = atlas.galactocentric(g[0], g[1], g[2]);
    far = Math.max(far, c.r);
    sx += g[0]; sy += g[1]; sz += g[2];
    if (mw.kinds[i] === K.DISK || mw.kinds[i] === K.ARM) { discLike++; if (Math.abs(c.z) < 1.5) thin++; }
    if (mw.kinds[i] === K.BULGE) { bulge++; if (Math.hypot(c.r, c.z) < 9) bulgeNear++; }
  }
  assert.ok(far <= atlas.MW.DISK_RADIUS * 1.06 && far > atlas.MW.DISK_RADIUS * 0.85, `disc edge at ${far} kly`);
  assert.ok(thin / discLike > 0.97, 'thin disc');
  assert.ok(bulgeNear / bulge > 0.9, 'central bulge');
  // Centre of the cloud = galactic centre, 26 kly from the Sun towards l = 0.
  close(sx / n, atlas.MW.SUN_R, 0.8, 'centre distance'); close(sy / n, 0, 0.8, 'no sideways offset'); close(sz / n, 0, 0.1, 'in the plane');
  // The Sun is inside the disc, about half-way out.
  assert.ok(atlas.MW.SUN_R < atlas.MW.DISK_RADIUS && atlas.MW.SUN_R > 0.4 * atlas.MW.DISK_RADIUS);

  // Arms: every arm point lies near its spiral; the Sun sits between the Sagittarius and Perseus arms.
  let onArm = 0, arms = 0;
  for (let i = 0; i < n; i++) {
    if (mw.kinds[i] !== K.ARM) continue;
    atlas.toGalactic([mw.positions[i * 3], mw.positions[i * 3 + 1], mw.positions[i * 3 + 2]], g);
    const c = atlas.galactocentric(g[0], g[1], g[2]);
    arms++;
    const nearest = Math.min(...atlas.MW.ARMS.map((a) => Math.abs(atlas.armOffset(a, c.r, c.beta))),
      Math.abs(c.r - atlas.MW.LOCAL_SPUR.r) + (Math.abs(c.beta) < 0.8 ? 0 : 99));
    if (nearest < 4.5) onArm++;
  }
  assert.ok(onArm / arms > 0.97, `arm points follow the spirals (${onArm}/${arms})`);
  const arm = (id) => atlas.MW.ARMS.find((a) => a.id === id);
  const sgr = atlas.armRadius(arm('sagittarius'), 0), per = atlas.armRadius(arm('perseus'), 0);
  assert.ok(sgr < atlas.MW.SUN_R && sgr > atlas.MW.SUN_R - 7, `Sagittarius arm inside the Sun (${sgr})`);
  assert.ok(per > atlas.MW.SUN_R && per < atlas.MW.SUN_R + 8, `Perseus arm outside the Sun (${per})`);
  assert.ok(atlas.milkyWayDensity(atlas.MW.SUN_R - sgr, 0, 0) > 1.5 * atlas.milkyWayDensity((atlas.MW.SUN_R - sgr) / 2 - 1.2, 0, 0), 'arm crest denser than the gap');
  assert.equal(atlas.milkyWayDensity(atlas.MW.SUN_R + 70, 0, 0), 0, 'nothing beyond the disc');
  close(atlas.galactocentric(0, 0, 0).r, atlas.MW.SUN_R, 1e-12); close(atlas.galactocentric(0, 0, 0).beta, 0, 1e-12);
});

test('local level of detail stays inside its ball around the Sun and follows the disc', () => {
  for (const radius of [2, 12]) {
    const lod = atlas.buildMilkyWayLocal(radius, 1500, 11);
    assert.equal(lod.fractions.length, 1500);
    const g = [0, 0, 0];
    let inPlane = 0;
    for (let i = 0; i < 1500; i++) {
      const p = [lod.positions[i * 3], lod.positions[i * 3 + 1], lod.positions[i * 3 + 2]];
      const r = norm(p);
      assert.ok(r <= radius * 1.0001);
      close(r / radius, lod.fractions[i], 1e-5, 'fraction');
      atlas.toGalactic(p, g);
      if (Math.abs(g[2]) < 2 * atlas.MW.DISK_HEIGHT) inPlane++;
    }
    assert.ok(inPlane / 1500 > (radius > 5 ? 0.9 : 0.6), `follows the plane (${inPlane})`);
  }
});

test('large-scale haze never leaves the observable sphere and is uniform in direction', () => {
  const R = atlas.HORIZON_RADIUS_LY / 1e9;
  const web = atlas.buildCosmicHaze();
  const n = web.kinds.length;
  let sx = 0, sy = 0, sz = 0, rim = 0, innerHalf = 0;
  for (let i = 0; i < n; i++) {
    const x = web.positions[i * 3], y = web.positions[i * 3 + 1], z = web.positions[i * 3 + 2];
    const r = Math.hypot(x, y, z);
    assert.ok(r <= R * 1.00001, `point at ${r} Gly`);
    sx += x / r; sy += y / r; sz += z / r;
    if (web.kinds[i] === atlas.WEB_KIND.RIM) { rim++; assert.ok(r > 0.92 * R); }
    else if (r < 0.5 * R) innerHalf++;
  }
  assert.ok(rim > 0 && rim < n / 4);
  // Centred on us only because we observe from here: no preferred direction.
  assert.ok(Math.hypot(sx, sy, sz) / n < 0.03, 'isotropic');
  assert.ok(innerHalf > 0.05 * n, 'fills the interior');
});
