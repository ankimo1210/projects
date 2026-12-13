/*
 * Zoom ladder: one continuous camera distance from the planets to the
 * observable universe.
 *
 * The camera always orbits the Sun; only its distance changes. Scene units
 * stay those of scale.js (1 unit = displayed solar radius). Beyond the
 * planets the radial map continues without a step:
 *
 *   r <= LINEAR_FROM_AU   EARTH_ORBIT_UNITS * r^DISTANCE_EXPONENT (compressed)
 *   r >  LINEAR_FROM_AU   linear, FAR_UNITS_PER_AU per au
 *
 * LINEAR_FROM_AU (~93 au) is where the compressed map's slope equals the
 * scale already used for the Sun's travel, so value and slope both match and
 * everything farther out keeps true proportions.
 *
 * Distances this large never reach the GPU: each layer is drawn in its own
 * unit (au, ly, kly, Mly, Gly) with a matrix composed here in double
 * precision around a camera normalised to distance 1.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;
  const scale = isNode ? require('./scale.js') : root.SolarSim.scale;
  const atlas = isNode ? require('../model/atlas.js') : root.SolarSim.atlas;

  const FAR_UNITS_PER_AU = scale.DRIFT_UNITS_PER_AU;
  const LINEAR_FROM_AU = Math.pow(
    (scale.EARTH_ORBIT_UNITS * scale.DISTANCE_EXPONENT) / FAR_UNITS_PER_AU, 1 / (1 - scale.DISTANCE_EXPONENT));
  const LINEAR_FROM_UNITS = scale.orbitRadiusUnits(LINEAR_FROM_AU);
  const UNITS_PER_LY = FAR_UNITS_PER_AU * atlas.AU_PER_LY;
  const HORIZON_UNITS = atlas.HORIZON_RADIUS_LY * UNITS_PER_LY;

  /** Share of the smaller half-viewport that the horizon sphere may fill at full zoom-out. */
  const HORIZON_FILL = 0.8;

  function smoothstep(a, b, x) {
    const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }

  // --- radial map -----------------------------------------------------------
  /** Displayed distance from the Sun [scene units] of something r au away. */
  function radiusUnits(rAu) {
    if (rAu <= LINEAR_FROM_AU) return scale.orbitRadiusUnits(rAu);
    return LINEAR_FROM_UNITS + FAR_UNITS_PER_AU * (rAu - LINEAR_FROM_AU);
  }

  /** Inverse of radiusUnits. */
  function radiusAu(units) {
    if (units <= LINEAR_FROM_UNITS) return Math.pow(Math.max(units, 0) / scale.EARTH_ORBIT_UNITS, 1 / scale.DISTANCE_EXPONENT);
    return LINEAR_FROM_AU + (units - LINEAR_FROM_UNITS) / FAR_UNITS_PER_AU;
  }

  /** Heliocentric vector [au] -> scene units, direction kept. */
  function displayFromAu(helio, out) {
    const r = Math.hypot(helio[0], helio[1], helio[2]);
    const k = r > 0 ? radiusUnits(r) / r : 0;
    out[0] = helio[0] * k; out[1] = helio[1] * k; out[2] = helio[2] * k;
    return out;
  }

  // --- camera distance ------------------------------------------------------
  /** Half-extent of the view at the Sun's depth along the smaller screen dimension [scene units]. */
  function viewHalfUnits(dist, fovY, aspect) {
    return dist * Math.tan(fovY / 2) * Math.min(1, aspect);
  }

  /**
   * Camera distance at which a Sun-centred sphere's outline fills `fill` of
   * the smaller half-viewport. The outline of a sphere seen in perspective is
   * wider than its radius at the centre's depth; this accounts for that.
   */
  function fitDistance(radius, fovY, aspect, fill) {
    const q = fill * Math.tan(fovY / 2) * Math.min(1, aspect);
    return (radius * Math.sqrt(1 + q * q)) / q;
  }

  /** Outline of a Sun-centred sphere in NDC half-extents; null while the camera is inside it. */
  function sphereOutlineNdc(radius, dist, fovY, aspect) {
    if (!(dist > radius)) return null;
    const x = radius / dist;
    const t = x / Math.sqrt(1 - x * x) / Math.tan(fovY / 2);
    return { x: t / aspect, y: t };
  }

  function maxDistance(fovY, aspect) {
    return fitDistance(HORIZON_UNITS, fovY, aspect, HORIZON_FILL);
  }

  /** 0 at minDist, 1 at maxDist, linear in log distance. */
  function fractionFromDist(dist, minDist, maxDist) {
    const t = Math.log(dist / minDist) / Math.log(maxDist / minDist);
    return Math.min(1, Math.max(0, t));
  }

  function distFromFraction(t, minDist, maxDist) {
    return minDist * Math.pow(maxDist / minDist, Math.min(1, Math.max(0, t)));
  }

  // --- regions and milestones -----------------------------------------------
  /*
   * A region names what the current view mostly shows. `untilUnits` is the
   * view half-extent (viewHalfUnits) below which the name applies; `fitUnits`
   * is the Sun-centred radius its rail stop frames.
   */
  const AU = (v) => radiusUnits(v);
  const LY = (v) => v * UNITS_PER_LY;
  const REGIONS = Object.freeze([
    { id: 'solar', nameJa: '太陽系', railJa: '太陽系', untilUnits: 60, fitUnits: null,
      note: '' },
    { id: 'outskirts', nameJa: '太陽系の外縁', railJa: '外縁', untilUnits: 620, fitUnits: AU(160),
      note: 'カイパーベルトの点は模式図。約93 auより外は距離を圧縮していません。' },
    { id: 'oort', nameJa: 'オールトの雲（仮説）', railJa: 'オールトの雲', untilUnits: LY(2.4), fitUnits: AU(105000),
      note: 'オールトの雲は直接観測されていない仮説です。点は想定される広がりを示す模式図。' },
    { id: 'stars', nameJa: '近くの恒星', railJa: '近くの恒星', untilUnits: LY(900), fitUnits: LY(14),
      note: '点は恒星カタログ（Hipparcos）の抜粋。実測の方向と距離に置いています。' },
    { id: 'neighborhood', nameJa: '天の川銀河の中（太陽の周辺）', railJa: null, untilUnits: LY(9000), fitUnits: null,
      note: '青く淡い粒は星の分布の模式図。実測の恒星は太陽のまわりだけです。' },
    { id: 'milkyway', nameJa: '天の川銀河', railJa: '天の川銀河', untilUnits: LY(260000), fitUnits: LY(55000),
      note: '渦状腕・棒・バルジの形は模式図。太陽は中心から約2.6万光年。' },
    { id: 'localgroup', nameJa: '局所銀河群', railJa: '局所銀河群', untilUnits: LY(1.5e7), fitUnits: LY(3.6e6),
      note: '名前のある銀河の位置は実測、印の大きさは記号です。' },
    { id: 'galaxies', nameJa: '近傍の銀河の分布', railJa: '銀河の分布', untilUnits: LY(2.4e9), fitUnits: LY(5.2e8),
      note: '点は銀河サーベイ（2MRS）の抜粋。天の川に隠れる方向は欠けています。' },
    { id: 'universe', nameJa: '観測可能な宇宙', railJa: '観測可能な宇宙', untilUnits: Infinity, fitUnits: HORIZON_UNITS,
      note: '点線は地球から観測できる範囲の上限。淡いもやは模式図です。' },
  ].map(Object.freeze));

  function regionAt(viewHalf) {
    for (const r of REGIONS) if (viewHalf < r.untilUnits) return r;
    return REGIONS[REGIONS.length - 1];
  }

  /**
   * Rail stops for the current viewport: [{ id, nameJa, dist }], nearest first.
   * The first stop is the solar system (the caller's home distance), the last
   * is the full observable sphere at maxDist.
   */
  function milestones(fovY, aspect, homeDist, maxDist) {
    const out = [];
    for (const r of REGIONS) {
      if (!r.railJa) continue;
      let dist;
      if (r.id === 'solar') dist = homeDist;
      else if (r.id === 'universe') dist = maxDist;
      else dist = Math.min(maxDist, fitDistance(r.fitUnits, fovY, aspect, 0.82));
      out.push({ id: r.id, nameJa: r.railJa, dist });
    }
    return out;
  }

  // --- layers ---------------------------------------------------------------
  const LOCAL_LODS_KLY = Object.freeze([2, 12]);
  const GALAXY_RECENTER = Object.freeze([8.9, 9.4, 9.9, 10.6]); // log10(dist) window

  function windowAt(x, inA, inB, outA, outB) {
    const rise = inA == null ? 1 : smoothstep(inA, inB, x);
    const fall = outA == null ? 1 : 1 - smoothstep(outA, outB, x);
    return rise * fall;
  }

  /**
   * Opacity of every layer at a camera distance. All windows are smooth in
   * log distance and overlap, so neighbouring layers cross-fade and no span
   * of the journey is empty. `extent.starsLy` is the radius that holds most
   * of the star sample (it decides when that sample has shrunk to a speck).
   */
  function layerOpacities(dist, extent) {
    const x = Math.log10(dist);
    const starsLy = extent && extent.starsLy > 0 ? extent.starsLy : 60;
    const starsOut = Math.max(6.2, Math.log10(starsLy * UNITS_PER_LY) + 1.3);
    const lod = LOCAL_LODS_KLY.map((kly) => {
      const c = Math.log10(kly * 1000 * UNITS_PER_LY);
      return windowAt(x, c - 1.1, c - 0.5, c + 0.1, c + 0.6);
    });
    return {
      solar: windowAt(x, null, null, 3.0, 3.9), // planets, trails, drifting specks
      solarShift: windowAt(x, null, null, 1.9, 3.0), // the off-centre framing of the close-up
      sky: windowAt(x, null, null, 3.4, 4.8), // decorative background stars
      sunMarker: windowAt(x, 2.2, 2.9, null, null),
      kuiper: windowAt(x, 1.85, 2.3, 3.3, 4.0),
      oort: windowAt(x, 2.5, 3.3, 6.0, 6.9),
      stars: windowAt(x, 3.5, 4.5, starsOut, starsOut + 1.1),
      local0: lod[0],
      local1: lod[1],
      milkyWay: windowAt(x, 7.9, 8.6, 11.0, 11.9),
      galaxies: windowAt(x, 9.6, 10.5, null, null),
      quasars: windowAt(x, 11.9, 12.9, null, null),
      haze: windowAt(x, 13.3, 14.2, null, null),
      horizon: windowAt(x, 13.9, 14.6, null, null),
      galaxyRecenter: windowAt(x, GALAXY_RECENTER[0], GALAXY_RECENTER[1], GALAXY_RECENTER[2], GALAXY_RECENTER[3]),
    };
  }

  /** Layers that put something on screen (used to check that no zoom level is blank). */
  const CONTENT_LAYERS = Object.freeze([
    'solar', 'kuiper', 'oort', 'stars', 'local0', 'local1', 'milkyWay', 'galaxies', 'quasars', 'haze',
  ]);

  /**
   * Column-major 4x4 for one layer: position in layer units -> clip space of
   * a camera normalised to distance 1 from the Sun.
   *   eyeN   unit vector from the Sun to the camera
   *   s      scene units per layer unit, divided by the camera distance
   * Depth is flattened to 0 (layers are blended, not depth-tested); clip w is
   * the normalised depth, 1 at the Sun.
   */
  function layerMatrix(out, eyeN, fovY, aspect, shiftX, shiftY, s) {
    const f = 1 / Math.tan(fovY / 2), a = f / aspect;
    let rx = -eyeN[1], ry = eyeN[0];
    const rl = Math.hypot(rx, ry) || 1;
    rx /= rl; ry /= rl; // right = up x eye (z up), no z component
    const ux = eyeN[1] * 0 - eyeN[2] * ry, uy = eyeN[2] * rx - eyeN[0] * 0, uz = eyeN[0] * ry - eyeN[1] * rx;
    out[0] = (a * rx - shiftX * eyeN[0]) * s; out[4] = (a * ry - shiftX * eyeN[1]) * s; out[8] = (-shiftX * eyeN[2]) * s; out[12] = shiftX;
    out[1] = (f * ux - shiftY * eyeN[0]) * s; out[5] = (f * uy - shiftY * eyeN[1]) * s; out[9] = (f * uz - shiftY * eyeN[2]) * s; out[13] = shiftY;
    out[2] = 0; out[6] = 0; out[10] = 0; out[14] = 0;
    out[3] = -eyeN[0] * s; out[7] = -eyeN[1] * s; out[11] = -eyeN[2] * s; out[15] = 1;
    return out;
  }

  /** out = [ndcX, ndcY, w] of a point given in layer units; w <= 0 means behind the camera. */
  function projectPoint(out, m, p) {
    const w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15];
    out[0] = (m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12]) / w;
    out[1] = (m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13]) / w;
    out[2] = w;
    return out;
  }

  // --- Japanese readouts ----------------------------------------------------
  function trimNumber(v, digits) {
    const s = v.toPrecision(digits);
    const n = Number(s);
    return n >= 1000 ? Math.round(n).toLocaleString('en-US') : String(n);
  }

  /** Length in readable Japanese units: au, 光年, 万光年, 億光年. */
  function formatLengthJa(au, digits) {
    const d = digits || 2;
    if (au < 9500) return trimNumber(au, d) + ' au';
    const ly = au / atlas.AU_PER_LY;
    if (ly < 9500) return trimNumber(ly, d) + ' 光年';
    if (ly < 9.5e7) return trimNumber(ly / 1e4, d) + ' 万光年';
    return trimNumber(ly / 1e8, d) + ' 億光年';
  }

  const BAR_STEPS = (() => {
    const steps = [];
    const lead = [1, 2, 5];
    for (let e = 0; e <= 3; e++) for (const m of lead) steps.push({ au: m * Math.pow(10, e), labelJa: (m * Math.pow(10, e)).toLocaleString('en-US') + ' au' });
    for (let e = -1; e <= 10; e++) {
      for (const m of lead) {
        const ly = m * Math.pow(10, e);
        if (ly > 2e10) continue;
        let labelJa;
        if (ly >= 1e8) labelJa = Math.round(ly / 1e8).toLocaleString('en-US') + '億光年';
        else if (ly >= 1e4) labelJa = Math.round(ly / 1e4).toLocaleString('en-US') + '万光年';
        else labelJa = (e < 0 ? ly.toFixed(1) : Math.round(ly).toLocaleString('en-US')) + '光年';
        steps.push({ au: ly * atlas.AU_PER_LY, labelJa });
      }
    }
    return Object.freeze(steps.sort((p, q) => p.au - q.au).map(Object.freeze));
  })();

  /** Below this view half-extent the screen still shows the compressed zone, where a ruler would mislead. */
  const BAR_MIN_VIEW_UNITS = 900;
  /** Closer still, perspective and the enlarged bodies make any single length meaningless. */
  const RANGE_MIN_VIEW_UNITS = REGIONS[0].untilUnits;

  /**
   * Scale readout for the current view.
   *   { kind: 'bar', px, labelJa }  a ruler of a round length (true proportions)
   *   { kind: 'range', labelJa }    how far from the Sun the view reaches (compressed distances)
   *   { kind: 'note', labelJa }     close-up: sizes and distances are illustrative
   * pxPerUnit: CSS px per scene unit at the Sun's depth.
   */
  function scaleReadout(viewHalf, pxPerUnit, maxBarPx) {
    if (viewHalf < RANGE_MIN_VIEW_UNITS) return { kind: 'note', labelJa: '大きさと距離は模式表示' };
    if (viewHalf < BAR_MIN_VIEW_UNITS) {
      return { kind: 'range', labelJa: '端まで約 ' + formatLengthJa(radiusAu(viewHalf)) + '（距離は圧縮表示）' };
    }
    let best = BAR_STEPS[0];
    for (const step of BAR_STEPS) {
      if (step.au * FAR_UNITS_PER_AU * pxPerUnit <= maxBarPx) best = step;
      else break;
    }
    return { kind: 'bar', px: best.au * FAR_UNITS_PER_AU * pxPerUnit, labelJa: best.labelJa };
  }

  /** Numbers quoted in the on-screen legend. */
  function legendFacts() {
    const s = atlas.survey();
    const count = (n) => n.toLocaleString('en-US');
    return {
      linearFromAu: Math.round(LINEAR_FROM_AU),
      oortOuterLy: (atlas.OORT.OUTER_AU / atlas.AU_PER_LY).toFixed(1),
      sunGalactocentricJa: formatLengthJa(atlas.SUN_GALACTOCENTRIC_LY * atlas.AU_PER_LY),
      diskDiameterJa: formatLengthJa(2 * atlas.MILKY_WAY_DISK_RADIUS_LY * atlas.AU_PER_LY),
      horizonRadiusJa: formatLengthJa(atlas.HORIZON_RADIUS_LY * atlas.AU_PER_LY, 3),
      horizonDiameterJa: formatLengthJa(2 * atlas.HORIZON_RADIUS_LY * atlas.AU_PER_LY, 3),
      starCount: count(s.stars.count),
      galaxyCount: count(s.galaxies.count),
      quasarCount: count(s.quasars.count),
    };
  }

  const api = {
    FAR_UNITS_PER_AU,
    LINEAR_FROM_AU,
    LINEAR_FROM_UNITS,
    UNITS_PER_LY,
    HORIZON_UNITS,
    HORIZON_FILL,
    REGIONS,
    LOCAL_LODS_KLY,
    CONTENT_LAYERS,
    BAR_STEPS,
    BAR_MIN_VIEW_UNITS,
    RANGE_MIN_VIEW_UNITS,
    smoothstep,
    radiusUnits,
    radiusAu,
    displayFromAu,
    viewHalfUnits,
    fitDistance,
    sphereOutlineNdc,
    maxDistance,
    fractionFromDist,
    distFromFraction,
    regionAt,
    milestones,
    layerOpacities,
    layerMatrix,
    projectPoint,
    formatLengthJa,
    scaleReadout,
    legendFacts,
  };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).zoom = api;
})(typeof self !== 'undefined' ? self : this);
