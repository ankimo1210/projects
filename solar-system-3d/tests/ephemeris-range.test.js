'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const orbits = require('../src/model/orbits.js');
const catalog = require('../src/model/catalog.js');

const CENTURY = catalog.constants.DAYS_PER_CENTURY;
const { minDays, maxDays } = orbits.TABLE1_RANGE;
const MAX_SPEED_AU_PER_DAY = 0.05; // above Mercury's perihelion speed (~0.034)

const bodies = catalog.planets;
const name = (body) => String(body.id || body.name || '?');
const pos = (body, t) => orbits.positionOf(body, t, [0, 0, 0]);
const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
const radius = (p) => Math.hypot(p[0], p[1], p[2]);

/** Size and shape of the ellipse frozen at a range endpoint. */
function frozenShape(el, boundDays) {
  const T = boundDays / CENTURY;
  const a = el.a[0] + el.a[1] * T;
  const e = el.e[0] + el.e[1] * T;
  return { a, e, q: a * (1 - e), Q: a * (1 + e) };
}

test('one predicate defines the range: calendar years 1800 through 2050', () => {
  assert.equal(minDays, -73048.5); // 1800-01-01 00:00 UTC in days since J2000.0
  assert.equal(maxDays, 18627.5); // 2051-01-01 00:00 UTC
  assert.equal(orbits.isInTable1Range(0), true);
  assert.equal(orbits.isInTable1Range(minDays), true);
  assert.equal(orbits.isInTable1Range(minDays - 1e-6), false);
  assert.equal(orbits.isInTable1Range(maxDays - 1e-6), true);
  assert.equal(orbits.isInTable1Range(maxDays), false);
});

test('positions are continuous across both boundaries', () => {
  for (const bound of [minDays, maxDays]) {
    for (const body of bodies) {
      const at = pos(body, bound);
      for (const delta of [1e-6, 1e-3, 0.5]) {
        const limit = MAX_SPEED_AU_PER_DAY * delta + 1e-9;
        for (const t of [bound - delta, bound + delta]) {
          const jump = dist(pos(body, t), at);
          assert.ok(jump <= limit, name(body) + ' jumps ' + jump + ' au within ' + delta + ' d of ' + bound);
        }
      }
    }
  }
});

test('out-of-range orbits are closed and keep advancing for more than one revolution', () => {
  for (const body of bodies) {
    const el = body.motion.elements;
    const period = orbits.siderealPeriodDays(el);
    // Every sampled epoch, including t + period, lies outside the range.
    const spans = [[maxDays, maxDays + 100], [minDays, minDays - 100 - 2.5 * period]];
    for (const [bound, start] of spans) {
      const shape = frozenShape(el, bound);
      for (let i = 0; i <= 48; i++) {
        const t = start + (1.5 * period * i) / 48;
        const p = pos(body, t);
        const r = radius(p);
        assert.ok(r >= shape.q * (1 - 1e-9) && r <= shape.Q * (1 + 1e-9), name(body) + ' leaves its ellipse at ' + t);
        assert.ok(dist(p, pos(body, t + period)) < 1e-8, name(body) + ' orbit does not close at ' + t);
        assert.ok(dist(p, pos(body, t + period / 2)) > shape.a, name(body) + ' phase is not advancing at ' + t);
      }
    }
  }
});
