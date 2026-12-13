/* Application glue: simulation state, per-frame scene assembly, Japanese UI. */
(function (root) {
  'use strict';
  const ns = root.SolarSim;
  const { catalog, orbits, frames, trails, scale, appearance, mat4, atlas, zoom } = ns;
  const { SimClock, daysFromDate, dateFromDays } = ns.clock;
  const { OrbitCamera, easeInOut } = ns.camera;
  const FRAME = frames.FRAME;

  const SPEEDS = [
    { daysPerSecond: 1, label: '1日/秒' },
    { daysPerSecond: 7, label: '7日/秒' },
    { daysPerSecond: 30, label: '30日/秒' },
    { daysPerSecond: 120, label: '120日/秒' },
    { daysPerSecond: 365.25, label: '1年/秒' },
    { daysPerSecond: 1826.25, label: '5年/秒' },
    { daysPerSecond: 3652.5, label: '10年/秒' },
  ];
  const DEFAULT_SPEED_INDEX = 2;

  const FOV_Y = (50 * Math.PI) / 180;
  const NEAR = 0.1;
  const FAR = 3000;
  const MAX_PIXEL_RATIO = 2;
  const MAX_FRAME_SECONDS = 0.25; // cap for camera easing steps only; the clock runs on real elapsed time
  const SWITCH_SECONDS = 1.6;
  const MIN_PLANET_PX = 2.2; // CSS px; distant planets stay visible as small discs
  const TRAIL_HALF_WIDTH_PX = 0.6;
  const LABEL_INSET_PX = 6; // CSS px; labels of on-screen bodies stay this far inside the canvas
  const MAX_LABEL_ORBITS_PER_SECOND = 2.5;
  const DEG = Math.PI / 180;

  // --- zoom ladder ----------------------------------------------------------
  const CLOSEUP_MAX_DIST = ns.camera.LIMITS.maxDist; // past this, the clip planes scale with the distance
  const SUN_DRAW_MAX_DIST = 2e4; // beyond: the globe is far below a pixel and float32 eye positions get coarse
  const PLANET_LABEL_MAX_DIST = 700;
  const COSMIC_ENTER_LOG = 3.45, COSMIC_LEAVE_LOG = 3.35; // log10(dist): time controls give way to the map
  const MARKER_STRIDE = ns.atlasRenderer.STRIDE;
  const survey = atlas.survey();
  const extent = { starsLy: survey.stars.quantile(0.9) };
  const galacticCenterLy = atlas.galacticCenterLy([0, 0, 0]);
  const clampNumber = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  const $ = (id) => document.getElementById(id);
  const canvas = $('scene');

  // --- bodies ---------------------------------------------------------------
  function basisFromPole(northPole) {
    const pole = frames.eclipticFromRaDec(northPole.raDeg, northPole.decDeg, [0, 0, 0]);
    let ex = [-pole[1], pole[0], 0]; // z x pole
    let l = Math.hypot(ex[0], ex[1]);
    if (l < 1e-6) { ex = [1, 0, 0]; l = 1; }
    ex = [ex[0] / l, ex[1] / l, 0];
    const ey = [
      pole[1] * ex[2] - pole[2] * ex[1],
      pole[2] * ex[0] - pole[0] * ex[2],
      pole[0] * ex[1] - pole[1] * ex[0],
    ];
    return new Float32Array([ex[0], ex[1], ex[2], ey[0], ey[1], ey[2], pole[0], pole[1], pole[2]]);
  }

  function mixWhite(tint, amount) {
    return new Float32Array(tint.map((c) => 1 + (c - 1) * amount));
  }

  const sunView = {
    body: catalog.sun,
    center: new Float32Array(3),
    radius: scale.SUN_RADIUS_UNITS,
    basis: basisFromPole(catalog.sun.northPole),
    spin: 0,
    stepDays: scale.trailStepDays(catalog.sun),
    trailColor: mixWhite(appearance.sun.tint, 0.8),
    range: { first: 0, count: 0, color: null },
  };
  sunView.range.color = sunView.trailColor;

  const planetViews = catalog.planets.map((body, i) => {
    const look = appearance[body.id];
    const view = {
      body,
      look,
      center: new Float32Array(3),
      trueRadius: scale.bodyRadiusUnits(body),
      radius: 0,
      basis: basisFromPole(body.northPole),
      spin: 0,
      spinPhase: i * 1.37,
      stepDays: scale.trailStepDays(body),
      periodDays: orbits.siderealPeriodDays(body.motion.elements),
      range: { first: 0, count: 0, color: mixWhite(look.tint, 0.45) },
      label: null,
      labelWidth: 0,
      depth: 0,
    };
    return view;
  });
  const trailViews = [sunView].concat(planetViews);

  // --- labels ---------------------------------------------------------------
  const labelLayer = $('labels');
  for (const pv of planetViews) {
    const el = document.createElement('span');
    el.className = 'label';
    el.textContent = pv.body.nameJa;
    const t = pv.look.tint;
    el.style.color = `rgb(${t.map((c) => Math.round(255 * (1 + (c - 1) * 0.55))).join(',')})`;
    labelLayer.appendChild(el);
    pv.label = el;
  }

  // --- state ----------------------------------------------------------------
  const clock = new SimClock({
    tDays: daysFromDate(new Date()),
    daysPerSecond: SPEEDS[DEFAULT_SPEED_INDEX].daysPerSecond,
  });
  let speedIndex = DEFAULT_SPEED_INDEX;
  let frame = FRAME.GALACTIC;
  let blendLinear = 1; // 1 = galactic, 0 = heliocentric
  let animSeconds = 0; // drives cosmetic motion (surface, spin); stops while paused
  let userMovedCamera = false;
  const reducedMotion = root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const driftDir = (() => {
    const v = frames.sunVelocity();
    const l = Math.hypot(v[0], v[1], v[2]);
    return [v[0] / l, v[1] / l, v[2] / l];
  })();
  const driftLon = Math.atan2(driftDir[1], driftDir[0]);

  let viewW = 1, viewH = 1, pixelRatio = 1;

  function defaultPoses() {
    const aspect = viewW / viewH;
    const halfMin = Math.atan(Math.tan(FOV_Y / 2) * Math.min(1, aspect));
    const fit = scale.orbitRadiusUnits(9.54) * 1.12; // out to Saturn; zoom out for the ice giants
    return {
      // Looking from behind and beside the Sun's path: the Sun heads up-right and away.
      [FRAME.GALACTIC]: { yaw: driftLon - 125 * DEG, pitch: 12 * DEG, dist: aspect < 1 ? 16 : 12.5 },
      [FRAME.HELIOCENTRIC]: { yaw: driftLon - 125 * DEG, pitch: (aspect < 1 ? 55 : 38) * DEG, dist: Math.min(110, fit / Math.tan(halfMin)) },
    };
  }

  /** Where the Sun sits on screen in the galactic view (NDC); centred in the heliocentric view. */
  function lensShift(blend) {
    const portrait = viewW < viewH;
    return [blend * (portrait ? 0.08 : 0.2), blend * (portrait ? 0.4 : 0.3)];
  }

  let renderer;
  try {
    renderer = ns.renderer.createRenderer(canvas, {
      maxTrailVertices: trailViews.length * scale.TRAIL.MAX_SAMPLES * 2,
    });
  } catch (err) {
    $('fallback').hidden = false;
    document.documentElement.dataset.status = 'error';
    document.documentElement.dataset.error = String(err && err.message);
    return;
  }

  function resize() {
    pixelRatio = Math.min(root.devicePixelRatio || 1, MAX_PIXEL_RATIO);
    viewW = Math.max(1, canvas.clientWidth);
    viewH = Math.max(1, canvas.clientHeight);
    const w = Math.round(viewW * pixelRatio), h = Math.round(viewH * pixelRatio);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
  }
  resize();

  let poses = defaultPoses();
  const camera = new OrbitCamera(poses[frame]);
  let maxDist = 0;
  /** The far limit frames the whole observable sphere, so it follows the viewport shape. */
  function applyZoomLimits() {
    const atEnd = maxDist > 0 && camera.dist >= maxDist * 0.999;
    maxDist = zoom.maxDistance(FOV_Y, viewW / viewH);
    camera.setLimits({ maxDist });
    if (atEnd) camera.setDist(maxDist);
  }
  applyZoomLimits();
  camera.attach(canvas);
  camera.onUserInput = () => {
    userMovedCamera = true;
    setAboutOpen(false);
  };

  root.addEventListener('resize', () => {
    resize();
    applyZoomLimits();
    if (!userMovedCamera) {
      poses = defaultPoses();
      camera.set(poses[frame]);
    }
    layoutRail();
    measureUi();
  });

  // --- scene assembly -------------------------------------------------------
  const MAX = scale.TRAIL.MAX_SAMPLES;
  const STRIDE = ns.renderer.TRAIL_STRIDE;
  const sampleTimesBuf = new Float64Array(MAX);
  const samplePoints = new Float32Array(MAX * 3);
  const trailData = new Float32Array(trailViews.length * MAX * 2 * STRIDE);
  const helio = [0, 0, 0];
  const point = [0, 0, 0];

  const view = mat4.create(), proj = mat4.create(), viewProj = mat4.create();
  const viewRot = mat4.create(), viewProjRot = mat4.create();
  const eye = new Float32Array(3);
  const clip = [0, 0, 0, 0];
  const eyeN = [1, 0, 0]; // unit vector Sun -> camera, double precision
  const matUnits = new Float64Array(16), matLy = new Float64Array(16); // scene units / light-years -> clip
  const ndc = [0, 0, 0];
  let opacities = zoom.layerOpacities(camera.dist, extent);
  const view2 = { shiftX: 0, shiftY: 0, viewHalf: 1, outline: null };

  const scene = {
    width: 1, height: 1, pixelRatio: 1,
    viewProj, viewProjRot, eye,
    right: new Float32Array(3), up: new Float32Array(3),
    time: 0,
    sun: sunView,
    planets: planetViews,
    trails: { data: trailData, vertexCount: 0, ranges: trailViews.map((t) => t.range), halfWidthPx: 1 },
    dust: { offset: new Float32Array(3), streak: new Float32Array(3), alpha: 0 },
    solar: 1, sunVisible: true, skyFade: 1,
    atlas: {
      eyeN, fovY: FOV_Y, aspect: 1, shiftX: 0, shiftY: 0, dist: 1, focalPx: 1, pixelRatio: 1,
      opacities: null,
      ring: { opacity: 0, radiusX: 0, radiusY: 0, centerX: 0, centerY: 0 },
      markers: { data: new Float32Array(ns.atlasRenderer.MAX_MARKERS * MARKER_STRIDE), count: 0 },
    },
  };

  function buildTrails(tNow, blend, fade) {
    let v = 0;
    for (const tv of trailViews) {
      const windowDays = scale.trailWindowDays(tv.body, blend);
      const n = trails.sampleTimes(tNow, windowDays, tv.stepDays, MAX, sampleTimesBuf);
      for (let i = 0; i < n; i++) {
        orbits.positionOf(tv.body, sampleTimesBuf[i], helio);
        scale.displayPosition(helio, sampleTimesBuf[i], tNow, blend, point);
        samplePoints[i * 3] = point[0];
        samplePoints[i * 3 + 1] = point[1];
        samplePoints[i * 3 + 2] = point[2];
      }
      const opacity = (tv === sunView ? 0.55 * blend : 0.82) * fade;
      tv.range.first = v;
      for (let i = 0; i < n; i++) {
        const a = i * 3, p = Math.max(i - 1, 0) * 3, q = Math.min(i + 1, n - 1) * 3;
        const age = windowDays > 0 ? (tNow - sampleTimesBuf[i]) / windowDays : 0;
        const alpha = opacity * scale.trailAlpha(age, blend);
        for (let side = -1; side <= 1; side += 2) {
          const o = v * STRIDE;
          trailData[o] = samplePoints[a]; trailData[o + 1] = samplePoints[a + 1]; trailData[o + 2] = samplePoints[a + 2];
          trailData[o + 3] = samplePoints[p]; trailData[o + 4] = samplePoints[p + 1]; trailData[o + 5] = samplePoints[p + 2];
          trailData[o + 6] = samplePoints[q]; trailData[o + 7] = samplePoints[q + 1]; trailData[o + 8] = samplePoints[q + 2];
          trailData[o + 9] = side;
          trailData[o + 10] = alpha;
          v++;
        }
      }
      tv.range.count = v - tv.range.first;
    }
    scene.trails.vertexCount = v;
  }

  function buildScene(blend) {
    const tNow = clock.tDays;
    scene.width = canvas.width;
    scene.height = canvas.height;
    scene.pixelRatio = pixelRatio;
    scene.time = animSeconds % 4000;
    scene.trails.halfWidthPx = TRAIL_HALF_WIDTH_PX * pixelRatio;

    const dist = camera.dist, aspect = viewW / viewH;
    opacities = zoom.layerOpacities(dist, extent);
    const cp = Math.cos(camera.pitch);
    eyeN[0] = cp * Math.cos(camera.yaw); eyeN[1] = cp * Math.sin(camera.yaw); eyeN[2] = Math.sin(camera.pitch);

    // Framing: the close-up keeps the Sun off-centre; farther out it slides to the
    // centre, and around the Milky Way's scale the view leans towards the galactic centre.
    const shift = lensShift(blend);
    let shiftX = shift[0] * opacities.solarShift, shiftY = shift[1] * opacities.solarShift;
    if (opacities.galaxyRecenter > 0) {
      zoom.layerMatrix(matLy, eyeN, FOV_Y, aspect, 0, 0, zoom.UNITS_PER_LY / dist);
      zoom.projectPoint(ndc, matLy, galacticCenterLy);
      if (ndc[2] > 0.05) {
        shiftX -= 0.9 * opacities.galaxyRecenter * clampNumber(ndc[0], -0.75, 0.75);
        shiftY -= 0.9 * opacities.galaxyRecenter * clampNumber(ndc[1], -0.75, 0.75);
      }
    }
    zoom.layerMatrix(matUnits, eyeN, FOV_Y, aspect, shiftX, shiftY, 1 / dist);
    zoom.layerMatrix(matLy, eyeN, FOV_Y, aspect, shiftX, shiftY, zoom.UNITS_PER_LY / dist);
    view2.shiftX = shiftX; view2.shiftY = shiftY;
    view2.viewHalf = zoom.viewHalfUnits(dist, FOV_Y, aspect);
    view2.outline = zoom.sphereOutlineNdc(zoom.HORIZON_UNITS, dist, FOV_Y, aspect);

    scene.solar = opacities.solar;
    scene.sunVisible = dist < SUN_DRAW_MAX_DIST;
    scene.skyFade = opacities.sky;
    const a = scene.atlas;
    a.aspect = aspect; a.shiftX = shiftX; a.shiftY = shiftY; a.dist = dist;
    a.focalPx = (canvas.height / 2) / Math.tan(FOV_Y / 2);
    a.pixelRatio = pixelRatio;
    a.opacities = opacities;
    const outline = view2.outline;
    // The outline only exists from outside the sphere; it enters from beyond the screen edge.
    a.ring.opacity = outline ? opacities.horizon * 0.9 : 0;
    if (outline) {
      a.ring.radiusX = outline.x; a.ring.radiusY = outline.y;
      a.ring.centerX = shiftX; a.ring.centerY = shiftY;
    }

    camera.eye(eye);
    const clipScale = Math.max(1, dist / CLOSEUP_MAX_DIST);
    mat4.lookAt(view, eye, [0, 0, 0], [0, 0, 1]);
    mat4.perspective(proj, FOV_Y, aspect, NEAR * clipScale, FAR * clipScale, shiftX, shiftY);
    mat4.multiply(viewProj, proj, view);
    viewRot.set(view);
    viewRot[12] = 0; viewRot[13] = 0; viewRot[14] = 0;
    mat4.multiply(viewProjRot, proj, viewRot);
    scene.right[0] = view[0]; scene.right[1] = view[4]; scene.right[2] = view[8];
    scene.up[0] = view[1]; scene.up[1] = view[5]; scene.up[2] = view[9];

    const focalPx = (viewH / 2) / Math.tan(FOV_Y / 2); // CSS px at unit depth
    sunView.spin = animSeconds * 0.02;
    for (const pv of planetViews) {
      orbits.positionOf(pv.body, tNow, helio);
      scale.displayPosition(helio, tNow, tNow, blend, point);
      pv.center[0] = point[0]; pv.center[1] = point[1]; pv.center[2] = point[2];
      mat4.transformPoint(clip, viewProj, point);
      pv.depth = clip[3];
      // The minimum disc size is a close-up aid; it lets go as the system shrinks to a point.
      pv.radius = Math.max(pv.trueRadius, clip[3] > 0 ? (MIN_PLANET_PX * opacities.solar * clip[3]) / focalPx : 0);
      pv.spin = pv.spinPhase + animSeconds * 0.12; // decorative, not the true rotation rate
    }

    if (opacities.solar > 0.004) buildTrails(tNow, blend, opacities.solar);
    else {
      for (const tv of trailViews) tv.range.count = 0;
      scene.trails.vertexCount = 0;
    }

    // Dust rests in the galactic frame: it slides past opposite to the Sun's travel.
    const travelled = scale.driftUnitsPerDay() * tNow;
    const box = ns.renderer.DUST_BOX;
    const streak = clock.paused ? 0.1
      : Math.min(7, Math.max(0.1, scale.driftUnitsPerDay() * clock.daysPerSecond * 0.05));
    for (let k = 0; k < 3; k++) {
      scene.dust.offset[k] = (((driftDir[k] * travelled) % box) + box) % box;
      scene.dust.streak[k] = driftDir[k] * streak;
    }
    // The specks fill a small box around the Sun; from far away it would show as a cube.
    scene.dust.alpha = 0.34 * blend * opacities.solar * (1 - zoom.smoothstep(2.0, 2.6, Math.log10(dist)));
  }

  // --- labels and readouts --------------------------------------------------
  // Labels yield to the controls so names never sit under a button or the date.
  let uiRects = [];
  function measureUi() {
    uiRects = ['.segmented', '.date', '.readout', '.controls .speed', '#play', '#about-toggle', '.zoom'].map((sel) => {
      const b = document.querySelector(sel).getBoundingClientRect();
      return { x: b.left, y: b.top, w: b.width, h: b.height };
    }).filter((r) => r.w > 0 && r.h > 0);
  }

  function updateLabels() {
    const placed = uiRects.slice();
    const order = planetViews.slice().sort((a, b) => a.depth - b.depth);
    const focalPx = (viewH / 2) / Math.tan(FOV_Y / 2);
    const planetNames = camera.dist < PLANET_LABEL_MAX_DIST;
    for (const pv of order) {
      let visible = false, x = 0, y = 0;
      mat4.transformPoint(clip, viewProj, pv.center);
      if (planetNames && clip[3] > NEAR) {
        const sx = (clip[0] / clip[3] * 0.5 + 0.5) * viewW;
        const sy = (1 - (clip[1] / clip[3] * 0.5 + 0.5)) * viewH;
        const rPx = (pv.radius * focalPx) / clip[3] * (pv.look.ring ? 1.5 : 1);
        if (!pv.labelWidth) pv.labelWidth = pv.label.offsetWidth || 36;
        const w = pv.labelWidth, h = 18;
        x = sx - w / 2;
        y = sy - rPx - 5 - h;
        // A planet circling several times a second cannot be read; drop its name until time slows.
        const blur = !clock.paused && clock.daysPerSecond / pv.periodDays > MAX_LABEL_ORBITS_PER_SECOND;
        visible = !blur && sx >= 0 && sx <= viewW && sy >= 0 && sy <= viewH && !hiddenBySun(pv.center);
        if (visible) {
          // The whole label stays inside the canvas; the collision test below uses the clamped box.
          x = Math.max(LABEL_INSET_PX, Math.min(viewW - w - LABEL_INSET_PX, x));
          y = Math.max(LABEL_INSET_PX, Math.min(viewH - h - LABEL_INSET_PX, y));
          for (const r of placed) {
            if (x < r.x + r.w + 4 && x + w + 4 > r.x && y < r.y + r.h && y + h > r.y) { visible = false; break; }
          }
        }
        if (visible) placed.push({ x, y, w, h });
      }
      pv.label.classList.toggle('is-hidden', !visible);
      if (visible) pv.label.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
    }
    updateAtlasLabels(placed);
  }

  // --- atlas markers and names ----------------------------------------------
  /*
   * Named places beyond the planets. Each is projected here in double
   * precision; the GPU only receives finished screen positions for the
   * markers. A name shows while its place sits comfortably inside the view
   * (not crowded onto the Sun, not far off-screen), nearest places first, and
   * never more than a handful at once.
   */
  const MARKER_LOOK = {
    star: { color: [1.0, 0.93, 0.8], px: 5 },
    starCluster: { color: [0.74, 0.85, 1.0], px: 7 },
    galaxy: { color: [0.84, 0.88, 1.0], px: 9 },
    cluster: { color: [1.0, 0.86, 0.7], px: 12 },
    sun: { color: [1.0, 0.74, 0.36], px: 6.5 },
  };
  function atlasLabel(text, kind) {
    const el = document.createElement('span');
    el.className = 'label atlas-label is-hidden kind-' + kind;
    el.textContent = text;
    labelLayer.appendChild(el);
    return { el, text, width: 0, shown: false };
  }
  const SUN_NAMES = [
    { untilLog: 6.6, text: '太陽' },
    { untilLog: 10.2, text: '太陽系' },
    { untilLog: 13.3, text: '天の川銀河' },
    { untilLog: Infinity, text: '私たちの位置' },
  ];
  const sunPlace = { kind: 'sun', label: atlasLabel('太陽', 'sun') };
  const horizonLabel = atlasLabel('観測できる範囲の上限（半径 約' + zoom.formatLengthJa(atlas.HORIZON_RADIUS_LY * atlas.AU_PER_LY, 3).replace(' ', '') + '）', 'horizon');
  const scenePlace = (text, layer, units) => ({
    kind: 'note', layer, label: atlasLabel(text, 'note'), units, reach: Math.hypot(units[0], units[1], units[2]),
  });
  const kuiperAnchor = zoom.radiusUnits(44);
  const places = [
    scenePlace('カイパーベルト（模式）', 'kuiper', [kuiperAnchor * Math.cos(0.7), kuiperAnchor * Math.sin(0.7), 0]),
    scenePlace('オールトの雲（仮説）', 'oort', [0, 0, zoom.radiusUnits(45000)]),
    {
      kind: 'note', layer: 'milkyWay', label: atlasLabel('銀河の中心', 'note'),
      ly: galacticCenterLy, reach: atlas.SUN_GALACTOCENTRIC_LY * zoom.UNITS_PER_LY,
    },
  ].concat(survey.landmarks.slice().sort((p, q) => p.distanceLy - q.distanceLy).map((lm) => ({
    kind: lm.kind, label: atlasLabel(lm.nameJa, lm.kind), ly: lm.positionLy, reach: lm.distanceLy * zoom.UNITS_PER_LY,
  })));

  function setLabelText(label, text) {
    if (label.text === text) return;
    label.text = text;
    label.el.textContent = text;
    label.width = 0;
  }

  /** Put a name next to its place: above if free, else below, right or left; hidden when none fits. */
  function placeLabel(label, wanted, sx, sy, gapPx, placed) {
    let visible = false;
    if (wanted) {
      if (!label.width) label.width = label.el.offsetWidth || 12 * label.text.length;
      const w = label.width, h = 18;
      const spots = [
        [sx - w / 2, sy - gapPx - h], [sx - w / 2, sy + gapPx],
        [sx + gapPx + 4, sy - h / 2], [sx - gapPx - 4 - w, sy - h / 2],
      ];
      // A name that is already up stays on its side while that side is free (no hopping about).
      if (label.shown && label.spot) spots.unshift(spots.splice(label.spot, 1)[0]);
      for (let i = 0; i < spots.length && !visible; i++) {
        const x = spots[i][0], y = spots[i][1];
        if (x < LABEL_INSET_PX || y < LABEL_INSET_PX || x + w > viewW - LABEL_INSET_PX || y + h > viewH - LABEL_INSET_PX) continue;
        let free = true;
        for (const r of placed) {
          if (x < r.x + r.w + 4 && x + w + 4 > r.x && y < r.y + r.h && y + h > r.y) { free = false; break; }
        }
        if (!free) continue;
        visible = true;
        if (!(label.shown && label.spot)) label.spot = i;
        placed.push({ x, y, w, h });
        label.el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
      }
    }
    if (!visible) label.spot = 0;
    label.shown = visible;
    label.el.classList.toggle('is-hidden', !visible);
    return visible;
  }

  function pushMarker(markers, nx, ny, look, alpha, pxScale) {
    if (markers.count >= ns.atlasRenderer.MAX_MARKERS || alpha <= 0.01) return;
    const o = markers.count++ * MARKER_STRIDE;
    const d = markers.data;
    d[o] = nx; d[o + 1] = ny; d[o + 2] = 0;
    d[o + 3] = look.color[0] * alpha; d[o + 4] = look.color[1] * alpha; d[o + 5] = look.color[2] * alpha;
    d[o + 6] = look.px * (pxScale || 1);
  }

  const homeLook = { color: [0, 0, 0], px: 0 };
  let visibleAtlasLabels = [];
  function updateAtlasLabels(placed) {
    const markers = scene.atlas.markers;
    markers.count = 0;
    const lg = Math.log10(camera.dist);
    const toX = (nx) => (nx * 0.5 + 0.5) * viewW, toY = (ny) => (1 - (ny * 0.5 + 0.5)) * viewH;
    const names = [];

    // The Sun: a marker takes over once the globe is only a few pixels wide.
    // From the Local Group outwards the same spot stands for the whole Milky Way.
    const sunAlpha = opacities.sunMarker;
    const asGalaxy = zoom.smoothstep(10.6, 11.5, lg);
    const g = MARKER_LOOK.galaxy, s0 = MARKER_LOOK.sun;
    homeLook.px = s0.px + (g.px - s0.px) * asGalaxy;
    for (let k = 0; k < 3; k++) homeLook.color[k] = s0.color[k] + (g.color[k] - s0.color[k]) * asGalaxy;
    pushMarker(markers, view2.shiftX, view2.shiftY, homeLook, sunAlpha);
    setLabelText(sunPlace.label, SUN_NAMES.find((n) => lg < n.untilLog).text);
    if (placeLabel(sunPlace.label, sunAlpha > 0.6, toX(view2.shiftX), toY(view2.shiftY), 8, placed)) names.push(sunPlace.label.text);

    const ring = scene.atlas.ring;
    const ringTop = toY(ring.centerY + ring.radiusY);
    if (placeLabel(horizonLabel, ring.opacity > 0.45 && ringTop > -4, toX(ring.centerX), ringTop + 34, 0, placed)) names.push(horizonLabel.text);

    const maxNames = viewW < 600 ? 6 : 11;
    let shownNames = 0;
    // Names already on screen keep their place ahead of newcomers, so zooming does not make them flicker.
    const order = places.map((p, i) => ({ p, rank: (p.label.shown ? 0 : 1000) + i })).sort((a, b) => a.rank - b.rank);
    for (const { p } of order) {
      const q = p.reach / view2.viewHalf;
      let fade = zoom.smoothstep(0.06, 0.13, q) * (1 - zoom.smoothstep(1.5, 2.6, q));
      if (p.layer) fade *= opacities[p.layer];
      let wanted = false, sx = 0, sy = 0;
      if (fade > 0.01) {
        if (p.ly) zoom.projectPoint(ndc, matLy, p.ly); else zoom.projectPoint(ndc, matUnits, p.units);
        if (ndc[2] > 0.08 && Math.abs(ndc[0]) < 1.05 && Math.abs(ndc[1]) < 1.05) {
          const look = MARKER_LOOK[p.kind];
          const depthScale = clampNumber(1 / Math.sqrt(ndc[2]), 0.8, 1.35);
          if (look) pushMarker(markers, ndc[0], ndc[1], look, fade, depthScale);
          sx = toX(ndc[0]); sy = toY(ndc[1]);
          wanted = fade > 0.55 && shownNames < maxNames && Math.abs(ndc[0]) < 0.98 && Math.abs(ndc[1]) < 0.98;
          if (placeLabel(p.label, wanted, sx, sy, look ? look.px / 2 + 3 : 2, placed)) { shownNames++; names.push(p.label.text); }
          continue;
        }
      }
      placeLabel(p.label, false, 0, 0, 0, placed);
    }
    visibleAtlasLabels = names;
  }

  /** True when the Sun's globe lies between the eye and the point. */
  function hiddenBySun(c) {
    const dx = c[0] - eye[0], dy = c[1] - eye[1], dz = c[2] - eye[2];
    const len2 = dx * dx + dy * dy + dz * dz;
    const t = Math.min(1, Math.max(0, -(eye[0] * dx + eye[1] * dy + eye[2] * dz) / len2));
    const px = eye[0] + dx * t, py = eye[1] + dy * t, pz = eye[2] + dz * t;
    return px * px + py * py + pz * pz < scale.SUN_RADIUS_UNITS * scale.SUN_RADIUS_UNITS && t < 1;
  }

  const dateEl = $('date');
  let lastDateText = '';
  function updateDate() {
    const d = dateFromDays(clock.tDays);
    const schematic = !orbits.isInTable1Range(clock.tDays); // outside JPL Table 1: illustrative positions
    const text = `${d.getUTCFullYear()}年${d.getUTCMonth() + 1}月${d.getUTCDate()}日${schematic ? '（模式）' : ''}`;
    if (text !== lastDateText) {
      dateEl.textContent = text;
      dateEl.title = schematic ? 'JPL Table 1 の範囲（1800〜2050年）外：模式表示' : '';
      lastDateText = text;
    }
  }

  // --- controls -------------------------------------------------------------
  const frameButtons = Array.from(document.querySelectorAll('[data-frame]'));
  const playButton = $('play');
  const speedOut = $('speed');
  const slower = $('slower'), faster = $('faster');
  const about = $('about'), aboutToggle = $('about-toggle');

  function setFrame(next) {
    if (next === frame) return;
    poses[frame] = camera.get();
    frame = next;
    camera.animateTo(poses[frame], reducedMotion ? 0 : SWITCH_SECONDS);
    if (reducedMotion) blendLinear = frame === FRAME.GALACTIC ? 1 : 0;
    syncControls();
    layoutRail();
  }

  // --- zoom: readout, rail, way home ----------------------------------------
  const regionEl = $('region'), scaleEl = $('scale'), scaleBarEl = $('scale-bar'), scaleTextEl = $('scale-text'), noteEl = $('region-note');
  const rail = $('zoom-rail'), railThumb = $('zoom-thumb'), railStops = $('zoom-stops'), zoomNav = $('zoom');
  let stops = [];
  let cosmic = false;
  let currentRegion = null;
  let lastScaleKey = '';

  function zoomSeconds(toDist) {
    if (reducedMotion) return 0;
    return clampNumber(0.5 + 0.3 * Math.abs(Math.log10(toDist / camera.dist)), 0.6, 4.4);
  }

  /** Fly to a distance; the direction of view is kept so the same landmarks stay in place. */
  function zoomToDist(dist) {
    const target = clampNumber(dist, camera.limits.minDist, maxDist);
    camera.animateTo({ yaw: camera.yaw, pitch: camera.pitch, dist: target }, zoomSeconds(target));
  }

  function zoomTo(id) {
    const stop = stops.find((m) => m.id === id);
    if (stop) zoomToDist(stop.dist);
  }

  /** Back to the opening view of the solar system for the current frame. */
  function goHome() {
    poses = defaultPoses();
    userMovedCamera = false;
    camera.animateTo(poses[frame], zoomSeconds(poses[frame].dist));
  }

  const fractionOf = (dist) => zoom.fractionFromDist(dist, camera.limits.minDist, maxDist);

  function layoutRail() {
    stops = zoom.milestones(FOV_Y, viewW / viewH, defaultPoses()[frame].dist, maxDist);
    railStops.textContent = '';
    for (const stop of stops) {
      const el = document.createElement('span');
      el.className = 'zoom-stop';
      el.dataset.stop = stop.id;
      el.style.bottom = (fractionOf(stop.dist) * 100).toFixed(2) + '%';
      const name = document.createElement('span');
      name.textContent = stop.nameJa;
      el.appendChild(name);
      railStops.appendChild(el);
    }
    lastScaleKey = '';
  }

  function updateReadout() {
    const dist = camera.dist;
    const lg = Math.log10(dist);
    const nextCosmic = cosmic ? lg > COSMIC_LEAVE_LOG : lg > COSMIC_ENTER_LOG;
    let relayout = false;
    if (nextCosmic !== cosmic) {
      cosmic = nextCosmic;
      document.body.classList.toggle('is-cosmic', cosmic);
      relayout = true;
    }
    const region = zoom.regionAt(view2.viewHalf);
    if (region !== currentRegion) {
      currentRegion = region;
      regionEl.textContent = region.nameJa;
      noteEl.textContent = region.note;
      noteEl.hidden = !region.note;
      relayout = true;
    }
    const pxPerUnit = (viewH / 2) / Math.tan(FOV_Y / 2) / dist;
    const readout = zoom.scaleReadout(view2.viewHalf, pxPerUnit, Math.min(112, viewW * 0.26));
    const key = readout.kind + readout.labelJa;
    if (key !== lastScaleKey) {
      lastScaleKey = key;
      scaleTextEl.textContent = readout.labelJa;
      scaleBarEl.hidden = readout.kind !== 'bar';
      scaleEl.title = readout.kind === 'bar' ? '太陽の位置での長さ' : '太陽から画面の短い辺の端までの距離';
      relayout = true;
    }
    if (readout.kind === 'bar') scaleBarEl.style.width = readout.px.toFixed(1) + 'px';

    const t = fractionOf(dist);
    railThumb.style.bottom = (t * 100).toFixed(2) + '%';
    const now = String(Math.round(t * 100));
    if (rail.getAttribute('aria-valuenow') !== now || relayout) {
      rail.setAttribute('aria-valuenow', now);
      rail.setAttribute('aria-valuetext', region.nameJa + '、' + readout.labelJa);
    }
    if (relayout) measureUi();
  }

  // Rail input: drag scrubs the distance directly, a tap flies to the nearest stop (or the tapped level).
  const RAIL_SNAP_PX = 16;
  let railDrag = null;
  function railFraction(clientY) {
    const b = rail.getBoundingClientRect();
    return clampNumber((b.bottom - clientY) / b.height, 0, 1);
  }
  rail.addEventListener('pointerdown', (e) => {
    try { rail.setPointerCapture(e.pointerId); } catch (err) { /* synthetic pointer */ }
    const t = fractionOf(camera.dist);
    const b = rail.getBoundingClientRect();
    const onThumb = Math.abs((b.bottom - e.clientY) - t * b.height) < 22;
    // Grabbing the thumb keeps its offset under the finger; elsewhere the level under the finger wins.
    railDrag = { id: e.pointerId, y: e.clientY, moved: false, offset: onThumb ? t - railFraction(e.clientY) : 0 };
    zoomNav.classList.add('is-active');
    setAboutOpen(false);
    e.preventDefault();
    rail.focus({ preventScroll: true });
  });
  rail.addEventListener('pointermove', (e) => {
    if (!railDrag || e.pointerId !== railDrag.id) return;
    if (!railDrag.moved && Math.abs(e.clientY - railDrag.y) < 4) return;
    railDrag.moved = true;
    userMovedCamera = true;
    camera.setDist(zoom.distFromFraction(railFraction(e.clientY) + railDrag.offset, camera.limits.minDist, maxDist));
  });
  function railRelease(e) {
    if (!railDrag || e.pointerId !== railDrag.id) return;
    const drag = railDrag;
    railDrag = null;
    zoomNav.classList.remove('is-active');
    if (drag.moved || e.type !== 'pointerup') return;
    userMovedCamera = true;
    const b = rail.getBoundingClientRect();
    const t = railFraction(e.clientY);
    let near = null;
    for (const stop of stops) {
      const d = Math.abs(fractionOf(stop.dist) - t) * b.height;
      if (d <= RAIL_SNAP_PX && (!near || d < near.d)) near = { stop, d };
    }
    if (near && near.stop.id === 'solar') goHome();
    else zoomToDist(near ? near.stop.dist : zoom.distFromFraction(t, camera.limits.minDist, maxDist));
  }
  rail.addEventListener('pointerup', railRelease);
  rail.addEventListener('pointercancel', railRelease);
  rail.addEventListener('keydown', (e) => {
    const t = fractionOf(camera.dist);
    const step = (dir) => {
      // Next stop in that direction, measured from where the camera is now.
      const list = dir > 0 ? stops : stops.slice().reverse();
      const next = list.find((m) => dir * (fractionOf(m.dist) - t) > 0.004);
      if (!next) return;
      if (next.id === 'solar') goHome(); else zoomToDist(next.dist);
    };
    if (e.key === 'ArrowUp' || e.key === 'ArrowRight') camera.setDist(zoom.distFromFraction(t + 0.01, camera.limits.minDist, maxDist));
    else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') camera.setDist(zoom.distFromFraction(t - 0.01, camera.limits.minDist, maxDist));
    else if (e.key === 'PageUp') step(1);
    else if (e.key === 'PageDown') step(-1);
    else if (e.key === 'Home') goHome();
    else if (e.key === 'End') zoomToDist(maxDist);
    else return;
    userMovedCamera = true;
    e.preventDefault();
    e.stopPropagation();
  });
  $('zoom-home').addEventListener('click', goHome);

  function setSpeedIndex(i) {
    speedIndex = Math.min(SPEEDS.length - 1, Math.max(0, i));
    clock.setSpeed(SPEEDS[speedIndex].daysPerSecond);
    syncControls();
  }

  function setPaused(paused) {
    clock.setPaused(paused);
    syncControls();
  }

  function setAboutOpen(open) {
    about.hidden = !open;
    aboutToggle.setAttribute('aria-expanded', String(open));
  }

  function syncControls() {
    for (const b of frameButtons) b.setAttribute('aria-pressed', String(b.dataset.frame === frame));
    playButton.classList.toggle('is-paused', clock.paused);
    playButton.setAttribute('aria-label', clock.paused ? '再生' : '一時停止');
    speedOut.textContent = SPEEDS[speedIndex].label;
    slower.disabled = speedIndex === 0;
    faster.disabled = speedIndex === SPEEDS.length - 1;
  }

  for (const b of frameButtons) b.addEventListener('click', () => setFrame(b.dataset.frame));
  playButton.addEventListener('click', () => setPaused(!clock.paused));
  slower.addEventListener('click', () => setSpeedIndex(speedIndex - 1));
  faster.addEventListener('click', () => setSpeedIndex(speedIndex + 1));
  aboutToggle.addEventListener('click', () => setAboutOpen(about.hidden));
  $('about-close').addEventListener('click', () => setAboutOpen(false));

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') setAboutOpen(false);
    const tag = e.target && e.target.tagName;
    if (tag === 'BUTTON' || e.target === rail || e.metaKey || e.ctrlKey || e.altKey) return;
    if (cosmic) return; // the time controls are off screen at these scales
    if (e.key === ' ') { e.preventDefault(); setPaused(!clock.paused); }
    else if (e.key === 'ArrowRight') setSpeedIndex(speedIndex + 1);
    else if (e.key === 'ArrowLeft') setSpeedIndex(speedIndex - 1);
  });

  const facts = Object.assign({}, scale.legendFacts(), zoom.legendFacts());
  for (const el of document.querySelectorAll('[data-fact]')) el.textContent = String(facts[el.dataset.fact]);

  // --- main loop ------------------------------------------------------------
  let lastMs = null;
  // The loop suspends itself while the tab is hidden. Every visibility change
  // resets the timing baseline, so time spent in the background is never replayed.
  let loopRunning = true; // the bootstrap requestAnimationFrame below starts the loop
  document.addEventListener('visibilitychange', () => {
    lastMs = null;
    if (!document.hidden && !loopRunning) {
      loopRunning = true;
      root.requestAnimationFrame(tick);
    }
  });
  function tick(nowMs) {
    if (document.hidden) { // suspended: no simulation, no rendering, no pending frame
      loopRunning = false;
      lastMs = null;
      return;
    }
    // Genuine elapsed time: a slow frame still advances the full simulated interval.
    const dt = lastMs == null ? 0 : Math.max(0, (nowMs - lastMs) / 1000);
    lastMs = nowMs;
    step(dt);
    root.requestAnimationFrame(tick);
  }

  function step(dt) {
    clock.advance(dt);
    if (!clock.paused) animSeconds += dt;
    const target = frame === FRAME.GALACTIC ? 1 : 0;
    const rate = dt / SWITCH_SECONDS;
    blendLinear = target > blendLinear ? Math.min(target, blendLinear + rate) : Math.max(target, blendLinear - rate);
    camera.update(Math.min(dt, MAX_FRAME_SECONDS)); // easing stays stable on slow frames
    buildScene(easeInOut(blendLinear));
    updateLabels(); // also lays out the atlas markers drawn by this frame
    renderer.render(scene);
    updateDate();
    updateReadout();
  }

  syncControls();
  updateDate();
  layoutRail();
  measureUi();
  step(0); // history is analytic, so the very first paint already shows the trails
  document.documentElement.dataset.status = 'ready';
  root.requestAnimationFrame(tick);
  // Prepare the atlas point clouds in the background, one layer per slice, so the first zoom-out does not stall.
  (function warmAtlas() {
    if (ns.atlasRenderer.warm()) root.setTimeout(warmAtlas, 30);
  })();

  // Handle for manual inspection and the browser smoke check.
  ns.app = {
    clock, camera, setFrame, setPaused, setSpeedIndex, step, zoomTo, zoomToDist, goHome,
    zoomState: () => ({
      dist: camera.dist,
      minDist: camera.limits.minDist,
      maxDist,
      fraction: fractionOf(camera.dist),
      region: currentRegion && currentRegion.id,
      regionJa: regionEl.textContent,
      scaleJa: scaleTextEl.textContent,
      scaleBarPx: scaleBarEl.hidden ? 0 : parseFloat(scaleBarEl.style.width),
      cosmic,
      stops: stops.map((m) => ({ id: m.id, dist: m.dist, fraction: fractionOf(m.dist) })),
      opacities: Object.assign({}, opacities),
      layers: renderer.drawnLayers(),
      names: visibleAtlasLabels.slice(),
      markers: scene.atlas.markers.count,
      shift: [view2.shiftX, view2.shiftY],
      horizonOutline: view2.outline && { x: view2.outline.x, y: view2.outline.y, opacity: scene.atlas.ring.opacity },
      tweening: !!camera.tween,
    }),
    state: () => ({
      tDays: clock.tDays,
      paused: clock.paused,
      daysPerSecond: clock.daysPerSecond,
      frame,
      blend: easeInOut(blendLinear),
      camera: camera.get(),
      trailVertices: scene.trails.vertexCount,
      trailCounts: trailViews.map((t) => t.range.count / 2),
      planets: planetViews.map((p) => ({ id: p.body.id, center: Array.from(p.center) })),
    }),
  };
})(typeof self !== 'undefined' ? self : this);
