/* GLSL ES 1.00 sources (WebGL 1). Surfaces are procedural: no image files. */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;

  const NOISE = `
float hash13(vec3 p3) {
  p3 = fract(p3 * 0.1031);
  p3 += dot(p3, p3.zyx + 31.32);
  return fract((p3.x + p3.y) * p3.z);
}
float vnoise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash13(i), hash13(i + vec3(1.0, 0.0, 0.0)), f.x),
        mix(hash13(i + vec3(0.0, 1.0, 0.0)), hash13(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
    mix(mix(hash13(i + vec3(0.0, 0.0, 1.0)), hash13(i + vec3(1.0, 0.0, 1.0)), f.x),
        mix(hash13(i + vec3(0.0, 1.0, 1.0)), hash13(i + vec3(1.0, 1.0, 1.0)), f.x), f.y),
    f.z);
}
float fbm(vec3 p) {
  float a = 0.5;
  float s = 0.0;
  for (int i = 0; i < 5; i++) {
    s += a * vnoise(p);
    p = p * 2.03 + vec3(17.1, 3.7, 9.2);
    a *= 0.5;
  }
  return s / 0.96875;
}
`;

  // Radial opacity of Saturn's rings; r in planet radii (C, B, Cassini division, A, Encke gap).
  const RING_DENSITY = `
float ringDensity(float r) {
  float c = smoothstep(1.24, 1.30, r) * (1.0 - smoothstep(1.49, 1.53, r)) * 0.22;
  float b = smoothstep(1.52, 1.57, r) * (1.0 - smoothstep(1.92, 1.95, r)) * 0.92;
  float a = smoothstep(2.02, 2.05, r) * (1.0 - smoothstep(2.24, 2.27, r)) * 0.62;
  float encke = 1.0 - 0.7 * smoothstep(2.200, 2.208, r) * (1.0 - smoothstep(2.216, 2.224, r));
  float fine = 0.84 + 0.16 * sin(r * 131.0) * sin(r * 47.0 + 1.3);
  return (c + b + a * encke) * fine;
}
`;

  const sphereVert = `
attribute vec3 aPos;
uniform mat4 uViewProj;
uniform vec3 uCenter;
uniform float uRadius;
uniform mat3 uBasis; // columns: body x, body y, north pole (world axes)
uniform float uSpin;
varying vec3 vObj; // pattern coordinates (turn with the body)
varying vec3 vGeo; // geometric unit normal in the body frame
void main() {
  float c = cos(uSpin);
  float s = sin(uSpin);
  vObj = vec3(c * aPos.x - s * aPos.y, s * aPos.x + c * aPos.y, aPos.z);
  vGeo = aPos;
  vec3 world = uCenter + (uBasis * aPos) * uRadius;
  gl_Position = uViewProj * vec4(world, 1.0);
}
`;

  const sunFrag = `
precision highp float;
varying vec3 vObj;
varying vec3 vGeo;
uniform vec3 uEyeObj;
uniform float uTime;
${NOISE}
void main() {
  vec3 n = normalize(vObj);
  vec3 N = normalize(vGeo);
  vec3 V = normalize(uEyeObj - N);
  float mu = clamp(dot(N, V), 0.0, 1.0);
  float t = uTime;

  vec3 p = n * 2.4;
  vec3 w = vec3(fbm(p * 1.5 + vec3(0.0, t * 0.05, 0.0)),
                fbm(p * 1.5 + vec3(9.1, 0.0, t * 0.04)),
                fbm(p * 1.5 + vec3(3.3, 7.7, -t * 0.05))) - 0.5;
  vec3 q = p + 0.9 * w;
  float large = fbm(q * 1.3 + 4.0);
  float cell = 1.0 - abs(2.0 * vnoise(q * 4.2) - 1.0);
  float cell2 = 1.0 - abs(2.0 * vnoise(q * 8.7 + 5.0) - 1.0);
  float gran = fbm(q * 14.0 + t * 0.08);
  float heat = 0.44 * large + 0.30 * pow(cell, 2.2) + 0.15 * pow(cell2, 2.0) + 0.22 * gran;
  heat = smoothstep(0.24, 0.84, heat);

  // Sunspots: small umbrae with a softer penumbra, kept to the activity belts.
  float spotField = fbm(n * 3.7 + vec3(2.0, 5.0, 1.0));
  float belt = 1.0 - smoothstep(0.35, 0.7, abs(n.z));
  float spot = smoothstep(0.70, 0.745, spotField) * belt;
  float penumbra = smoothstep(0.655, 0.70, spotField) * belt;

  vec3 deep = vec3(0.60, 0.19, 0.03);
  vec3 mid = vec3(0.94, 0.47, 0.10);
  vec3 hot = vec3(1.00, 0.80, 0.48);
  vec3 col = mix(deep, mid, smoothstep(0.0, 0.5, heat));
  col = mix(col, hot, smoothstep(0.5, 1.0, heat));
  col = mix(col, deep * 0.9, penumbra * 0.55);
  col = mix(col, vec3(0.24, 0.06, 0.01), spot * 0.9);

  col *= mix(0.52, 1.08, pow(mu, 0.5));
  col += vec3(1.0, 0.42, 0.08) * pow(1.0 - mu, 3.0) * 0.30;
  gl_FragColor = vec4(col, 1.0);
}
`;

  const planetFrag = `
precision highp float;
varying vec3 vObj;
varying vec3 vGeo;
uniform int uKind;
uniform float uSeed;
uniform vec3 uColA;
uniform vec3 uColB;
uniform vec3 uColC;
uniform float uCaps;
uniform float uBands;
uniform float uSpot;
uniform vec4 uAtmo;
uniform vec3 uLightObj;
uniform vec3 uEyeObj;
uniform vec2 uRing;
${NOISE}
${RING_DENSITY}
vec3 toLinear(vec3 c) { return pow(c, vec3(2.2)); }
void main() {
  vec3 p = normalize(vObj);
  vec3 N = normalize(vGeo);
  vec3 L = uLightObj;
  vec3 V = normalize(uEyeObj - N);
  float ndl = dot(N, L);
  vec3 albedo;
  float specMask = 0.0;

  if (uKind == 0) {
    float n1 = fbm(p * 2.6 + uSeed);
    float n2 = fbm(p * 7.5 + uSeed * 1.7);
    float n3 = vnoise(p * 19.0 + uSeed);
    albedo = mix(uColA, uColB, smoothstep(0.36, 0.64, n1));
    albedo = mix(albedo, uColC, smoothstep(0.50, 0.72, n2) * 0.65);
    albedo *= 0.86 + 0.28 * n3;
    if (uCaps > 0.0) {
      float cap = smoothstep(uCaps, uCaps + 0.04, abs(p.z) + 0.07 * (n2 - 0.5));
      albedo = mix(albedo, vec3(0.93, 0.92, 0.90), cap);
    }
  } else if (uKind == 1) {
    vec3 q = vec3(p.xy * 1.3, p.z * 3.4);
    float w = fbm(q + uSeed);
    float s = fbm(q * 1.8 + vec3(2.5 * w, 0.0, 1.2 * w) + uSeed);
    albedo = mix(uColA, uColB, smoothstep(0.30, 0.72, s));
    albedo = mix(albedo, uColC, smoothstep(0.55, 0.80, w) * 0.35);
  } else if (uKind == 2) {
    float cont = fbm(p * 1.9 + uSeed) + 0.35 * (fbm(p * 5.5 + uSeed * 2.0) - 0.5);
    float land = smoothstep(0.515, 0.545, cont);
    float dry = fbm(p * 4.0 + uSeed * 3.0);
    vec3 ground = mix(uColB, uColC, smoothstep(0.42, 0.66, dry + 0.25 * (1.0 - abs(p.z)) - 0.12));
    vec3 sea = mix(uColA, uColA * 1.7 + vec3(0.0, 0.03, 0.05), smoothstep(0.44, 0.515, cont));
    albedo = mix(sea, ground, land);
    float cap = smoothstep(uCaps, uCaps + 0.05, abs(p.z) + 0.08 * (dry - 0.5));
    albedo = mix(albedo, vec3(0.94, 0.96, 0.98), cap);
    vec3 cq = vec3(p.xy * 2.2, p.z * 3.6);
    float cw = fbm(cq + uSeed * 5.0);
    float cloud = smoothstep(0.50, 0.70, fbm(cq * 1.9 + 1.8 * cw + uSeed));
    albedo = mix(albedo, vec3(0.96), cloud * 0.85);
    specMask = (1.0 - land) * (1.0 - cloud) * (1.0 - cap);
  } else if (uKind == 3) {
    float turb = fbm(vec3(p.xy * 2.4, p.z * 6.5) + uSeed) - 0.5;
    float lat = p.z + 0.055 * turb;
    float wide = vnoise(vec3(lat * uBands * 0.55, uSeed, 0.5));
    float band = 0.5 + 0.5 * sin(lat * uBands + 2.2 * wide);
    float m = smoothstep(0.25, 0.75, band + 0.5 * turb);
    albedo = mix(uColB, uColA, m);
    float streak = fbm(vec3(p.xy * 4.5, p.z * 26.0) + uSeed * 3.0);
    albedo = mix(albedo, uColC, smoothstep(0.52, 0.80, streak) * 0.45);
    albedo *= 1.0 - 0.22 * smoothstep(0.72, 0.98, abs(p.z));
    if (uSpot > 0.5) {
      vec2 d = vec2(atan(p.y, p.x) - 0.9, p.z + 0.37) / vec2(0.22, 0.085);
      float s = 1.0 - smoothstep(0.55, 1.0, length(d));
      albedo = mix(albedo, vec3(0.66, 0.27, 0.15), s * 0.85);
    }
  } else {
    float w = fbm(p * 2.0 + uSeed);
    float band = 0.5 + 0.5 * sin(p.z * uBands + 2.5 * w);
    albedo = mix(uColA, uColB, 0.55 * band + 0.45 * w);
    albedo = mix(albedo, uColC, smoothstep(0.55, 0.95, abs(p.z)) * 0.55);
  }

  // Shadow of the rings on the globe.
  float shade = 1.0;
  if (uRing.y > 0.0 && abs(L.z) > 0.0001) {
    float t = -N.z / L.z;
    if (t > 0.0) shade = 1.0 - 0.75 * ringDensity(length(N.xy + t * L.xy));
  }

  float wrap = 0.10 * uAtmo.a;
  float lam = clamp((ndl + wrap) / (1.0 + wrap), 0.0, 1.0);
  float mu = clamp(dot(N, V), 0.0, 1.0);
  vec3 lin = toLinear(albedo) * (0.03 + 1.25 * lam * shade);
  if (uKind >= 3) lin *= mix(0.55, 1.0, pow(mu, 0.45));
  vec3 H = normalize(L + V);
  lin += vec3(1.0, 0.95, 0.85) * specMask * pow(max(dot(N, H), 0.0), 70.0) * 0.55 * step(0.0, ndl);
  lin += toLinear(uAtmo.rgb) * uAtmo.a * pow(1.0 - mu, 2.6) * (0.04 + 0.9 * lam);
  gl_FragColor = vec4(pow(lin, vec3(1.0 / 2.2)), 1.0);
}
`;

  const ringVert = `
attribute vec2 aPos; // ring-plane coordinates in planet radii
uniform mat4 uViewProj;
uniform vec3 uCenter;
uniform float uRadius;
uniform mat3 uBasis;
varying vec2 vPlane;
void main() {
  vPlane = aPos;
  vec3 world = uCenter + (uBasis * vec3(aPos, 0.0)) * uRadius;
  gl_Position = uViewProj * vec4(world, 1.0);
}
`;

  const ringFrag = `
precision highp float;
varying vec2 vPlane;
uniform vec3 uLightObj;
uniform vec3 uEyeObj;
${RING_DENSITY}
void main() {
  float d = ringDensity(length(vPlane));
  if (d < 0.004) discard;
  vec3 p = vec3(vPlane, 0.0);
  // Shadow of the globe: does the ray towards the Sun hit the unit sphere?
  float b = dot(p, uLightObj);
  float disc = b * b - (dot(p, p) - 1.0);
  float open = b < 0.0 ? smoothstep(-0.03, 0.03, -disc) : 1.0;
  float shadow = mix(0.07, 1.0, open);
  float sameSide = step(0.0, uLightObj.z * uEyeObj.z);
  float lit = (0.55 + 1.1 * abs(uLightObj.z)) * mix(0.45, 1.0, sameSide);
  vec3 col = mix(vec3(0.52, 0.44, 0.34), vec3(0.90, 0.83, 0.68), smoothstep(0.1, 0.9, d));
  vec3 lin = pow(col, vec3(2.2)) * lit * shadow;
  gl_FragColor = vec4(pow(lin, vec3(1.0 / 2.2)), clamp(d * 1.15, 0.0, 1.0));
}
`;

  const starVert = `
attribute vec3 aDir;
attribute vec4 aStar; // rgb, size in CSS px
uniform mat4 uViewProjRot;
uniform float uPixelRatio;
uniform float uFade; // the decorative sky gives way to the atlas when zooming out
varying vec3 vColor;
void main() {
  vec4 c = uViewProjRot * vec4(aDir, 1.0);
  gl_Position = vec4(c.xy, c.w * 0.9999, c.w);
  float size = aStar.a * uPixelRatio;
  // Sub-pixel stars keep a 1 px footprint and dim instead of vanishing.
  vColor = aStar.rgb * min(1.0, size * size) * uFade;
  gl_PointSize = max(size, 1.0);
}
`;

  const starFrag = `
precision mediump float;
varying vec3 vColor;
void main() {
  float d = length(gl_PointCoord - 0.5) * 2.0;
  gl_FragColor = vec4(vColor * (1.0 - smoothstep(0.25, 1.0, d)), 1.0);
}
`;

  /*
   * Screen-space ribbons. The tangent is taken in homogeneous coordinates
   * (b.xy * a.w - a.xy * b.w), which stays correct when a neighbour is behind
   * the camera, so trails that sweep past the eye do not tear.
   */
  const trailVert = `
attribute vec3 aPos;
attribute vec3 aPrev;
attribute vec3 aNext;
attribute vec2 aSideAlpha;
uniform mat4 uViewProj;
uniform vec2 uViewport;
uniform mediump float uHalfWidth; // device px; precision must match the fragment stage
varying float vEdge;
varying float vAlpha;
void main() {
  vec4 c = uViewProj * vec4(aPos, 1.0);
  vec4 p = uViewProj * vec4(aPrev, 1.0);
  vec4 n = uViewProj * vec4(aNext, 1.0);
  vec2 t1 = (c.xy * p.w - p.xy * c.w) * uViewport;
  vec2 t2 = (n.xy * c.w - c.xy * n.w) * uViewport;
  float l1 = length(t1);
  float l2 = length(t2);
  vec2 d1 = l1 > 1e-7 ? t1 / l1 : vec2(0.0);
  vec2 d2 = l2 > 1e-7 ? t2 / l2 : vec2(0.0);
  vec2 d = d1 + d2;
  float ld = length(d);
  if (ld > 0.05) d /= ld;
  else d = l2 > 1e-7 ? d2 : (l1 > 1e-7 ? d1 : vec2(1.0, 0.0));
  float reach = uHalfWidth + 1.0;
  vec2 offset = vec2(-d.y, d.x) * aSideAlpha.x * reach * 2.0 / uViewport;
  gl_Position = c + vec4(offset * c.w, 0.0, 0.0);
  vEdge = aSideAlpha.x * reach;
  // Distant stretches thin out: a depth cue for constant-width lines.
  vAlpha = aSideAlpha.y * mix(1.0, 0.34, smoothstep(24.0, 380.0, c.w));
}
`;

  const trailFrag = `
precision mediump float;
varying float vEdge;
varying float vAlpha;
uniform vec3 uColor;
uniform float uHalfWidth;
void main() {
  float a = 1.0 - smoothstep(uHalfWidth - 0.5, uHalfWidth + 0.5, abs(vEdge));
  gl_FragColor = vec4(uColor, vAlpha * a);
}
`;

  const glowVert = `
attribute vec2 aCorner;
uniform mat4 uViewProj;
uniform vec3 uRight;
uniform vec3 uUp;
uniform float uSize;
varying vec2 vCorner;
void main() {
  vCorner = aCorner;
  vec3 world = (uRight * aCorner.x + uUp * aCorner.y) * uSize;
  gl_Position = uViewProj * vec4(world, 1.0);
}
`;

  const glowFrag = `
precision mediump float;
varying vec2 vCorner;
uniform float uExtent; // quad half-size in apparent solar radii
void main() {
  float q = length(vCorner);
  float x = max(q * uExtent - 1.0, 0.0);
  float inner = exp(-x * 7.5) * 0.80;
  float outer = exp(-x * 1.7) * 0.20;
  float edge = 1.0 - smoothstep(0.6, 1.0, q);
  vec3 col = vec3(1.0, 0.55, 0.16) * inner + vec3(1.0, 0.40, 0.12) * outer;
  gl_FragColor = vec4(col * edge, 1.0);
}
`;

  // Decorative specks at rest in the galactic frame; they give the drift a sense of speed.
  const dustVert = `
attribute vec4 aSeed; // xyz in [0, box), w = 0 head / 1 tail
uniform mat4 uViewProj;
uniform vec3 uOffset;
uniform float uBox;
uniform vec3 uStreak;
uniform float uAlpha;
varying float vAlpha;
void main() {
  vec3 p = mod(aSeed.xyz - uOffset, uBox) - 0.5 * uBox;
  float m = max(abs(p.x), max(abs(p.y), abs(p.z)));
  float edge = 1.0 - smoothstep(0.30 * uBox, 0.5 * uBox, m);
  float clear = smoothstep(1.6, 4.5, length(p));
  p += aSeed.w * uStreak;
  vAlpha = uAlpha * edge * clear * (1.0 - 0.75 * aSeed.w);
  gl_Position = uViewProj * vec4(p, 1.0);
}
`;

  const dustFrag = `
precision mediump float;
varying float vAlpha;
void main() {
  gl_FragColor = vec4(vec3(0.78, 0.84, 1.0) * vAlpha, 1.0);
}
`;

  /*
   * Atlas points (everything beyond the planets). Positions arrive in the
   * layer's own unit; uMvp is composed on the CPU for a camera normalised to
   * distance 1, so clip w is 1 at the Sun whatever the zoom.
   * A point has a physical size: it is drawn no smaller than uPxRange.x and
   * dims instead (same light on fewer pixels would otherwise clump into a
   * blob when a whole cloud shrinks), and it fades once it would grow past
   * uPxRange.y, which is how a coarse layer hands over to a finer one.
   */
  const atlasVert = `
attribute vec3 aPos;
attribute vec3 aColor;
attribute float aSize; // layer units
uniform mat4 uMvp;
uniform float uPxPerUnit; // device px per layer unit at the Sun's depth
uniform vec2 uPxRange; // device px
uniform vec3 uFade; // opacity, brightness floor when shrunk, 1 = fade when oversized
varying vec3 vColor;
void main() {
  vec4 c = uMvp * vec4(aPos, 1.0);
  gl_Position = c;
  float px = aSize * uPxPerUnit / max(c.w, 1e-4);
  float lo = uPxRange.x;
  float hi = uPxRange.y;
  float under = max(uFade.y, min(1.0, (px * px) / (lo * lo)));
  float over = mix(1.0, min(1.0, (hi * hi) / (px * px)), uFade.z);
  float nearby = smoothstep(0.03, 0.14, c.w);
  vColor = aColor * (uFade.x * under * over * nearby);
  gl_PointSize = clamp(px, lo, hi);
}
`;

  const atlasFrag = `
precision mediump float;
varying vec3 vColor;
void main() {
  float d = length(gl_PointCoord - 0.5) * 2.0;
  gl_FragColor = vec4(vColor * (1.0 - smoothstep(0.0, 1.0, d)), 1.0);
}
`;

  const api = {
    atlasVert, atlasFrag,
    sphereVert, sunFrag, planetFrag, ringVert, ringFrag,
    starVert, starFrag, trailVert, trailFrag, glowVert, glowFrag, dustVert, dustFrag,
  };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).shaders = api;
})(typeof self !== 'undefined' ? self : this);
