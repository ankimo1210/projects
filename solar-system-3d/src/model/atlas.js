/*
 * Wide-field atlas: everything beyond the planets, as Sun-centred positions
 * on the same J2000 ecliptic axes as the rest of the model (no presentation).
 *
 * Two kinds of content, kept apart on purpose:
 *
 *   observed   rows of survey-samples.js (stars, galaxies, quasars) and the
 *              named landmarks: right ascension, declination and distance,
 *              rotated through frames.js. Nothing is added or moved.
 *   schematic  deterministic point clouds (fixed seeds) that only illustrate
 *              where a structure lies: Kuiper belt, the hypothesised Oort
 *              cloud, the Milky Way's disc/bar/arms, and a large-scale haze
 *              inside the observable universe. They are never mixed into
 *              the observed arrays.
 *
 * Reference numbers
 *   light-year        c x Julian year = 9 460 730 472 580.8 km
 *   Sun - galactic centre  26 000 ly, towards l = 0, b = 0
 *   Milky Way stellar disc ~100 000 ly across
 *   observable universe    ~46.5 billion ly comoving radius today
 *                          (particle horizon, an upper bound on what can
 *                          have been seen; not an edge of the universe)
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const catalog = isNode ? require('./catalog.js') : root.SolarSim.catalog;
  const frames = isNode ? require('./frames.js') : root.SolarSim.frames;
  const samples = (isNode ? require('./survey-samples.js') : root.SolarSim.surveySamples) || {};

  const LY_KM = 9460730472580.8;
  const AU_PER_LY = LY_KM / catalog.constants.AU_KM;
  const HORIZON_RADIUS_LY = 46.5e9;
  const SUN_GALACTOCENTRIC_LY = 26000;
  const MILKY_WAY_DISK_RADIUS_LY = 50000;

  const KUIPER = Object.freeze({ INNER_AU: 30, OUTER_AU: 50, SCATTERED_OUTER_AU: 90 });
  const OORT = Object.freeze({ INNER_AU: 2000, HILLS_OUTER_AU: 20000, OUTER_AU: 100000 });

  // Schematic Milky Way, lengths in kly. Azimuth beta is measured at the
  // galactic centre from the direction of the Sun, growing with the rotation.
  const MW = Object.freeze({
    SUN_R: SUN_GALACTOCENTRIC_LY / 1000,
    DISK_RADIUS: MILKY_WAY_DISK_RADIUS_LY / 1000,
    DISK_SCALE: 10,
    DISK_HEIGHT: 0.5,
    ARM_PITCH_DEG: 13.5,
    ARM_REF_R: 15, // radius of an arm at beta = its phase
    BAR_HALF_LENGTH: 14,
    BAR_ANGLE_DEG: 27, // near end leads the Sun-centre line (first quadrant)
    ARMS: Object.freeze([
      Object.freeze({ id: 'scutum-centaurus', phase: 0, start: 13.5, weight: 1 }),
      Object.freeze({ id: 'sagittarius', phase: Math.PI / 2, start: 10.5, weight: 0.7 }),
      Object.freeze({ id: 'perseus', phase: Math.PI, start: 13.5, weight: 1 }),
      Object.freeze({ id: 'norma-outer', phase: 1.5 * Math.PI, start: 10.5, weight: 0.7 }),
    ]),
    LOCAL_SPUR: Object.freeze({ r: 26.4, pitchDeg: 11, betaMin: -0.5, betaMax: 0.55, weight: 0.5 }),
  });
  const ARM_TAN = Math.tan((MW.ARM_PITCH_DEG * Math.PI) / 180);
  const SPUR_TAN = Math.tan((MW.LOCAL_SPUR.pitchDeg * Math.PI) / 180);

  const MW_KIND = Object.freeze({ DISK: 0, ARM: 1, BAR: 2, BULGE: 3, KNOT: 4, HAZE: 5, CORE_HAZE: 6 });
  const WEB_KIND = Object.freeze({ HAZE: 0, RIM: 1 });

  // --- deterministic randomness ---------------------------------------------
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function gaussianFrom(rand) {
    return function () {
      const u = Math.max(rand(), 1e-12);
      return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rand());
    };
  }

  function hash3(ix, iy, iz, seed) {
    let h = (Math.imul(ix, 374761393) ^ Math.imul(iy, 668265263) ^ Math.imul(iz, 1440662683) ^ seed) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    h = Math.imul(h ^ (h >>> 16), 2246822519);
    return ((h ^ (h >>> 15)) >>> 0) / 4294967296;
  }

  /** Smooth value noise in [0, 1]. */
  function valueNoise3(x, y, z, seed) {
    const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
    let fx = x - ix, fy = y - iy, fz = z - iz;
    fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy); fz = fz * fz * (3 - 2 * fz);
    const c = (dx, dy, dz) => hash3(ix + dx, iy + dy, iz + dz, seed);
    const x00 = c(0, 0, 0) + (c(1, 0, 0) - c(0, 0, 0)) * fx;
    const x10 = c(0, 1, 0) + (c(1, 1, 0) - c(0, 1, 0)) * fx;
    const x01 = c(0, 0, 1) + (c(1, 0, 1) - c(0, 0, 1)) * fx;
    const x11 = c(0, 1, 1) + (c(1, 1, 1) - c(0, 1, 1)) * fx;
    const y0 = x00 + (x10 - x00) * fy, y1 = x01 + (x11 - x01) * fy;
    return y0 + (y1 - y0) * fz;
  }

  function smoothstep(a, b, x) {
    const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }

  // --- frames ---------------------------------------------------------------
  let basis = null;
  /** Galactic axes on ecliptic axes: x towards the centre, y towards the rotation, z north pole. */
  function galacticBasis() {
    if (!basis) {
      basis = Object.freeze({
        x: Object.freeze(frames.eclipticFromGalactic(0, 0, [0, 0, 0])),
        y: Object.freeze(frames.eclipticFromGalactic(90, 0, [0, 0, 0])),
        z: Object.freeze(frames.eclipticFromGalactic(0, 90, [0, 0, 0])),
      });
    }
    return basis;
  }

  /** Sun-centred galactic Cartesian -> ecliptic axes (same length unit). */
  function fromGalactic(xg, yg, zg, out) {
    const b = galacticBasis();
    out[0] = b.x[0] * xg + b.y[0] * yg + b.z[0] * zg;
    out[1] = b.x[1] * xg + b.y[1] * yg + b.z[1] * zg;
    out[2] = b.x[2] * xg + b.y[2] * yg + b.z[2] * zg;
    return out;
  }

  /** Ecliptic axes -> Sun-centred galactic Cartesian. */
  function toGalactic(v, out) {
    const b = galacticBasis();
    const x = v[0], y = v[1], z = v[2];
    out[0] = b.x[0] * x + b.x[1] * y + b.x[2] * z;
    out[1] = b.y[0] * x + b.y[1] * y + b.y[2] * z;
    out[2] = b.z[0] * x + b.z[1] * y + b.z[2] * z;
    return out;
  }

  /** Position on ecliptic axes from ICRS right ascension, declination and distance. */
  function positionFromRaDec(raDeg, decDeg, distance, out) {
    frames.eclipticFromRaDec(raDeg, decDeg, out);
    out[0] *= distance; out[1] *= distance; out[2] *= distance;
    return out;
  }

  /** Galactic centre as seen from the Sun [ly]. */
  function galacticCenterLy(out) {
    return fromGalactic(SUN_GALACTOCENTRIC_LY, 0, 0, out || [0, 0, 0]);
  }

  // --- observed samples -----------------------------------------------------
  /**
   * Rows [raDeg, decDeg, distance] -> packed xyz in the unit of the distance
   * column. Rows that are not finite, not positive or beyond maxDistance are
   * left out and counted; nothing is clamped onto a boundary.
   */
  function projectRows(rows, maxDistance) {
    const list = Array.isArray(rows) ? rows : [];
    const positions = new Float32Array(list.length * 3);
    const distances = [];
    const p = [0, 0, 0];
    let n = 0;
    for (const row of list) {
      if (!row || row.length < 3) continue;
      const ra = +row[0], dec = +row[1], d = +row[2];
      if (!Number.isFinite(ra) || !Number.isFinite(dec) || !(d > 0) || !Number.isFinite(d)) continue;
      if (Math.abs(dec) > 90 || (maxDistance != null && d > maxDistance)) continue;
      positionFromRaDec(ra, dec, d, p);
      positions[n * 3] = p[0]; positions[n * 3 + 1] = p[1]; positions[n * 3 + 2] = p[2];
      distances.push(d);
      n++;
    }
    distances.sort((a, b) => a - b);
    return {
      positions: positions.subarray(0, n * 3),
      count: n,
      dropped: list.length - n,
      /** Distance below which the fraction q of the sample lies (0 when empty). */
      quantile(q) {
        if (!n) return 0;
        return distances[Math.min(n - 1, Math.max(0, Math.round(q * (n - 1))))];
      },
    };
  }

  const LANDMARK_KINDS = Object.freeze(['star', 'starCluster', 'galaxy', 'cluster']);

  function landmarkList(rows) {
    const out = [];
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!row || typeof row.nameJa !== 'string' || !LANDMARK_KINDS.includes(row.kind)) continue;
      const d = +row.distanceLy;
      if (!Number.isFinite(+row.raDeg) || !Number.isFinite(+row.decDeg) || !(d > 0) || d > HORIZON_RADIUS_LY) continue;
      out.push({
        id: String(row.id || row.nameJa),
        nameJa: row.nameJa,
        kind: row.kind,
        distanceLy: d,
        positionLy: positionFromRaDec(+row.raDeg, +row.decDeg, d, [0, 0, 0]),
      });
    }
    return out;
  }

  let cachedSurvey = null;
  /** Observed layers. Units: stars ly, galaxies Mly, quasars Mly. Empty arrays are fine. */
  function survey() {
    if (!cachedSurvey) {
      cachedSurvey = {
        stars: projectRows(samples.stars, HORIZON_RADIUS_LY),
        galaxies: projectRows(samples.galaxies, HORIZON_RADIUS_LY / 1e6),
        quasars: projectRows(samples.quasars, HORIZON_RADIUS_LY / 1e6),
        landmarks: landmarkList(samples.landmarks),
      };
    }
    return cachedSurvey;
  }

  // --- schematic: solar outskirts -------------------------------------------
  /** Kuiper belt and scattered disc as heliocentric points [au]. Illustrative, not a catalogue. */
  function buildKuiperBelt(count, seed) {
    const rand = mulberry32(seed == null ? 3050 : seed);
    const gauss = gaussianFrom(rand);
    const n = count == null ? 1500 : count;
    const out = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const pick = rand();
      let r, incDeg;
      if (pick < 0.6) { r = 39 + 9 * rand(); incDeg = 4.5 * gauss(); } // classical belt
      else if (pick < 0.82) { r = 39.4 + 1.6 * gauss(); incDeg = 11 * gauss(); } // 3:2 resonance
      else { // scattered disc, thinning outwards
        r = KUIPER.OUTER_AU + (KUIPER.SCATTERED_OUTER_AU - KUIPER.OUTER_AU) * rand() * rand();
        incDeg = 16 * gauss();
      }
      r = Math.min(KUIPER.SCATTERED_OUTER_AU, Math.max(KUIPER.INNER_AU, r));
      const lon = 2 * Math.PI * rand();
      const lat = (incDeg * Math.PI / 180) * Math.sin(2 * Math.PI * rand());
      out[i * 3] = r * Math.cos(lat) * Math.cos(lon);
      out[i * 3 + 1] = r * Math.cos(lat) * Math.sin(lon);
      out[i * 3 + 2] = r * Math.sin(lat);
    }
    return out;
  }

  /**
   * Hypothesised Oort cloud as heliocentric points [au]: a flattened inner
   * (Hills) cloud that opens into a spherical outer cloud, number density
   * falling roughly as r^-3.5. No object has been observed in place.
   */
  function buildOortCloud(count, seed) {
    const rand = mulberry32(seed == null ? 1950 : seed);
    const gauss = gaussianFrom(rand);
    const n = count == null ? 7000 : count;
    const out = new Float32Array(n * 3);
    const a = Math.pow(OORT.INNER_AU, -0.5), b = Math.pow(OORT.OUTER_AU, -0.5);
    let i = 0;
    while (i < n) {
      const r = Math.pow(a - rand() * (a - b), -2);
      // Soft outer boundary instead of a shell.
      if (rand() < smoothstep(0.55 * OORT.OUTER_AU, OORT.OUTER_AU, r)) continue;
      const lon = 2 * Math.PI * rand();
      let sinLat = 2 * rand() - 1;
      const flat = 1 - smoothstep(0.25 * OORT.HILLS_OUTER_AU, OORT.HILLS_OUTER_AU, r);
      if (flat > 0) {
        const disc = Math.sin(Math.max(-1.5, Math.min(1.5, 0.42 * gauss())));
        sinLat = sinLat + (disc - sinLat) * flat;
      }
      const cosLat = Math.sqrt(Math.max(0, 1 - sinLat * sinLat));
      out[i * 3] = r * cosLat * Math.cos(lon);
      out[i * 3 + 1] = r * cosLat * Math.sin(lon);
      out[i * 3 + 2] = r * sinLat;
      i++;
    }
    return out;
  }

  // --- schematic: Milky Way -------------------------------------------------
  /** Galactocentric radius of arm `arm` at azimuth beta [kly]. */
  function armRadius(arm, beta) {
    return MW.ARM_REF_R * Math.exp(-ARM_TAN * (beta - arm.phase));
  }

  function armBeta(arm, r) {
    return arm.phase - Math.log(r / MW.ARM_REF_R) / ARM_TAN;
  }

  /** Radial offset from the nearest winding of an arm [kly]. */
  function armOffset(arm, r, beta) {
    const u = (Math.log(r / MW.ARM_REF_R) / ARM_TAN + beta - arm.phase) / (2 * Math.PI);
    return r * ARM_TAN * 2 * Math.PI * (u - Math.round(u));
  }

  function armWidth(r) {
    return 0.7 + 0.03 * r;
  }

  /** Sun-centred galactic kly -> { r, beta, z } about the galactic centre. */
  function galactocentric(xg, yg, zg) {
    const x = xg - MW.SUN_R; // from the centre; the Sun sits at x = -SUN_R
    const r = Math.hypot(x, yg);
    let beta = Math.PI - Math.atan2(yg, x);
    if (beta > Math.PI) beta -= 2 * Math.PI;
    return { r, beta, z: zg };
  }

  /** Relative density of the schematic disc (smooth part plus arms), for local level of detail. */
  function milkyWayDensity(xg, yg, zg) {
    const g = galactocentric(xg, yg, zg);
    const taper = 1 - smoothstep(0.88 * MW.DISK_RADIUS, 1.04 * MW.DISK_RADIUS, g.r);
    if (taper <= 0) return 0;
    let arms = 0;
    for (const arm of MW.ARMS) {
      if (g.r < arm.start - 1) continue;
      const d = armOffset(arm, g.r, g.beta) / armWidth(g.r);
      arms += arm.weight * Math.exp(-0.5 * d * d);
    }
    const spur = MW.LOCAL_SPUR;
    if (g.beta > spur.betaMin - 0.2 && g.beta < spur.betaMax + 0.2) {
      const edge = smoothstep(spur.betaMin - 0.2, spur.betaMin + 0.1, g.beta) * (1 - smoothstep(spur.betaMax - 0.1, spur.betaMax + 0.2, g.beta));
      const d = (g.r - spur.r * Math.exp(-SPUR_TAN * g.beta)) / 0.9;
      arms += spur.weight * edge * Math.exp(-0.5 * d * d);
    }
    const zz = g.z / MW.DISK_HEIGHT;
    return Math.exp(-g.r / MW.DISK_SCALE) * Math.exp(-0.5 * zz * zz) * (0.3 + arms) * taper;
  }

  /**
   * Whole-galaxy particle set, Sun-centred ecliptic axes [kly].
   * Returns { positions, kinds } with kinds from MW_KIND.
   */
  function buildMilkyWay(options) {
    const o = options || {};
    const rand = mulberry32(o.seed == null ? 26000 : o.seed);
    const gauss = gaussianFrom(rand);
    const counts = Object.assign({ disk: 9000, arms: 17000, bar: 3200, bulge: 3600, knots: 560, haze: 800, coreHaze: 160 }, o.counts);
    const total = counts.disk + counts.arms + counts.bar + counts.bulge + counts.knots + counts.haze + counts.coreHaze;
    const positions = new Float32Array(total * 3);
    const kinds = new Uint8Array(total);
    const p = [0, 0, 0];
    let n = 0;
    // (r, beta, z) about the centre -> stored Sun-centred ecliptic position.
    function push(r, beta, z, kind) {
      const phi = Math.PI - beta;
      fromGalactic(r * Math.cos(phi) + MW.SUN_R, r * Math.sin(phi), z, p);
      positions[n * 3] = p[0]; positions[n * 3 + 1] = p[1]; positions[n * 3 + 2] = p[2];
      kinds[n++] = kind;
    }
    function pushXY(x, y, z, kind) {
      push(Math.hypot(x, y), Math.PI - Math.atan2(y, x), z, kind);
    }
    function diskRadius(scale) {
      for (;;) {
        const r = -scale * Math.log(Math.max(rand() * rand(), 1e-12));
        if (rand() > smoothstep(0.86 * MW.DISK_RADIUS, 1.02 * MW.DISK_RADIUS, r)) return r;
      }
    }

    for (let i = 0; i < counts.disk; i++) {
      push(diskRadius(MW.DISK_SCALE), 2 * Math.PI * rand(), MW.DISK_HEIGHT * gauss(), MW_KIND.DISK);
    }
    for (let i = 0; i < counts.haze; i++) {
      push(diskRadius(MW.DISK_SCALE * 1.15), 2 * Math.PI * rand(), 0.5 * MW.DISK_HEIGHT * gauss(), MW_KIND.HAZE);
    }

    const weightSum = MW.ARMS.reduce((s, a) => s + a.weight, 0) + MW.LOCAL_SPUR.weight * 0.3;
    function armPoint(kind, widthScale) {
      let pick = rand() * weightSum;
      for (const arm of MW.ARMS) {
        pick -= arm.weight;
        if (pick > 0) continue;
        // Radius along the arm: disc-like fall-off, kept shallow so the outer turns stay visible.
        let r;
        do { r = arm.start + (MW.DISK_RADIUS - arm.start) * rand(); }
        while (rand() > Math.exp(-(r - arm.start) / 15) * (1 - smoothstep(0.86 * MW.DISK_RADIUS, 1.0 * MW.DISK_RADIUS, r)));
        const beta = armBeta(arm, r);
        // Clumps along the arm.
        if (rand() > 0.45 + 0.55 * valueNoise3(beta * 5, arm.phase * 3, 0.5, 97)) return false;
        const w = armWidth(r) * widthScale;
        push(Math.max(0.1, r + w * gauss()), beta + (0.5 * w * gauss()) / r, 0.3 * gauss(), kind);
        return true;
      }
      const spur = MW.LOCAL_SPUR;
      const beta = spur.betaMin + (spur.betaMax - spur.betaMin) * rand();
      push(spur.r * Math.exp(-SPUR_TAN * beta) + 0.8 * widthScale * gauss(), beta, 0.3 * gauss(), kind);
      return true;
    }
    for (let i = 0; i < counts.arms;) if (armPoint(MW_KIND.ARM, 1)) i++;
    for (let i = 0; i < counts.knots;) if (armPoint(MW_KIND.KNOT, 0.45)) i++;

    const barAngle = Math.PI - (MW.BAR_ANGLE_DEG * Math.PI) / 180; // direction of the near end from the centre
    const bc = Math.cos(barAngle), bs = Math.sin(barAngle);
    for (let i = 0; i < counts.bar; i++) {
      let along;
      do { along = 0.5 * MW.BAR_HALF_LENGTH * gauss(); } while (Math.abs(along) > MW.BAR_HALF_LENGTH);
      const across = 1.9 * gauss();
      pushXY(along * bc - across * bs, along * bs + across * bc, 1.1 * gauss(), MW_KIND.BAR);
    }
    for (let i = 0; i < counts.bulge; i++) {
      pushXY(3.3 * gauss(), 2.9 * gauss(), 2.2 * gauss(), MW_KIND.BULGE);
    }
    for (let i = 0; i < counts.coreHaze; i++) {
      pushXY(2.6 * gauss(), 2.4 * gauss(), 1.6 * gauss(), MW_KIND.CORE_HAZE);
    }
    return { positions, kinds };
  }

  /**
   * Local level of detail: the same schematic density sampled inside a ball
   * around the Sun, concentrated towards the Sun (number density ~ 1/r^2) so
   * that a closer view still finds points. Returns Sun-centred ecliptic
   * positions [kly] and each point's distance fraction r/radius, which the
   * view uses to size points so the projected brightness stays even.
   */
  function buildMilkyWayLocal(radiusKly, count, seed) {
    const rand = mulberry32(seed);
    const positions = new Float32Array(count * 3);
    const fractions = new Float32Array(count);
    const p = [0, 0, 0];
    // Normalise by the density on the nearest arm crest so acceptance is not vanishing.
    const norm = 1.6 * Math.exp(-(MW.SUN_R - radiusKly) / MW.DISK_SCALE);
    let n = 0, guard = 0;
    while (n < count && guard++ < count * 400) {
      const f = Math.max(rand(), 1e-4);
      const r = radiusKly * f;
      const zc = 2 * rand() - 1, th = 2 * Math.PI * rand(), s = Math.sqrt(1 - zc * zc);
      const xg = r * s * Math.cos(th), yg = r * s * Math.sin(th), zg = r * zc;
      const keep = (milkyWayDensity(xg, yg, zg) / norm) * (1 - smoothstep(0.7, 1, f));
      if (rand() > keep) continue;
      fromGalactic(xg, yg, zg, p);
      positions[n * 3] = p[0]; positions[n * 3 + 1] = p[1]; positions[n * 3 + 2] = p[2];
      fractions[n++] = f;
    }
    return { positions: positions.subarray(0, n * 3), fractions: fractions.subarray(0, n), radiusKly };
  }

  // --- schematic: large-scale haze ------------------------------------------
  /**
   * Illustrative haze inside the observable universe [Gly], Sun-centred.
   * It only suggests that matter continues where no survey point is drawn;
   * the mottling is exaggerated, fades with distance and stops being
   * structure-like well before the horizon. The outermost points form a thin
   * translucent rim so the limit reads as a sphere, not a surface.
   */
  function buildCosmicHaze(options) {
    const o = options || {};
    const rand = mulberry32(o.seed == null ? 465 : o.seed);
    const R = HORIZON_RADIUS_LY / 1e9;
    const hazeCount = o.haze == null ? 15000 : o.haze;
    const rimCount = o.rim == null ? 2600 : o.rim;
    const positions = new Float32Array((hazeCount + rimCount) * 3);
    const kinds = new Uint8Array(hazeCount + rimCount);
    let n = 0;
    function direction() {
      const z = 2 * rand() - 1, th = 2 * Math.PI * rand(), s = Math.sqrt(1 - z * z);
      return [s * Math.cos(th), s * Math.sin(th), z];
    }
    while (n < hazeCount) {
      const r = R * Math.cbrt(rand());
      const d = direction();
      const x = d[0] * r, y = d[1] * r, z = d[2] * r;
      const a = 1 - Math.abs(2 * valueNoise3(x / 7 + 11, y / 7 + 5, z / 7 + 3, 1701) - 1);
      const b = 1 - Math.abs(2 * valueNoise3(x / 3.1, y / 3.1, z / 3.1, 4242) - 1);
      const web = Math.pow(0.6 * a + 0.4 * b, 3) * 2.4;
      const contrast = 1 - 0.8 * smoothstep(0.3 * R, 0.85 * R, r);
      const keep = (1 - contrast) * 0.45 + contrast * Math.min(1, web);
      if (rand() > keep * (1 - smoothstep(0.93 * R, R, r))) continue;
      positions[n * 3] = x; positions[n * 3 + 1] = y; positions[n * 3 + 2] = z;
      kinds[n++] = WEB_KIND.HAZE;
    }
    for (let i = 0; i < rimCount; i++) {
      const u = rand();
      const r = R * (1 - 0.07 * u * u);
      const d = direction();
      positions[n * 3] = d[0] * r; positions[n * 3 + 1] = d[1] * r; positions[n * 3 + 2] = d[2] * r;
      kinds[n++] = WEB_KIND.RIM;
    }
    return { positions, kinds };
  }

  const api = {
    LY_KM,
    AU_PER_LY,
    HORIZON_RADIUS_LY,
    SUN_GALACTOCENTRIC_LY,
    MILKY_WAY_DISK_RADIUS_LY,
    KUIPER,
    OORT,
    MW,
    MW_KIND,
    WEB_KIND,
    LANDMARK_KINDS,
    mulberry32,
    galacticBasis,
    fromGalactic,
    toGalactic,
    positionFromRaDec,
    galacticCenterLy,
    projectRows,
    landmarkList,
    survey,
    buildKuiperBelt,
    buildOortCloud,
    armRadius,
    armOffset,
    galactocentric,
    milkyWayDensity,
    buildMilkyWay,
    buildMilkyWayLocal,
    buildCosmicHaze,
  };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).atlas = api;
})(typeof self !== 'undefined' ? self : this);
