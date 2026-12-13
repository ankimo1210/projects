/*
 * Display scale: maps the physical model (au, km) to scene units.
 * One scene unit is the displayed radius of the Sun. Everything adjusted for
 * legibility lives here so the legend and README can quote the same numbers.
 *
 *   distances   heliocentric distance r -> EARTH_ORBIT_UNITS * r^DISTANCE_EXPONENT
 *               (direction preserved; inner and outer planets fit one view)
 *   body sizes  Sun fixed at 1 unit; planets PLANET_BASE_UNITS * (R/R_earth)^PLANET_EXPONENT
 *   Sun travel  linear, but DRIFT_COMPRESSION times shorter than the scale
 *               used for the Earth's orbit, so the helices stay readable
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const catalog = isNode ? require('../model/catalog.js') : root.SolarSim.catalog;
  const frames = isNode ? require('../model/frames.js') : root.SolarSim.frames;
  const orbits = isNode ? require('../model/orbits.js') : root.SolarSim.orbits;

  const C = catalog.constants;

  const SUN_RADIUS_UNITS = 1;
  const EARTH_ORBIT_UNITS = 4;
  const DISTANCE_EXPONENT = 0.55;
  const PLANET_BASE_UNITS = 0.075;
  const PLANET_EXPONENT = 0.45;
  const DRIFT_COMPRESSION = 14;
  const DRIFT_UNITS_PER_AU = EARTH_ORBIT_UNITS / DRIFT_COMPRESSION;
  const EARTH_RADIUS_KM = 6371.0;

  const TRAIL = Object.freeze({
    SAMPLES_PER_ORBIT: 180, // fine enough that a coil passing close to the eye stays smooth
    MAX_SAMPLES: 2000,
    HELIO_ORBITS: 1, // one full revolution: the loop closes
    GALACTIC_ORBITS: 5,
    GALACTIC_MIN_YEARS: 2.5,
    GALACTIC_MAX_YEARS: 36,
  });

  /** Compress a heliocentric vector [au] into scene units (direction kept). */
  function compressOrbit(helio, out) {
    const r = Math.hypot(helio[0], helio[1], helio[2]);
    if (r === 0) {
      out[0] = 0; out[1] = 0; out[2] = 0;
      return out;
    }
    const k = (EARTH_ORBIT_UNITS * Math.pow(r, DISTANCE_EXPONENT)) / r;
    out[0] = helio[0] * k; out[1] = helio[1] * k; out[2] = helio[2] * k;
    return out;
  }

  function orbitRadiusUnits(rAu) {
    return EARTH_ORBIT_UNITS * Math.pow(rAu, DISTANCE_EXPONENT);
  }

  function bodyRadiusUnits(body) {
    if (body.kind === 'star') return SUN_RADIUS_UNITS;
    return PLANET_BASE_UNITS * Math.pow(body.radiusKm / EARTH_RADIUS_KM, PLANET_EXPONENT);
  }

  /**
   * Scene position, relative to the Sun now, of something that was at the
   * heliocentric vector `helio` [au] at time tDays.
   * blend = 1: galactic frame, blend = 0: heliocentric frame; values between
   * are only used to animate the switch.
   */
  function displayPosition(helio, tDays, tNowDays, blend, out) {
    compressOrbit(helio, out);
    if (blend !== 0) {
      const v = frames.sunVelocity();
      const k = blend * DRIFT_UNITS_PER_AU * (tDays - tNowDays);
      out[0] += v[0] * k; out[1] += v[1] * k; out[2] += v[2] * k;
    }
    return out;
  }

  /** Scene units the Sun travels per simulated day in the galactic frame. */
  function driftUnitsPerDay() {
    const v = frames.sunVelocity();
    return Math.hypot(v[0], v[1], v[2]) * DRIFT_UNITS_PER_AU;
  }

  /** How much history to draw for a body [days]. */
  function trailWindowDays(body, blend) {
    const maxDays = TRAIL.GALACTIC_MAX_YEARS * C.DAYS_PER_YEAR;
    if (body.kind === 'star') return blend * maxDays;
    const period = orbits.siderealPeriodDays(body.motion.elements);
    const galactic = Math.min(maxDays,
      Math.max(TRAIL.GALACTIC_MIN_YEARS * C.DAYS_PER_YEAR, TRAIL.GALACTIC_ORBITS * period));
    const helio = TRAIL.HELIO_ORBITS * period;
    return helio + (galactic - helio) * blend;
  }

  function trailStepDays(body) {
    if (body.kind === 'star') return TRAIL.GALACTIC_MAX_YEARS * C.DAYS_PER_YEAR;
    return orbits.siderealPeriodDays(body.motion.elements) / TRAIL.SAMPLES_PER_ORBIT;
  }

  /** Opacity of a trail sample; age01 = age / window. Old samples fade. */
  function trailAlpha(age01, blend) {
    const young = 1 - Math.min(1, Math.max(0, age01));
    const galactic = Math.pow(young, 1.5);
    const helio = 0.2 + 0.8 * Math.pow(young, 1.3); // tail stays faintly visible so the loop reads as closed
    return helio + (galactic - helio) * blend;
  }

  /** Numbers quoted in the on-screen legend. */
  function legendFacts() {
    const sunTrueUnits = (catalog.sun.radiusKm / C.AU_KM) * EARTH_ORBIT_UNITS;
    return {
      distanceExponent: DISTANCE_EXPONENT,
      driftCompression: DRIFT_COMPRESSION,
      sunSpeedKmPerS: catalog.sun.galacticMotion.speedKmPerS,
      sunEnlargement: Math.round(SUN_RADIUS_UNITS / sunTrueUnits),
    };
  }

  const api = {
    SUN_RADIUS_UNITS,
    EARTH_ORBIT_UNITS,
    DISTANCE_EXPONENT,
    DRIFT_COMPRESSION,
    DRIFT_UNITS_PER_AU,
    TRAIL,
    compressOrbit,
    orbitRadiusUnits,
    bodyRadiusUnits,
    displayPosition,
    driftUnitsPerDay,
    trailWindowDays,
    trailStepDays,
    trailAlpha,
    legendFacts,
  };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).scale = api;
})(typeof self !== 'undefined' ? self : this);
