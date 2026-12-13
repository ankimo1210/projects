/*
 * Body catalog: physical constants and orbital data only (no presentation).
 *
 * Planet elements: NASA/JPL "Approximate Positions of the Planets", Table 1
 * (Keplerian elements and rates, J2000 ecliptic, valid 1800 AD - 2050 AD).
 *   https://ssd.jpl.nasa.gov/planets/approx_pos.html
 * Each element is [value at J2000, rate per Julian century].
 *   a    semi-major axis [au]
 *   e    eccentricity
 *   I    inclination [deg]
 *   L    mean longitude [deg]
 *   peri longitude of perihelion [deg]
 *   node longitude of the ascending node [deg]
 *
 * Solar motion: NASA Sun facts quotes an average velocity of 720,000 km/h
 * (200 km/s) around the centre of the Milky Way.
 *   https://science.nasa.gov/sun/facts/
 * The direction is the direction of galactic rotation (l = 90 deg, b = 0 deg).
 *
 * North poles (ICRF right ascension / declination) follow the IAU WGCCRE
 * recommended values, rounded; they only orient the globes and Saturn's rings.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;

  const constants = Object.freeze({
    AU_KM: 149597870.7,
    DAYS_PER_YEAR: 365.25,
    DAYS_PER_CENTURY: 36525,
    SECONDS_PER_DAY: 86400,
    // J2000.0 = 2000-01-01 12:00 TT; the ~64 s TT-UTC offset is ignored.
    J2000_UNIX_MS: Date.UTC(2000, 0, 1, 12, 0, 0),
    OBLIQUITY_J2000_DEG: 23.4392911,
  });

  const sun = Object.freeze({
    id: 'sun',
    nameJa: '太陽',
    kind: 'star',
    radiusKm: 695700,
    northPole: { raDeg: 286.13, decDeg: 63.87 },
    galacticMotion: {
      speedKmPerS: 200,
      toward: { lonDeg: 90, latDeg: 0 }, // galactic longitude / latitude
    },
  });

  function planet(id, nameJa, radiusKm, northPole, a, e, I, L, peri, node) {
    return Object.freeze({
      id,
      nameJa,
      kind: 'planet',
      radiusKm,
      northPole,
      motion: { type: 'keplerian', elements: { a, e, I, L, peri, node } },
    });
  }

  const planets = Object.freeze([
    planet('mercury', '水星', 2439.7, { raDeg: 281.01, decDeg: 61.41 },
      [0.38709927, 0.00000037], [0.20563593, 0.00001906], [7.00497902, -0.00594749],
      [252.25032350, 149472.67411175], [77.45779628, 0.16047689], [48.33076593, -0.12534081]),
    planet('venus', '金星', 6051.8, { raDeg: 272.76, decDeg: 67.16 },
      [0.72333566, 0.00000390], [0.00677672, -0.00004107], [3.39467605, -0.00078890],
      [181.97909950, 58517.81538729], [131.60246718, 0.00268329], [76.67984255, -0.27769418]),
    // JPL lists the Earth-Moon barycentre; it stands in for the Earth here.
    planet('earth', '地球', 6371.0, { raDeg: 0.0, decDeg: 90.0 },
      [1.00000261, 0.00000562], [0.01671123, -0.00004392], [-0.00001531, -0.01294668],
      [100.46457166, 35999.37244981], [102.93768193, 0.32327364], [0.0, 0.0]),
    planet('mars', '火星', 3389.5, { raDeg: 317.68, decDeg: 52.89 },
      [1.52371034, 0.00001847], [0.09339410, 0.00007882], [1.84969142, -0.00813131],
      [-4.55343205, 19140.30268499], [-23.94362959, 0.44441088], [49.55953891, -0.29257343]),
    planet('jupiter', '木星', 69911, { raDeg: 268.06, decDeg: 64.50 },
      [5.20288700, -0.00011607], [0.04838624, -0.00013253], [1.30439695, -0.00183714],
      [34.39644051, 3034.74612775], [14.72847983, 0.21252668], [100.47390909, 0.20469106]),
    planet('saturn', '土星', 58232, { raDeg: 40.59, decDeg: 83.54 },
      [9.53667594, -0.00125060], [0.05386179, -0.00050991], [2.48599187, 0.00193609],
      [49.95424423, 1222.49362201], [92.59887831, -0.41897216], [113.66242448, -0.28867794]),
    planet('uranus', '天王星', 25362, { raDeg: 257.31, decDeg: -15.18 },
      [19.18916464, -0.00196176], [0.04725744, -0.00004397], [0.77263783, -0.00242939],
      [313.23810451, 428.48202785], [170.95427630, 0.40805281], [74.01692503, 0.04240589]),
    planet('neptune', '海王星', 24622, { raDeg: 299.36, decDeg: 43.46 },
      [30.06992276, 0.00026291], [0.00859048, 0.00005105], [1.77004347, 0.00035372],
      [-55.12002969, 218.45945325], [44.96476227, -0.32241464], [131.78422574, -0.00508664]),
  ]);

  const api = { constants, sun, planets };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).catalog = api;
})(typeof self !== 'undefined' ? self : this);
