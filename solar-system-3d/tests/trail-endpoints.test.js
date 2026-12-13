'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { sampleTimes } = require('../src/model/trails.js');

// trailInFrame sizes its buffers from this count, so a count above maxSamples
// is what produced the non-finite two-point trail (maxSamples = 2).
test('sampleTimes stays within maxSamples and keeps both endpoints', () => {
  const two = new Float64Array(2);
  assert.equal(sampleTimes(100, 100, 1, 2, two), 2);
  assert.deepEqual(Array.from(two), [0, 100]);

  for (const maxSamples of [2, 3, 4, 16]) {
    const out = new Float64Array(maxSamples + 1).fill(NaN); // last slot is a guard
    const n = sampleTimes(100, 100, 1, maxSamples, out);
    assert.ok(n >= 2 && n <= maxSamples, 'count ' + n + ' exceeds maxSamples ' + maxSamples);
    assert.equal(out[0], 0);
    assert.equal(out[n - 1], 100);
    assert.ok(Number.isNaN(out[maxSamples]), 'wrote past maxSamples ' + maxSamples);
    for (let i = 1; i < n; i++) assert.ok(out[i] > out[i - 1]);
  }

  // Unconstrained budget: every interior grid point is kept, as before.
  const out = new Float64Array(8);
  const n = sampleTimes(10.5, 3, 1, 8, out);
  assert.deepEqual(Array.from(out.subarray(0, n)), [7.5, 8, 9, 10, 10.5]);
});
