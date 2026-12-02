const ZetaGrid = ((math) => {
  'use strict';
  const firstZero = 14.134725141734695;
  const angles = [Math.PI / 12, Math.PI / 3];
  const axisOffsets = [0.065, 0.083, 0.105, 0.13, 0.16, 0.195, 0.235, 0.28, 0.33,
    0.39, 0.46, 0.54, 0.63, 0.73, 0.85, 1, 1.17, 1.36, 1.57, 1.8, 2.08, 2.4,
    2.76, 3.16, 3.6, 4.1, 4.65, 5.25, 6];

  function offsets(density) {
    if (density === 'light') return axisOffsets.filter((_, i) => i % 2 === 0);
    if (density === 'fine') return axisOffsets.flatMap((v, i) => i + 1 < axisOffsets.length
      ? [v, (v + axisOffsets[i + 1]) / 2] : [v]);
    return axisOffsets;
  }

  function packedLine(coordinates, region, family, derivative = false) {
    const points = new Float64Array(coordinates.length * 4);
    coordinates.forEach(([x, y], i) => {
      const value = math.evaluate(x, y, derivative);
      points.set([x, y, value?.re ?? NaN, value?.im ?? NaN], 4 * i);
    });
    return { points, region, family };
  }

  // Shorter steps near the pole retain the large arcs after mapping.
  function samples(start, end, steps = 90) {
    return Array.from({ length: steps + 1 }, (_, i) =>
      start + (end - start) * Math.expm1(2.6 * i / steps) / Math.expm1(2.6));
  }

  function criticalGrid(density) {
    const lines = [];
    const count = { light: 6, normal: 12, fine: 20 }[density];
    const heights = [...samples(firstZero, firstZero - 2, 40).reverse(), ...samples(firstZero, firstZero + 2, 40).slice(1)];
    const across = Array.from({ length: 49 }, (_, i) => 0.001 + 0.998 * i / 48);
    const columns = [across[0], ...Array.from({ length: count - 1 }, (_, k) => (k + 1) / count), across.at(-1)];
    for (const x of columns) {
      lines.push(packedLine(heights.map(y => [x, y]), 'cool', x === 0.5 ? 'critical' : 'vertical'));
    }
    for (let k = -2 * count; k <= 2 * count; k++) {
      const y = firstZero + k / count;
      lines.push(packedLine(across.map(x => [x, y]), 'cool', 'horizontal'));
    }
    return lines;
  }

  function makeGrid(scene, density) {
    if (scene === 'critical') return criticalGrid(density);
    const lines = [], distances = offsets(density);
    const derivative = scene === 'derivative';
    const sides = scene === 'series' ? ['warm'] : ['cool', 'warm'];
    const halfY = samples(0, 3.6);
    const ys = [...halfY.slice(1).reverse().map(y => -y), ...halfY];
    for (const region of sides) {
      const sign = region === 'warm' ? 1 : -1;
      const limit = region === 'warm' ? 6 : 5;
      for (const offset of distances.filter(d => d <= limit)) {
        const x = 1 + sign * offset;
        lines.push(packedLine(ys.map(y => [x, y]), region, 'vertical', derivative));
      }
      const start = region === 'warm' ? 1.002 : 1;
      const xs = samples(start, 1 + sign * limit, 126);
      const heights = [0, ...distances.filter(d => d <= 3.6).flatMap(d => [-d, d])];
      for (const y of heights) lines.push(packedLine(xs.map(x => [x, y]), region, 'horizontal', derivative));
    }
    return lines;
  }

  function angleCurves(re, im) {
    return angles.map(angle => {
      const dx = Math.cos(angle), dy = Math.sin(angle);
      const steps = Array.from({ length: 129 }, (_, j) => (j - 64) / 64 * 1.35);
      const atPole = (1 - re) * dx - im * dy;
      const crossesPole = Math.abs((1 - re) * dy + im * dx) < 1e-14 && Math.abs(atPole) <= 1.35;
      if (crossesPole) { steps.push(atPole); steps.sort((a, b) => a - b); }
      const coords = steps.map(t => crossesPole && Math.abs(t - atPole) < 1e-14
        ? [1, 0] : [re + t * dx, im + t * dy]);
      return packedLine(coords, 'angle', 'tangent');
    });
  }

  return { makeGrid, angleCurves, angles, firstZero };
})(typeof module === 'object' && module.exports ? require('./zeta.js') : ZetaMath);
if (typeof module === 'object' && module.exports) module.exports = ZetaGrid;
