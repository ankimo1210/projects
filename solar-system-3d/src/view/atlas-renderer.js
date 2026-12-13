/*
 * Atlas layers for WebGL 1: additive point clouds beyond the planets.
 *
 * Every layer keeps its vertices in its own unit (scene units, ly, kly, Mly,
 * Gly), so the numbers on the GPU stay small. The per-layer matrix is built
 * in double precision around a camera normalised to distance 1 (zoom.js);
 * the camera distance itself never enters a vertex shader.
 *
 * Vertex layout: position (3), colour (3), physical size in layer units (1).
 * Colours and sizes are presentation only. Observed samples get one plain
 * colour per layer (no invented brightness or spectral type); schematic
 * layers are softer and dimmer so the two do not read alike.
 */
(function (root) {
  'use strict';
  const ns = root.SolarSim;
  const { atlas, zoom, shaders } = ns;

  const STRIDE = 7;
  const MAX_MARKERS = 96;
  const RING_POINTS = 288;

  function pack(count, fill) {
    const data = new Float32Array(count * STRIDE);
    for (let i = 0; i < count; i++) fill(i, data, i * STRIDE);
    return data;
  }

  function setVertex(data, o, x, y, z, color, gain, size) {
    data[o] = x; data[o + 1] = y; data[o + 2] = z;
    data[o + 3] = color[0] * gain; data[o + 4] = color[1] * gain; data[o + 5] = color[2] * gain;
    data[o + 6] = size;
  }

  function observed(sample, color, size) {
    const p = sample.positions;
    return pack(sample.count, (i, data, o) => setVertex(data, o, p[i * 3], p[i * 3 + 1], p[i * 3 + 2], color, 1, size));
  }

  function localLod(index) {
    const radius = zoom.LOCAL_LODS_KLY[index];
    const counts = [3800, 5600];
    const lod = atlas.buildMilkyWayLocal(radius, counts[index], 7100 + index);
    const rand = atlas.mulberry32(8100 + index);
    const p = lod.positions;
    // One cool tint, dimmer than any observed star: this is a sketch of the density, not a catalogue.
    return pack(lod.fractions.length, (i, data, o) => {
      // Number density falls as 1/r^2; sizes grow as sqrt(r) so the projected brightness stays even.
      const size = radius * 0.0054 * Math.sqrt(lod.fractions[i]) * (0.7 + 0.6 * rand());
      setVertex(data, o, p[i * 3], p[i * 3 + 1], p[i * 3 + 2], [0.5, 0.64, 1.0], 0.36 + 0.3 * rand(), size);
    });
  }

  let milkyWay = null;
  /** Whole-galaxy vertices, split into sharp grains and broad glow (they hand over at different sizes). */
  function milkyWayPart(glow) {
    if (!milkyWay) {
      const K = atlas.MW_KIND;
      const mw = atlas.buildMilkyWay();
      const rand = atlas.mulberry32(909);
      const look = {
        [K.DISK]: { color: [1.0, 0.86, 0.7], gain: 0.2, size: 0.34 },
        [K.ARM]: { color: [0.7, 0.82, 1.0], gain: 0.44, size: 0.32 },
        [K.BAR]: { color: [1.0, 0.82, 0.56], gain: 0.26, size: 0.36 },
        [K.BULGE]: { color: [1.0, 0.85, 0.6], gain: 0.26, size: 0.36 },
        [K.KNOT]: { color: [1.0, 0.5, 0.62], gain: 0.5, size: 0.38 },
        [K.HAZE]: { color: [0.5, 0.58, 0.9], gain: 0.045, size: 5.5 },
        [K.CORE_HAZE]: { color: [1.0, 0.8, 0.52], gain: 0.055, size: 4.2 },
      };
      const p = mw.positions;
      const parts = [[], []];
      for (let i = 0; i < mw.kinds.length; i++) {
        const kind = mw.kinds[i], l = look[kind];
        const gain = l.gain * (0.65 + 0.7 * rand()), size = l.size * (0.75 + 0.5 * rand());
        parts[kind === K.HAZE || kind === K.CORE_HAZE ? 1 : 0].push(
          p[i * 3], p[i * 3 + 1], p[i * 3 + 2], l.color[0] * gain, l.color[1] * gain, l.color[2] * gain, size);
      }
      milkyWay = parts.map((v) => new Float32Array(v));
    }
    return milkyWay[glow ? 1 : 0];
  }

  /**
   * Layer recipes. `unit` is scene units per layer unit; px sizes are CSS px;
   * `fade` names the opacity (zoom.layerOpacities) when it differs from the id.
   */
  const LAYERS = [
    {
      id: 'kuiper', unit: 1, minPx: 1.1, maxPx: 2.2, floor: 0.55, over: 0,
      build() {
        const au = atlas.buildKuiperBelt();
        const v = [0, 0, 0];
        return pack(au.length / 3, (i, data, o) => {
          zoom.displayFromAu([au[i * 3], au[i * 3 + 1], au[i * 3 + 2]], v);
          setVertex(data, o, v[0], v[1], v[2], [0.6, 0.7, 0.9], 0.3, 0.16);
        });
      },
    },
    {
      id: 'oort', unit: 1000, minPx: 1.1, maxPx: 5, floor: 0.1, over: 1,
      build() {
        const au = atlas.buildOortCloud();
        const rand = atlas.mulberry32(51);
        const v = [0, 0, 0];
        return pack(au.length / 3, (i, data, o) => {
          zoom.displayFromAu([au[i * 3], au[i * 3 + 1], au[i * 3 + 2]], v);
          const r = Math.hypot(v[0], v[1], v[2]) / 1000;
          // Sparser outer cloud gets larger, fainter grains.
          // Grain size grows with distance from the Sun: the crowded inner cloud is drawn fine
          // (it resolves when its edge first comes into view and never burns out the middle),
          // the sparse outer cloud coarse.
          setVertex(data, o, v[0] / 1000, v[1] / 1000, v[2] / 1000, [0.56, 0.72, 1.0], 0.26 + 0.2 * rand(), (0.012 + 0.012 * rand()) * r);
        });
      },
    },
    {
      id: 'stars', unit: zoom.UNITS_PER_LY, minPx: 2, maxPx: 4.4, floor: 0.62, over: 0,
      build: () => observed(atlas.survey().stars, [1.0, 0.94, 0.82], 0.3),
    },
    { id: 'local0', unit: 1000 * zoom.UNITS_PER_LY, minPx: 1, maxPx: 4, floor: 0, over: 1, build: () => localLod(0) },
    { id: 'local1', unit: 1000 * zoom.UNITS_PER_LY, minPx: 1, maxPx: 4, floor: 0, over: 1, build: () => localLod(1) },
    { id: 'milkyWay', unit: 1000 * zoom.UNITS_PER_LY, minPx: 1, maxPx: 7, floor: 0, over: 1, build: () => milkyWayPart(false) },
    { id: 'milkyWayGlow', fade: 'milkyWay', unit: 1000 * zoom.UNITS_PER_LY, minPx: 1, maxPx: 52, floor: 0, over: 1, build: () => milkyWayPart(true) },
    {
      id: 'galaxies', unit: 1e6 * zoom.UNITS_PER_LY, minPx: 1.9, maxPx: 3.4, floor: 0.6, over: 0,
      build: () => observed(atlas.survey().galaxies, [0.72, 0.78, 0.9], 6),
    },
    {
      id: 'quasars', unit: 1e6 * zoom.UNITS_PER_LY, minPx: 2, maxPx: 3.6, floor: 0.85, over: 0,
      build: () => observed(atlas.survey().quasars, [0.36, 0.76, 0.84], 160),
    },
    {
      id: 'haze', unit: 1e9 * zoom.UNITS_PER_LY, minPx: 2, maxPx: 30, floor: 0, over: 1,
      build() {
        const web = atlas.buildCosmicHaze();
        const rand = atlas.mulberry32(4650);
        const R = atlas.HORIZON_RADIUS_LY / 1e9;
        const p = web.positions;
        return pack(web.kinds.length, (i, data, o) => {
          const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2];
          if (web.kinds[i] === atlas.WEB_KIND.RIM) {
            setVertex(data, o, x, y, z, [1.0, 0.78, 0.58], 0.018 + 0.01 * rand(), 2.4);
            return;
          }
          // Cool and mottled near us, smoother and warmer towards the limit (early light).
          const t = zoom.smoothstep(0.35, 0.95, Math.hypot(x, y, z) / R);
          const color = [0.3 + 0.32 * t, 0.36 + 0.08 * t, 0.84 - 0.3 * t];
          setVertex(data, o, x, y, z, color, (0.042 + 0.026 * rand()) * (1 - 0.3 * t), 1.5 + 0.9 * rand() + 1.3 * t);
        });
      },
    },
  ];

  function ringData() {
    return pack(RING_POINTS, (i, data, o) => {
      const th = (2 * Math.PI * i) / RING_POINTS;
      setVertex(data, o, Math.cos(th), Math.sin(th), 0, [1.0, 0.86, 0.66], i % 3 ? 1 : 0, 1); // dashes: two on, one off
    });
  }

  const cpu = new Map(); // layer id -> Float32Array, survives a lost GL context
  function vertices(layer) {
    if (!cpu.has(layer.id)) cpu.set(layer.id, layer.build());
    return cpu.get(layer.id);
  }

  /** Build the remaining vertex arrays one per call; true while more remain. */
  function warm() {
    for (const layer of LAYERS) {
      if (!cpu.has(layer.id)) { vertices(layer); return true; }
    }
    return false;
  }

  /**
   * helpers: { program, buffer, attribs } from renderer.js, sharing its
   * attribute bookkeeping.
   */
  function create(gl, helpers) {
    const prog = helpers.program(shaders.atlasVert, shaders.atlasFrag);
    const maxPoint = gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)[1] || 64;
    const vbo = new Map();
    const ringVbo = helpers.buffer(gl.ARRAY_BUFFER, ringData());
    const markerVbo = helpers.buffer(gl.ARRAY_BUFFER, new Float32Array(MAX_MARKERS * STRIDE), gl.DYNAMIC_DRAW);
    const m64 = new Float64Array(16);
    const m32 = new Float32Array(16);
    const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
    let drawn = [];

    function bind(buf) {
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      helpers.attribs([[prog.a.aPos, 3, 0], [prog.a.aColor, 3, 3], [prog.a.aSize, 1, 6]], STRIDE);
    }

    function points(matrix, pxPerUnit, lo, hi, opacity, floor, over, count) {
      gl.uniformMatrix4fv(prog.u.uMvp, false, matrix);
      gl.uniform1f(prog.u.uPxPerUnit, pxPerUnit);
      gl.uniform2f(prog.u.uPxRange, lo, Math.min(hi, maxPoint));
      gl.uniform3f(prog.u.uFade, opacity, floor, over);
      gl.drawArrays(gl.POINTS, 0, count);
    }

    /**
     * frame: { eyeN, fovY, aspect, shiftX, shiftY, dist, focalPx (device px at
     * the Sun's depth per normalised unit), pixelRatio, opacities,
     * ring: { opacity, radiusX, radiusY, centerX, centerY } in NDC, or null,
     * markers: { data, count } }
     * Expects additive blending with depth test and depth writes off.
     */
    function draw(frame) {
      const dpr = frame.pixelRatio;
      drawn = [];
      gl.useProgram(prog.prog);
      for (const layer of LAYERS) {
        const opacity = frame.opacities[layer.fade || layer.id] || 0;
        if (opacity < 0.004) continue;
        const data = vertices(layer);
        if (!data.length) continue;
        if (!vbo.has(layer.id)) vbo.set(layer.id, helpers.buffer(gl.ARRAY_BUFFER, data));
        const s = layer.unit / frame.dist;
        zoom.layerMatrix(m64, frame.eyeN, frame.fovY, frame.aspect, frame.shiftX, frame.shiftY, s);
        m32.set(m64);
        bind(vbo.get(layer.id));
        points(m32, s * frame.focalPx, layer.minPx * dpr, layer.maxPx * dpr, opacity, layer.floor, layer.over, data.length / STRIDE);
        drawn.push(layer.id);
      }

      const ring = frame.ring;
      if (ring && ring.opacity > 0.004) {
        // The outline is computed in NDC on the CPU; the unit circle only needs placing.
        m32.fill(0);
        m32[0] = ring.radiusX; m32[5] = ring.radiusY;
        m32[12] = ring.centerX; m32[13] = ring.centerY; m32[15] = 1;
        bind(ringVbo);
        points(m32, 2.1 * dpr, 1, 8, ring.opacity, 1, 0, RING_POINTS);
        drawn.push('horizon');
      }

      const markers = frame.markers;
      if (markers && markers.count > 0) {
        const count = Math.min(markers.count, MAX_MARKERS);
        gl.bindBuffer(gl.ARRAY_BUFFER, markerVbo);
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, markers.data.subarray(0, count * STRIDE));
        bind(markerVbo);
        points(IDENTITY, dpr, 1, 40 * dpr, 1, 1, 0, count);
      }
    }

    return { draw, drawnLayers: () => drawn.slice() };
  }

  ns.atlasRenderer = { create, warm, STRIDE, MAX_MARKERS, LAYER_IDS: LAYERS.map((l) => l.id) };
})(typeof self !== 'undefined' ? self : this);
