/*
 * Simulation clock. Time is days since J2000.0 and advances by
 * (real seconds) x (simulated days per real second), so the simulated rate
 * never depends on how many frames are drawn.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const catalog = isNode ? require('./catalog.js') : root.SolarSim.catalog;

  const MS_PER_DAY = 86400000;
  const J2000_MS = catalog.constants.J2000_UNIX_MS;

  function daysFromDate(date) {
    return (date.getTime() - J2000_MS) / MS_PER_DAY;
  }

  function dateFromDays(tDays) {
    return new Date(J2000_MS + tDays * MS_PER_DAY);
  }

  class SimClock {
    constructor(options) {
      const o = options || {};
      this.tDays = o.tDays || 0;
      this.daysPerSecond = o.daysPerSecond == null ? 30 : o.daysPerSecond;
      this.paused = !!o.paused;
    }

    /** Advance by a span of real time; returns the simulated days elapsed. */
    advance(realSeconds) {
      if (this.paused || !(realSeconds > 0)) return 0;
      const d = realSeconds * this.daysPerSecond;
      this.tDays += d;
      return d;
    }

    setSpeed(daysPerSecond) {
      this.daysPerSecond = daysPerSecond;
    }

    setPaused(paused) {
      this.paused = !!paused;
    }
  }

  const api = { SimClock, daysFromDate, dateFromDays };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).clock = api;
})(typeof self !== 'undefined' ? self : this);
