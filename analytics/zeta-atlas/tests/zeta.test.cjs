const { test } = require('node:test');
const assert = require('node:assert/strict');
const { evaluate, partialSums } = require('../zeta.js');

function close(actual, re, im, tolerance = 2e-9) {
  assert.ok(actual && Math.hypot(actual.re - re, actual.im - im) < tolerance,
    `expected ${re} + ${im}i, got ${JSON.stringify(actual)}`);
}

test('values on both sides of the convergence boundary', () => {
  close(evaluate(2, 0), Math.PI ** 2 / 6, 0);
  close(evaluate(0, 0), -0.5, 0);
  close(evaluate(-1, 0), -1 / 12, 0);
  close(evaluate(-2, 0), 0, 0);
  close(evaluate(2, 1), 1.1503557032549028, -0.4375308659196079);
});

test('the pole is missing and nearby values retain its residue', () => {
  assert.equal(evaluate(1, 0), null);
  assert.equal(evaluate(1, 0, true), null);
  const value = evaluate(1, 1e-7);
  close(value, 0.5772156649, -1e7, 1e-6);
  assert.ok(Math.abs(evaluate(1, 1e-7, true).re / 1e14 - 1) < 1e-12);
});

test('the first critical zero and its derivative', () => {
  const ordinate = 14.134725141734695;
  close(evaluate(0.5, ordinate), 0, 0, 1e-11);
  close(evaluate(0.5, ordinate, true), 0.7832965118670311, 0.1246998297481706);
  close(evaluate(0, 0, true), -Math.log(2 * Math.PI) / 2, 0);
});

test('known trivial zeros are displayed without a roundoff residue', () => {
  assert.deepEqual(evaluate(-4, 0), { re: 0, im: 0 });
  assert.notEqual(evaluate(-4, 0, true).re, 0);
});

test('complex values and derivatives at the probe limits agree with high-precision fixtures', () => {
  // Rounded from independent 45-decimal mpmath evaluations.
  close(evaluate(-4, -20), -50.932440562988134, 183.92821828010645, 2e-8);
  close(evaluate(-4, 20, true), 23.450138538748558, 227.43836587382455, 4e-8);
  close(evaluate(7, 20), 1.001614721270205, -0.007567429352077273);
  close(evaluate(2, -1, true), 0.062490002190647, -0.48903359167989946);
});

test('partial sums start at zero and add each complex term in order', () => {
  const sums = partialSums(2, 1, 3);
  assert.equal(sums.length, 4);
  close(sums[0], 0, 0);
  close(sums[1], 1, 0);
  close(sums[2], 1 + Math.cos(Math.log(2)) / 4, -Math.sin(Math.log(2)) / 4);
  close(sums[3], sums[2].re + Math.cos(Math.log(3)) / 9, sums[2].im - Math.sin(Math.log(3)) / 9);
});
