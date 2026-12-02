/* Euler–Maclaurin continuation (NIST DLMF §25.2(iii)). */
const ZetaMath = (() => {
  'use strict';
  const cutoff = 20;
  const logs = Array.from({ length: cutoff + 1 }, (_, n) => Math.log(n));
  const bernoulli = [
    1 / 12, -1 / 720, 1 / 30240, -1 / 1209600, 1 / 47900160,
    -691 / 1307674368000, 1 / 74724249600, -3617 / 10670622842880000
  ];

  function evaluate(re, im, derivative = false) {
    if (re === 1 && im === 0) return null;
    if (!derivative && im === 0 && re < 0 && re % 2 === 0) return { re: 0, im: 0 };
    let sumRe = derivative ? 0 : 1;
    let sumIm = 0;
    for (let n = 2; n < cutoff; n++) {
      const log = logs[n];
      const weight = Math.exp(-re * log) * (derivative ? -log : 1);
      sumRe += weight * Math.cos(im * log);
      sumIm -= weight * Math.sin(im * log);
    }

    // Tail = N^(-s) [N/(s-1) + 1/2 + Σ B_(2k)/(2k)! (s)_(2k-1)/N^(2k-1)].
    const radius = Math.hypot(re - 1, im);
    const invRe = ((re - 1) / radius) / radius;
    const invIm = (-im / radius) / radius;
    let tailRe = cutoff * invRe + 0.5;
    let tailIm = cutoff * invIm;
    let slopeRe = -cutoff * (invRe * invRe - invIm * invIm);
    let slopeIm = -2 * cutoff * invRe * invIm;
    let prodRe = 1, prodIm = 0, dProdRe = 0, dProdIm = 0;
    for (let m = 0; m < 2 * bernoulli.length - 1; m++) {
      const a = (re + m) / cutoff, b = im / cutoff;
      if (derivative) {
        const next = dProdRe * a - dProdIm * b + prodRe / cutoff;
        dProdIm = dProdRe * b + dProdIm * a + prodIm / cutoff;
        dProdRe = next;
      }
      const next = prodRe * a - prodIm * b;
      prodIm = prodRe * b + prodIm * a;
      prodRe = next;
      if (m % 2 === 0) {
        const coefficient = bernoulli[m / 2];
        tailRe += coefficient * prodRe;
        tailIm += coefficient * prodIm;
        if (derivative) {
          slopeRe += coefficient * dProdRe;
          slopeIm += coefficient * dProdIm;
        }
      }
    }
    const log = logs[cutoff];
    if (derivative) {
      tailRe = slopeRe - log * tailRe;
      tailIm = slopeIm - log * tailIm;
    }
    const mag = Math.exp(-re * log);
    const a = mag * Math.cos(im * log), b = -mag * Math.sin(im * log);
    return { re: sumRe + a * tailRe - b * tailIm, im: sumIm + a * tailIm + b * tailRe };
  }

  function partialSums(re, im, count) {
    const points = [{ re: 0, im: 0 }];
    let x = 0, y = 0;
    for (let n = 1; n <= count; n++) {
      const log = Math.log(n), mag = Math.exp(-re * log);
      x += mag * Math.cos(im * log);
      y -= mag * Math.sin(im * log);
      points.push({ re: x, im: y });
    }
    return points;
  }

  return Object.freeze({ evaluate, partialSums });
})();
if (typeof module === 'object' && module.exports) module.exports = ZetaMath;
