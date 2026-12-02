const { test } = require('node:test');
const assert = require('node:assert/strict');
const { makeGrid, angleCurves, firstZero } = require('../grid.js');

test('the series scene samples only the open convergence half-plane', () => {
  const lines = makeGrid('series', 'light');
  assert.ok(lines.length > 4);
  for (const { points } of lines) {
    for (let i = 0; i < points.length; i += 4) assert.ok(points[i] > 1);
  }
});

test('no continuous real-axis segment joins opposite sides of the pole', () => {
  for (const { points } of makeGrid('continuation', 'normal')) {
    for (let i = 4; i < points.length; i += 4) {
      if (points[i + 1] !== 0 || points[i - 3] !== 0) continue;
      assert.ok((points[i] - 1) * (points[i - 4] - 1) >= 0);
    }
  }
});

test('the critical line samples the first zero in input and output coordinates', () => {
  const line = makeGrid('critical', 'normal').find(item => item.family === 'critical');
  assert.ok(line);
  let nearest = Infinity;
  for (let i = 0; i < line.points.length; i += 4) {
    const [x, y, u, v] = line.points.subarray(i, i + 4);
    assert.equal(x, 0.5);
    nearest = Math.min(nearest, Math.abs(y - firstZero) + Math.hypot(u, v));
  }
  assert.ok(nearest < 1e-11);
});

test('the two mapped tangents enclose the same 45 degrees as the input lines', () => {
  const lines = angleCurves(1.5, 0.8);
  function direction(points, offset) {
    const mid = (points.length / 4 - 1) / 2 * 4;
    return Math.atan2(points[mid + 4 + offset + 1] - points[mid - 4 + offset + 1],
      points[mid + 4 + offset] - points[mid - 4 + offset]);
  }
  for (const offset of [0, 2]) {
    const angle = direction(lines[1].points, offset) - direction(lines[0].points, offset);
    assert.ok(Math.abs(Math.cos(angle) - Math.SQRT1_2) < 0.002);
  }
});

test('a movable angle line through the pole has a break even between samples', () => {
  const a = Math.PI / 12, d = 0.456;
  const [line] = angleCurves(1 + d * Math.cos(a), d * Math.sin(a));
  let gap = false;
  for (let i = 0; i < line.points.length; i += 4) {
    if (line.points[i] === 1 && line.points[i + 1] === 0) gap = Number.isNaN(line.points[i + 2]);
  }
  assert.ok(gap);
});
