import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";

export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
export const clamp01 = (t: number) => Math.min(1, Math.max(0, t));
export const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);

/** Deterministic PRNG (mulberry32) so the model is identical on every build. */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Transform: scale, then rotate about Z, X, Y (heading last), then translate. */
export function xf(x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, sx = 1, sy = sx, sz = sx): THREE.Matrix4 {
  return new THREE.Matrix4().compose(
    new THREE.Vector3(x, y, z),
    new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, "YXZ")),
    new THREE.Vector3(sx, sy, sz),
  );
}

function flipWinding(g: THREE.BufferGeometry): void {
  const idx = g.index;
  if (!idx) return;
  for (let i = 0; i < idx.count; i += 3) {
    const b = idx.getX(i + 1);
    idx.setX(i + 1, idx.getX(i + 2));
    idx.setX(i + 2, b);
  }
}

/** A copy holding exactly an index, position, normal and uv, so any two can be merged. */
function normalise(geo: THREE.BufferGeometry): THREE.BufferGeometry {
  const g = geo.clone();
  const n = g.getAttribute("position").count;
  if (!g.index) g.setIndex(Array.from({ length: n }, (_, i) => i));
  if (!g.getAttribute("normal")) g.computeVertexNormals();
  if (!g.getAttribute("uv")) g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(n * 2), 2));
  for (const k of Object.keys(g.attributes)) if (k !== "position" && k !== "normal" && k !== "uv") g.deleteAttribute(k);
  g.morphAttributes = {};
  return g;
}

/** Collects geometry per material and merges it into one mesh each (plain meshes export cleanly to glTF). */
export class Batch {
  private parts = new Map<THREE.Material, THREE.BufferGeometry[]>();

  add(mat: THREE.Material, geo: THREE.BufferGeometry, m?: THREE.Matrix4): this {
    const g = normalise(geo);
    if (m) {
      g.applyMatrix4(m);
      if (m.determinant() < 0) flipWinding(g);
    }
    const list = this.parts.get(mat);
    if (list) list.push(g);
    else this.parts.set(mat, [g]);
    return this;
  }

  /** Box whose base centre is at (x, y, z). */
  box(mat: THREE.Material, sx: number, sy: number, sz: number, x: number, y: number, z: number, ry = 0, uvScale = 0): this {
    return this.add(mat, boxGeo(sx, sy, sz, uvScale), xf(x, y + sy / 2, z, 0, ry));
  }

  /** Upright cylinder whose base centre is at (x, y, z). */
  cyl(mat: THREE.Material, rTop: number, rBot: number, h: number, x: number, y: number, z: number, seg = 16): this {
    return this.add(mat, new THREE.CylinderGeometry(rTop, rBot, h, seg), xf(x, y + h / 2, z));
  }

  sphere(mat: THREE.Material, r: number, m: THREE.Matrix4, seg = 12): this {
    return this.add(mat, new THREE.SphereGeometry(r, seg, Math.max(6, Math.round(seg * 0.7))), m);
  }

  /** Copy everything from another batch, transformed. */
  merge(other: Batch, m: THREE.Matrix4): this {
    for (const [mat, list] of other.parts) for (const g of list) this.add(mat, g, m);
    return this;
  }

  /** Bounding box of everything added so far. */
  bounds(): THREE.Box3 {
    const box = new THREE.Box3();
    for (const list of this.parts.values())
      for (const g of list) {
        g.computeBoundingBox();
        box.union(g.boundingBox!);
      }
    return box;
  }

  build(name: string): THREE.Group {
    const group = new THREE.Group();
    group.name = name;
    for (const [mat, list] of this.parts) {
      const merged = mergeGeometries(list, false);
      if (!merged) throw new Error(`could not merge geometry for ${name}/${mat.name}`);
      const mesh = new THREE.Mesh(merged, mat);
      mesh.name = `${name}/${mat.name || "mat"}`;
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
    return group;
  }
}

/** Box with UVs in metres / uvScale on every face, for tiling textures. */
export function boxGeo(sx: number, sy: number, sz: number, uvScale = 0): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(sx, sy, sz);
  if (uvScale > 0) {
    const uv = g.getAttribute("uv") as THREE.BufferAttribute;
    const dims: Array<[number, number]> = [[sz, sy], [sz, sy], [sx, sz], [sx, sz], [sx, sy], [sx, sy]];
    for (let f = 0; f < 6; f++) {
      const d = dims[f]!;
      for (let i = 0; i < 4; i++) {
        const k = f * 4 + i;
        uv.setXY(k, (uv.getX(k) * d[0]) / uvScale, (uv.getY(k) * d[1]) / uvScale);
      }
    }
  }
  return g;
}

/**
 * A rectangular bar swept along a polyline. The section is `w` wide (horizontally,
 * across the path) and rises `h` above each path point.
 */
export function sweepBox(pts: THREE.Vector3[], w: number, h: number, uvScale = 1): THREE.BufferGeometry {
  const n = pts.length;
  const up = new THREE.Vector3(0, 1, 0);
  const rings: THREE.Vector3[][] = [];
  const lens: number[] = [];
  let len = 0;
  for (let i = 0; i < n; i++) {
    const p = pts[i]!;
    const tan = pts[Math.min(i + 1, n - 1)]!.clone().sub(pts[Math.max(i - 1, 0)]!);
    const side = new THREE.Vector3().crossVectors(tan, up);
    if (side.lengthSq() < 1e-10) side.set(1, 0, 0);
    side.normalize().multiplyScalar(w / 2);
    const top = new THREE.Vector3(0, h, 0);
    rings.push([p.clone().sub(side), p.clone().add(side), p.clone().add(side).add(top), p.clone().sub(side).add(top)]);
    lens.push(len);
    if (i < n - 1) len += p.distanceTo(pts[i + 1]!);
  }
  const pos: number[] = [];
  const uv: number[] = [];
  const idx: number[] = [];
  const faces: Array<[number, number, number]> = [[0, 1, w], [1, 2, Math.abs(h)], [2, 3, w], [3, 0, Math.abs(h)]];
  for (const [k0, k1, dim] of faces) {
    const base = pos.length / 3;
    for (let i = 0; i < n; i++) {
      const a = rings[i]![k0]!;
      const b = rings[i]![k1]!;
      pos.push(a.x, a.y, a.z, b.x, b.y, b.z);
      uv.push(lens[i]! / uvScale, 0, lens[i]! / uvScale, dim / uvScale);
    }
    for (let i = 0; i < n - 1; i++) {
      const a0 = base + 2 * i;
      const b0 = a0 + 1;
      const a1 = a0 + 2;
      const b1 = a0 + 3;
      idx.push(a0, a1, b1, a0, b1, b0);
    }
  }
  for (const [ring, flip] of [[rings[0]!, false], [rings[n - 1]!, true]] as const) {
    const base = pos.length / 3;
    for (const p of ring) pos.push(p.x, p.y, p.z);
    uv.push(0, 0, w / uvScale, 0, w / uvScale, Math.abs(h) / uvScale, 0, Math.abs(h) / uvScale);
    if (flip) idx.push(base, base + 2, base + 1, base, base + 3, base + 2);
    else idx.push(base, base + 1, base + 2, base, base + 2, base + 3);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  if (h < 0) flipWinding(g);
  g.computeVertexNormals();
  return g;
}

/** Vertical prism over a convex polygon given as [x, z] pairs, from y0 up to y1. */
export function prismGeo(poly: Array<[number, number]>, y0: number, y1: number, uvScale = 1): THREE.BufferGeometry {
  let area = 0;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i]!;
    const b = poly[(i + 1) % poly.length]!;
    area += a[0] * b[1] - b[0] * a[1];
  }
  const p = area > 0 ? [...poly].reverse() : poly;
  const n = p.length;
  const pos: number[] = [];
  const uv: number[] = [];
  const idx: number[] = [];
  for (const q of p) {
    pos.push(q[0], y1, q[1]);
    uv.push(q[0] / uvScale, q[1] / uvScale);
  }
  for (let i = 1; i < n - 1; i++) idx.push(0, i, i + 1);
  const b0 = pos.length / 3;
  for (const q of p) {
    pos.push(q[0], y0, q[1]);
    uv.push(q[0] / uvScale, q[1] / uvScale);
  }
  for (let i = 1; i < n - 1; i++) idx.push(b0, b0 + i + 1, b0 + i);
  let run = 0;
  for (let i = 0; i < n; i++) {
    const a = p[i]!;
    const b = p[(i + 1) % n]!;
    const e = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const s = pos.length / 3;
    pos.push(a[0], y0, a[1], b[0], y0, b[1], b[0], y1, b[1], a[0], y1, a[1]);
    uv.push(run / uvScale, y0 / uvScale, (run + e) / uvScale, y0 / uvScale, (run + e) / uvScale, y1 / uvScale, run / uvScale, y1 / uvScale);
    idx.push(s, s + 1, s + 2, s, s + 2, s + 3);
    run += e;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** A round bar along a smooth curve through the points. */
export function tube(pts: THREE.Vector3[], r: number, radial = 8, perPoint = 3): THREE.BufferGeometry {
  const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal");
  return new THREE.TubeGeometry(curve, Math.max(4, pts.length * perPoint), r, radial, false);
}
