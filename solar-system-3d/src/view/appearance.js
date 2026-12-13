/*
 * Presentation data per body id: procedural surface recipe, trail tint.
 * Colours are sRGB. `kind` selects the branch in the planet shader:
 *   0 rocky, 1 thick clouds, 2 ocean world, 3 banded gas giant, 4 ice giant
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;

  const appearance = Object.freeze({
    sun: { tint: [1.0, 0.72, 0.42] },
    mercury: {
      kind: 0, seed: 1.7, tint: [0.80, 0.78, 0.76],
      colA: [0.43, 0.41, 0.39], colB: [0.62, 0.59, 0.55], colC: [0.27, 0.26, 0.25],
      caps: 0, bands: 0, spot: 0, atmo: [0, 0, 0, 0],
    },
    venus: {
      kind: 1, seed: 4.2, tint: [0.96, 0.86, 0.62],
      colA: [0.80, 0.64, 0.38], colB: [0.96, 0.89, 0.72], colC: [0.68, 0.50, 0.27],
      caps: 0, bands: 0, spot: 0, atmo: [1.0, 0.86, 0.58, 0.55],
    },
    earth: {
      kind: 2, seed: 7.9, tint: [0.56, 0.76, 1.0],
      colA: [0.03, 0.14, 0.38], colB: [0.20, 0.38, 0.14], colC: [0.52, 0.42, 0.26],
      caps: 0.88, bands: 0, spot: 0, atmo: [0.36, 0.60, 1.0, 0.9],
    },
    mars: {
      kind: 0, seed: 11.3, tint: [1.0, 0.56, 0.40],
      colA: [0.72, 0.35, 0.18], colB: [0.84, 0.52, 0.31], colC: [0.36, 0.20, 0.14],
      caps: 0.9, bands: 0, spot: 0, atmo: [0.95, 0.62, 0.42, 0.3],
    },
    jupiter: {
      kind: 3, seed: 2.6, tint: [0.96, 0.80, 0.62],
      colA: [0.88, 0.80, 0.68], colB: [0.60, 0.40, 0.27], colC: [0.95, 0.91, 0.84],
      caps: 0, bands: 17, spot: 1, atmo: [0.95, 0.82, 0.66, 0.3],
    },
    saturn: {
      kind: 3, seed: 5.4, tint: [0.96, 0.88, 0.66],
      colA: [0.89, 0.81, 0.61], colB: [0.76, 0.64, 0.44], colC: [0.94, 0.89, 0.74],
      caps: 0, bands: 11, spot: 0, atmo: [0.96, 0.88, 0.68, 0.3],
      ring: { inner: 1.24, outer: 2.27 }, // in planet radii (C ring edge to A ring edge)
    },
    uranus: {
      kind: 4, seed: 8.8, tint: [0.66, 0.92, 0.95],
      colA: [0.58, 0.83, 0.87], colB: [0.74, 0.93, 0.94], colC: [0.50, 0.76, 0.84],
      caps: 0, bands: 6, spot: 0, atmo: [0.70, 0.95, 1.0, 0.45],
    },
    neptune: {
      kind: 4, seed: 12.1, tint: [0.52, 0.64, 1.0],
      colA: [0.17, 0.32, 0.80], colB: [0.33, 0.50, 0.93], colC: [0.10, 0.20, 0.62],
      caps: 0, bands: 9, spot: 0, atmo: [0.42, 0.60, 1.0, 0.55],
    },
  });

  if (isNode) module.exports = appearance;
  else (root.SolarSim = root.SolarSim || {}).appearance = appearance;
})(typeof self !== 'undefined' ? self : this);
