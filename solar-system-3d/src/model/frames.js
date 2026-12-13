/*
 * Reference frames and coordinate transforms.
 *
 * All vectors are expressed on J2000 ecliptic axes (x: vernal equinox,
 * z: north ecliptic pole) in au. Two frames differ only in their origin:
 *
 *   HELIOCENTRIC  origin rides with the Sun; planetary orbits close.
 *   GALACTIC      origin is at rest with respect to the galactic centre and
 *                 coincides with the Sun at a reference epoch. The Sun moves
 *                 through it on a straight line at constant velocity.
 *
 * The straight line is a short-interval approximation: the galactic orbit
 * takes ~230 million years, so over centuries its curvature is negligible,
 * but the model must not be extrapolated to galactic time scales.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const catalog = isNode ? require('./catalog.js') : root.SolarSim.catalog;

  const DEG = Math.PI / 180;
  const C = catalog.constants;

  const FRAME = Object.freeze({ HELIOCENTRIC: 'heliocentric', GALACTIC: 'galactic' });

  // Galactic -> equatorial (ICRS) rotation, rows of the matrix (ESA, Hipparcos vol. 1, eq. 1.5.11).
  const GAL_TO_EQ = [
    [-0.0548755604, 0.4941094279, -0.8676661490],
    [-0.8734370902, -0.4448296300, -0.1980763734],
    [-0.4838350155, 0.7469822445, 0.4559837762],
  ];
  const COS_EPS = Math.cos(C.OBLIQUITY_J2000_DEG * DEG);
  const SIN_EPS = Math.sin(C.OBLIQUITY_J2000_DEG * DEG);

  function sphericalToCartesian(lonDeg, latDeg, r, out) {
    const lon = lonDeg * DEG, lat = latDeg * DEG;
    out[0] = r * Math.cos(lat) * Math.cos(lon);
    out[1] = r * Math.cos(lat) * Math.sin(lon);
    out[2] = r * Math.sin(lat);
    return out;
  }

  function cartesianToSpherical(v) {
    const r = Math.hypot(v[0], v[1], v[2]);
    let lonDeg = Math.atan2(v[1], v[0]) / DEG;
    if (lonDeg < 0) lonDeg += 360;
    return { lonDeg, latDeg: r === 0 ? 0 : Math.asin(v[2] / r) / DEG, r };
  }

  function galacticToEquatorial(v, out) {
    const x = v[0], y = v[1], z = v[2];
    out[0] = GAL_TO_EQ[0][0] * x + GAL_TO_EQ[0][1] * y + GAL_TO_EQ[0][2] * z;
    out[1] = GAL_TO_EQ[1][0] * x + GAL_TO_EQ[1][1] * y + GAL_TO_EQ[1][2] * z;
    out[2] = GAL_TO_EQ[2][0] * x + GAL_TO_EQ[2][1] * y + GAL_TO_EQ[2][2] * z;
    return out;
  }

  function equatorialToEcliptic(v, out) {
    const y = v[1], z = v[2];
    out[0] = v[0];
    out[1] = y * COS_EPS + z * SIN_EPS;
    out[2] = -y * SIN_EPS + z * COS_EPS;
    return out;
  }

  function galacticToEcliptic(v, out) {
    return equatorialToEcliptic(galacticToEquatorial(v, out), out);
  }

  /** Unit vector on ecliptic axes from right ascension / declination. */
  function eclipticFromRaDec(raDeg, decDeg, out) {
    return equatorialToEcliptic(sphericalToCartesian(raDeg, decDeg, 1, out), out);
  }

  /** Unit vector on ecliptic axes from galactic longitude / latitude. */
  function eclipticFromGalactic(lonDeg, latDeg, out) {
    return galacticToEcliptic(sphericalToCartesian(lonDeg, latDeg, 1, out), out);
  }

  let cachedVelocity = null;
  /** Velocity of the Sun in the GALACTIC frame [au/day], ecliptic axes. */
  function sunVelocity() {
    if (!cachedVelocity) {
      const m = catalog.sun.galacticMotion;
      const speed = (m.speedKmPerS * C.SECONDS_PER_DAY) / C.AU_KM;
      const dir = eclipticFromGalactic(m.toward.lonDeg, m.toward.latDeg, [0, 0, 0]);
      cachedVelocity = Object.freeze([dir[0] * speed, dir[1] * speed, dir[2] * speed]);
    }
    return cachedVelocity;
  }

  /** Displacement of the Sun between tRefDays and tDays in the given frame [au]. */
  function sunDisplacement(frame, tDays, tRefDays, out) {
    if (frame === FRAME.HELIOCENTRIC) {
      out[0] = 0; out[1] = 0; out[2] = 0;
      return out;
    }
    if (frame !== FRAME.GALACTIC) throw new Error('Unknown frame: ' + frame);
    const v = sunVelocity(), dt = tDays - tRefDays;
    out[0] = v[0] * dt; out[1] = v[1] * dt; out[2] = v[2] * dt;
    return out;
  }

  /**
   * Heliocentric vector valid at tDays -> position in `frame`, measured from
   * where the Sun is at tRefDays. With tRefDays = "now" this is exactly what
   * a camera that follows the Sun sees.
   */
  function toFrame(frame, helio, tDays, tRefDays, out) {
    const hx = helio[0], hy = helio[1], hz = helio[2];
    sunDisplacement(frame, tDays, tRefDays, out);
    out[0] += hx; out[1] += hy; out[2] += hz;
    return out;
  }

  /** Inverse of toFrame. */
  function fromFrame(frame, position, tDays, tRefDays, out) {
    const px = position[0], py = position[1], pz = position[2];
    sunDisplacement(frame, tDays, tRefDays, out);
    out[0] = px - out[0]; out[1] = py - out[1]; out[2] = pz - out[2];
    return out;
  }

  const api = {
    FRAME,
    sphericalToCartesian,
    cartesianToSpherical,
    galacticToEquatorial,
    equatorialToEcliptic,
    galacticToEcliptic,
    eclipticFromRaDec,
    eclipticFromGalactic,
    sunVelocity,
    sunDisplacement,
    toFrame,
    fromFrame,
  };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).frames = api;
})(typeof self !== 'undefined' ? self : this);
