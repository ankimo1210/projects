/*
 * Trail history. Positions are analytic functions of time, so the past path
 * is re-derived for the current instant and frame instead of being recorded
 * frame by frame. That makes history available from the first paint, keeps
 * it bounded, and makes a frame switch a pure re-projection.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const orbits = isNode ? require('./orbits.js') : root.SolarSim.orbits;
  const frames = isNode ? require('./frames.js') : root.SolarSim.frames;

  /**
   * Sample times covering [tNow - windowDays, tNow], oldest first.
   * Interior samples sit on a fixed grid (multiples of stepDays) so vertices
   * stay put in space while time advances; only the two ends slide.
   * At most maxSamples (>= 2) values are written. Returns the count.
   */
  function sampleTimes(tNow, windowDays, stepDays, maxSamples, out) {
    const tStart = tNow - Math.max(0, windowDays);
    let kFirst = Math.floor(tStart / stepDays) + 1;
    const kLast = Math.ceil(tNow / stepDays) - 1;
    const interior = Math.max(0, kLast - kFirst + 1);
    const budget = Math.max(1, maxSamples - 2);
    const stride = Math.max(1, Math.ceil(interior / budget));
    kFirst = Math.ceil(kFirst / stride) * stride;

    let n = 0;
    out[n++] = tStart;
    for (let k = kFirst; k <= kLast && n < maxSamples - 1; k += stride) out[n++] = k * stepDays;
    out[n++] = tNow;
    return n;
  }

  /**
   * Physical trail of a body in a frame, relative to the Sun at tNow [au].
   * Returns { times: Float64Array, positions: Float64Array(3n), count }.
   */
  function trailInFrame(body, frame, tNow, windowDays, stepDays, maxSamples) {
    const times = new Float64Array(maxSamples);
    const count = sampleTimes(tNow, windowDays, stepDays, maxSamples, times);
    const positions = new Float64Array(count * 3);
    const p = [0, 0, 0];
    for (let i = 0; i < count; i++) {
      orbits.positionOf(body, times[i], p);
      frames.toFrame(frame, p, times[i], tNow, p);
      positions[i * 3] = p[0];
      positions[i * 3 + 1] = p[1];
      positions[i * 3 + 2] = p[2];
    }
    return { times: times.subarray(0, count), positions, count };
  }

  const api = { sampleTimes, trailInFrame };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).trails = api;
})(typeof self !== 'undefined' ? self : this);
