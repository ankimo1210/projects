/*
 * Keplerian orbit model (heliocentric, J2000 ecliptic, au).
 * Follows the algorithm of JPL "Approximate Positions of the Planets".
 * Time argument: days since J2000.0.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const catalog = isNode ? require('./catalog.js') : root.SolarSim.catalog;

  const DEG = Math.PI / 180;
  const CENTURY = catalog.constants.DAYS_PER_CENTURY;

  // JPL Table 1 is fitted for 1800 AD - 2050 AD. Bounds in days since J2000.0:
  // [1800-01-01 00:00, 2051-01-01 00:00), i.e. calendar years 1800 through 2050.
  const J2000_UNIX_DAYS = catalog.constants.J2000_UNIX_MS / 86400000;
  const TABLE1_RANGE = Object.freeze({
    minDays: Date.UTC(1800, 0, 1) / 86400000 - J2000_UNIX_DAYS,
    maxDays: Date.UTC(2051, 0, 1) / 86400000 - J2000_UNIX_DAYS,
  });

  /** The single range predicate shared by the model and the UI. */
  function isInTable1Range(tDays) {
    return tDays >= TABLE1_RANGE.minDays && tDays < TABLE1_RANGE.maxDays;
  }

  /** Epoch at which the shape/orientation elements are evaluated (nearest endpoint outside the range). */
  function table1Days(tDays) {
    if (isInTable1Range(tDays)) return tDays;
    return tDays < TABLE1_RANGE.minDays ? TABLE1_RANGE.minDays : TABLE1_RANGE.maxDays;
  }

  /** Solve Kepler's equation E - e sin E = M (radians) by Newton iteration. */
  function solveKepler(meanAnomaly, e) {
    let E = meanAnomaly + e * Math.sin(meanAnomaly);
    for (let i = 0; i < 12; i++) {
      const d = (E - e * Math.sin(E) - meanAnomaly) / (1 - e * Math.cos(E));
      E -= d;
      if (Math.abs(d) < 1e-12) break;
    }
    return E;
  }

  /**
   * Heliocentric position at tDays, written into out[0..2] (au).
   * x: vernal equinox, z: north ecliptic pole.
   */
  function heliocentricPosition(elements, tDays, out) {
    // Shape and orientation follow Table 1 inside its range and stay at the nearest
    // endpoint outside it; only the mean longitude keeps advancing there.
    const T = table1Days(tDays) / CENTURY;
    const TPhase = tDays / CENTURY;
    const a = elements.a[0] + elements.a[1] * T;
    const e = elements.e[0] + elements.e[1] * T;
    const I = (elements.I[0] + elements.I[1] * T) * DEG;
    const L = elements.L[0] + elements.L[1] * TPhase;
    const peri = elements.peri[0] + elements.peri[1] * T;
    const node = elements.node[0] + elements.node[1] * T;

    const argPeri = (peri - node) * DEG;
    const Om = node * DEG;
    let M = (L - peri) % 360;
    if (M > 180) M -= 360;
    else if (M < -180) M += 360;

    const E = solveKepler(M * DEG, e);
    const xp = a * (Math.cos(E) - e);
    const yp = a * Math.sqrt(1 - e * e) * Math.sin(E);

    const cw = Math.cos(argPeri), sw = Math.sin(argPeri);
    const cO = Math.cos(Om), sO = Math.sin(Om);
    const cI = Math.cos(I), sI = Math.sin(I);

    out[0] = (cw * cO - sw * sO * cI) * xp + (-sw * cO - cw * sO * cI) * yp;
    out[1] = (cw * sO + sw * cO * cI) * xp + (-sw * sO + cw * cO * cI) * yp;
    out[2] = sw * sI * xp + cw * sI * yp;
    return out;
  }

  /** Sidereal period from the mean-longitude rate [days]. */
  function siderealPeriodDays(elements) {
    return (360 / elements.L[1]) * CENTURY;
  }

  /**
   * Position of any catalog body relative to the Sun [au].
   * New motion types (e.g. fixed stars) plug in here.
   */
  function positionOf(body, tDays, out) {
    const motion = body.motion;
    if (!motion) {
      out[0] = 0; out[1] = 0; out[2] = 0; // the Sun itself
      return out;
    }
    if (motion.type === 'keplerian') return heliocentricPosition(motion.elements, tDays, out);
    throw new Error('Unsupported motion type: ' + motion.type);
  }

  const api = { solveKepler, heliocentricPosition, siderealPeriodDays, positionOf, TABLE1_RANGE, isInTable1Range };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).orbits = api;
})(typeof self !== 'undefined' ? self : this);
