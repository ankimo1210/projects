/*
 * WebGL 1 renderer. World space = J2000 ecliptic axes, scene units, origin
 * at the Sun's current position. Draw order: stars, atlas layers (additive
 * backdrop, see atlas-renderer.js), opaque globes (depth write), then
 * blended rings, trails, dust and solar glow (depth test only).
 * Zoomed far out, scene.solar reaches 0 and the solar-system passes are
 * skipped altogether.
 */
(function (root) {
  'use strict';
  const ns = root.SolarSim;
  const shaders = ns.shaders;
  const frames = ns.frames;

  const TRAIL_STRIDE = 11; // pos3, prev3, next3, side, alpha
  const GLOW_EXTENT = 5.0;
  const DUST_COUNT = 220;
  const DUST_BOX = 90;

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

  function buildSphere(lonSegments, latSegments) {
    const positions = [];
    const indices = [];
    for (let i = 0; i <= latSegments; i++) {
      const phi = -Math.PI / 2 + (Math.PI * i) / latSegments;
      for (let j = 0; j <= lonSegments; j++) {
        const theta = (2 * Math.PI * j) / lonSegments;
        positions.push(Math.cos(phi) * Math.cos(theta), Math.cos(phi) * Math.sin(theta), Math.sin(phi));
      }
    }
    const row = lonSegments + 1;
    for (let i = 0; i < latSegments; i++) {
      for (let j = 0; j < lonSegments; j++) {
        const a = i * row + j, b = a + 1, c = a + row, d = c + 1;
        indices.push(a, b, d, a, d, c);
      }
    }
    return { positions: new Float32Array(positions), indices: new Uint16Array(indices) };
  }

  function buildRing(inner, outer, segments) {
    const v = [];
    for (let j = 0; j <= segments; j++) {
      const th = (2 * Math.PI * j) / segments;
      const c = Math.cos(th), s = Math.sin(th);
      v.push(c * inner, s * inner, c * outer, s * outer);
    }
    return new Float32Array(v);
  }

  /** Decorative sky: random stars plus a faint concentration along the galactic plane. */
  function buildStars() {
    const rand = mulberry32(20261208);
    const data = [];
    const dir = [0, 0, 0];
    function push(d, brightness, sizeScale) {
      const warmth = rand();
      const r = 0.82 + 0.18 * warmth, g = 0.86 + 0.06 * warmth, b = 1.0 - 0.22 * warmth;
      const k = (0.24 + 0.76 * brightness) * sizeScale;
      data.push(d[0], d[1], d[2], r * k, g * k, b * k, 0.8 + 1.5 * brightness);
    }
    for (let i = 0; i < 1500; i++) {
      const z = 2 * rand() - 1, th = 2 * Math.PI * rand(), s = Math.sqrt(1 - z * z);
      dir[0] = s * Math.cos(th); dir[1] = s * Math.sin(th); dir[2] = z;
      push(dir, Math.pow(rand(), 3.6), 1);
    }
    for (let i = 0; i < 900; i++) {
      const lat = 16 * (rand() + rand() + rand() - 1.5); // roughly normal, sigma ~8 deg
      frames.eclipticFromGalactic(360 * rand(), lat, dir);
      push(dir, Math.pow(rand(), 5.0), 0.6);
    }
    return new Float32Array(data);
  }

  function buildDust() {
    const rand = mulberry32(77);
    const data = new Float32Array(DUST_COUNT * 2 * 4);
    for (let i = 0; i < DUST_COUNT; i++) {
      const x = rand() * DUST_BOX, y = rand() * DUST_BOX, z = rand() * DUST_BOX;
      data.set([x, y, z, 0, x, y, z, 1], i * 8);
    }
    return data;
  }

  function createRenderer(canvas, options) {
    const maxTrailVertices = options.maxTrailVertices;
    const gl = canvas.getContext('webgl', { antialias: true, alpha: false, powerPreference: 'high-performance' }) ||
      canvas.getContext('experimental-webgl', { antialias: true, alpha: false });
    if (!gl) throw new Error('WebGL is not available');

    let res = null;
    const enabledAttribs = new Set();

    function compile(type, source) {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, source);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        throw new Error('Shader compile failed: ' + gl.getShaderInfoLog(sh));
      }
      return sh;
    }

    function program(vert, frag) {
      const prog = gl.createProgram();
      gl.attachShader(prog, compile(gl.VERTEX_SHADER, vert));
      gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, frag));
      gl.linkProgram(prog);
      if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
        throw new Error('Program link failed: ' + gl.getProgramInfoLog(prog));
      }
      const u = {}, a = {};
      const nu = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS);
      for (let i = 0; i < nu; i++) {
        const info = gl.getActiveUniform(prog, i);
        u[info.name] = gl.getUniformLocation(prog, info.name);
      }
      const na = gl.getProgramParameter(prog, gl.ACTIVE_ATTRIBUTES);
      for (let i = 0; i < na; i++) {
        const info = gl.getActiveAttrib(prog, i);
        a[info.name] = gl.getAttribLocation(prog, info.name);
      }
      return { prog, u, a };
    }

    function buffer(target, data, usage) {
      const b = gl.createBuffer();
      gl.bindBuffer(target, b);
      gl.bufferData(target, data, usage || gl.STATIC_DRAW);
      return b;
    }

    /** layout: [[location, size, offsetFloats], ...] on the currently bound ARRAY_BUFFER. */
    function attribs(layout, strideFloats) {
      const wanted = new Set();
      for (const [loc, size, offset] of layout) {
        if (loc == null || loc < 0) continue;
        wanted.add(loc);
        if (!enabledAttribs.has(loc)) {
          gl.enableVertexAttribArray(loc);
          enabledAttribs.add(loc);
        }
        gl.vertexAttribPointer(loc, size, gl.FLOAT, false, strideFloats * 4, offset * 4);
      }
      for (const loc of Array.from(enabledAttribs)) {
        if (!wanted.has(loc)) {
          gl.disableVertexAttribArray(loc);
          enabledAttribs.delete(loc);
        }
      }
    }

    function init() {
      enabledAttribs.clear();
      const sphere = buildSphere(64, 40);
      const stars = buildStars();
      res = {
        sun: program(shaders.sphereVert, shaders.sunFrag),
        planet: program(shaders.sphereVert, shaders.planetFrag),
        ring: program(shaders.ringVert, shaders.ringFrag),
        star: program(shaders.starVert, shaders.starFrag),
        trail: program(shaders.trailVert, shaders.trailFrag),
        glow: program(shaders.glowVert, shaders.glowFrag),
        dust: program(shaders.dustVert, shaders.dustFrag),
        sphereVbo: buffer(gl.ARRAY_BUFFER, sphere.positions),
        sphereIbo: buffer(gl.ELEMENT_ARRAY_BUFFER, sphere.indices),
        sphereIndexCount: sphere.indices.length,
        ringVbo: buffer(gl.ARRAY_BUFFER, buildRing(1.2, 2.3, 160)),
        ringVertexCount: 161 * 2,
        starVbo: buffer(gl.ARRAY_BUFFER, stars),
        starCount: stars.length / 7,
        trailVbo: buffer(gl.ARRAY_BUFFER, new Float32Array(maxTrailVertices * TRAIL_STRIDE), gl.DYNAMIC_DRAW),
        glowVbo: buffer(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1])),
        dustVbo: buffer(gl.ARRAY_BUFFER, buildDust()),
        atlas: ns.atlasRenderer.create(gl, { program, buffer, attribs }),
      };
      gl.clearColor(0.008, 0.01, 0.022, 1);
      gl.depthFunc(gl.LEQUAL);
      gl.frontFace(gl.CCW);
    }

    init();
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); res = null; });
    canvas.addEventListener('webglcontextrestored', init);

    const tmpLight = new Float32Array(3);
    const tmpEye = new Float32Array(3);

    /** Light and eye directions in the body frame (basis columns are orthonormal). */
    function bodyVectors(center, radius, basis, eye) {
      const lx = -center[0], ly = -center[1], lz = -center[2];
      const ll = Math.hypot(lx, ly, lz) || 1;
      const ex = (eye[0] - center[0]) / radius, ey = (eye[1] - center[1]) / radius, ez = (eye[2] - center[2]) / radius;
      for (let k = 0; k < 3; k++) {
        const bx = basis[k * 3], by = basis[k * 3 + 1], bz = basis[k * 3 + 2];
        tmpLight[k] = (bx * lx + by * ly + bz * lz) / ll;
        tmpEye[k] = bx * ex + by * ey + bz * ez;
      }
    }

    function drawSphere(p, body, viewProj) {
      gl.uniformMatrix4fv(p.u.uViewProj, false, viewProj);
      gl.uniform3fv(p.u.uCenter, body.center);
      gl.uniform1f(p.u.uRadius, body.radius);
      gl.uniformMatrix3fv(p.u.uBasis, false, body.basis);
      gl.uniform1f(p.u.uSpin, body.spin);
      gl.uniform3fv(p.u.uEyeObj, tmpEye);
      gl.drawElements(gl.TRIANGLES, res.sphereIndexCount, gl.UNSIGNED_SHORT, 0);
    }

    function render(scene) {
      if (!res) return;
      const { width, height, pixelRatio, viewProj, eye } = scene;
      gl.viewport(0, 0, width, height);
      gl.depthMask(true);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

      // --- stars -----------------------------------------------------------
      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE);
      gl.depthMask(false);
      let p = res.star;
      if (scene.skyFade > 0.004) {
        gl.useProgram(p.prog);
        gl.bindBuffer(gl.ARRAY_BUFFER, res.starVbo);
        attribs([[p.a.aDir, 3, 0], [p.a.aStar, 4, 3]], 7);
        gl.uniformMatrix4fv(p.u.uViewProjRot, false, scene.viewProjRot);
        gl.uniform1f(p.u.uPixelRatio, pixelRatio);
        gl.uniform1f(p.u.uFade, scene.skyFade);
        gl.drawArrays(gl.POINTS, 0, res.starCount);
      }

      // --- atlas: everything beyond the planets ----------------------------
      res.atlas.draw(scene.atlas);
      if (!scene.sunVisible) { // the solar system is far smaller than a pixel
        gl.depthMask(true);
        return;
      }
      const solar = scene.solar > 0.004;

      // --- opaque globes ---------------------------------------------------
      gl.enable(gl.DEPTH_TEST);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(gl.BACK);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      gl.bindBuffer(gl.ARRAY_BUFFER, res.sphereVbo);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, res.sphereIbo);

      p = res.sun;
      gl.useProgram(p.prog);
      attribs([[p.a.aPos, 3, 0]], 3);
      bodyVectors(scene.sun.center, scene.sun.radius, scene.sun.basis, eye);
      gl.uniform1f(p.u.uTime, scene.time);
      drawSphere(p, scene.sun, viewProj);

      p = res.planet;
      gl.useProgram(p.prog);
      attribs([[p.a.aPos, 3, 0]], 3);
      for (const body of solar ? scene.planets : []) {
        const look = body.look;
        bodyVectors(body.center, body.radius, body.basis, eye);
        gl.uniform1i(p.u.uKind, look.kind);
        gl.uniform1f(p.u.uSeed, look.seed);
        gl.uniform3fv(p.u.uColA, look.colA);
        gl.uniform3fv(p.u.uColB, look.colB);
        gl.uniform3fv(p.u.uColC, look.colC);
        gl.uniform1f(p.u.uCaps, look.caps);
        gl.uniform1f(p.u.uBands, look.bands);
        gl.uniform1f(p.u.uSpot, look.spot);
        gl.uniform4fv(p.u.uAtmo, look.atmo);
        gl.uniform3fv(p.u.uLightObj, tmpLight);
        gl.uniform2f(p.u.uRing, look.ring ? look.ring.inner : 0, look.ring ? look.ring.outer : 0);
        drawSphere(p, body, viewProj);
      }

      // --- rings -----------------------------------------------------------
      gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      p = res.ring;
      gl.useProgram(p.prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, res.ringVbo);
      attribs([[p.a.aPos, 2, 0]], 2);
      for (const body of solar ? scene.planets : []) {
        if (!body.look.ring) continue;
        bodyVectors(body.center, body.radius, body.basis, eye);
        gl.uniformMatrix4fv(p.u.uViewProj, false, viewProj);
        gl.uniform3fv(p.u.uCenter, body.center);
        gl.uniform1f(p.u.uRadius, body.radius);
        gl.uniformMatrix3fv(p.u.uBasis, false, body.basis);
        gl.uniform3fv(p.u.uLightObj, tmpLight);
        gl.uniform3fv(p.u.uEyeObj, tmpEye);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, res.ringVertexCount);
      }

      // --- trails ----------------------------------------------------------
      p = res.trail;
      gl.useProgram(p.prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, res.trailVbo);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, scene.trails.data.subarray(0, scene.trails.vertexCount * TRAIL_STRIDE));
      attribs([[p.a.aPos, 3, 0], [p.a.aPrev, 3, 3], [p.a.aNext, 3, 6], [p.a.aSideAlpha, 2, 9]], TRAIL_STRIDE);
      gl.uniformMatrix4fv(p.u.uViewProj, false, viewProj);
      gl.uniform2f(p.u.uViewport, width, height);
      gl.uniform1f(p.u.uHalfWidth, scene.trails.halfWidthPx);
      for (const range of solar ? scene.trails.ranges : []) {
        if (range.count < 4) continue;
        gl.uniform3fv(p.u.uColor, range.color);
        gl.drawArrays(gl.TRIANGLE_STRIP, range.first, range.count);
      }

      // --- dust ------------------------------------------------------------
      gl.blendFunc(gl.ONE, gl.ONE);
      if (scene.dust.alpha > 0.002) {
        p = res.dust;
        gl.useProgram(p.prog);
        gl.bindBuffer(gl.ARRAY_BUFFER, res.dustVbo);
        attribs([[p.a.aSeed, 4, 0]], 4);
        gl.uniformMatrix4fv(p.u.uViewProj, false, viewProj);
        gl.uniform3fv(p.u.uOffset, scene.dust.offset);
        gl.uniform1f(p.u.uBox, DUST_BOX);
        gl.uniform3fv(p.u.uStreak, scene.dust.streak);
        gl.uniform1f(p.u.uAlpha, scene.dust.alpha);
        gl.drawArrays(gl.LINES, 0, DUST_COUNT * 2);
      }

      // --- solar glow ------------------------------------------------------
      p = res.glow;
      gl.useProgram(p.prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, res.glowVbo);
      attribs([[p.a.aCorner, 2, 0]], 2);
      const d = Math.hypot(eye[0], eye[1], eye[2]);
      const R = scene.sun.radius;
      const apparent = (R * d) / Math.sqrt(Math.max(d * d - R * R, 1e-6));
      gl.uniformMatrix4fv(p.u.uViewProj, false, viewProj);
      gl.uniform3fv(p.u.uRight, scene.right);
      gl.uniform3fv(p.u.uUp, scene.up);
      gl.uniform1f(p.u.uSize, apparent * GLOW_EXTENT);
      gl.uniform1f(p.u.uExtent, GLOW_EXTENT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

      gl.depthMask(true);
    }

    return { render, gl, TRAIL_STRIDE, DUST_BOX, drawnLayers: () => (res ? res.atlas.drawnLayers() : []) };
  }

  ns.renderer = { createRenderer, TRAIL_STRIDE, DUST_BOX };
})(typeof self !== 'undefined' ? self : this);
