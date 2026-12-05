// Tiled roofs. Every 丸瓦 row is real geometry: a slope is a set of tile columns,
// each a strip with a half-round section, clipped exactly along the hips.
import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { Mats } from "./materials";
import { Batch, clamp01, lerp, sweepBox, tube, xf } from "./util";

/** Roof section: f(0) = 0 at the eave, f(1) = 1 at the top; `a` < 1 makes it concave (照り). */
export const curve = (a: number) => (t: number) => (t <= 0 ? a * t : a * t + (1 - a) * t * t);

// [offset across the column / pitch, height / cover radius, texture u]
const TILE: ReadonlyArray<readonly [number, number, number]> = [
  [-0.5, 0, 0], [-0.26, 0, 0.24], [-0.18, 0.72, 0.32], [0, 1, 0.5], [0.18, 0.72, 0.68], [0.26, 0, 0.76], [0.5, 0, 1],
];
const FLAT: ReadonlyArray<readonly [number, number, number]> = [[-0.5, 0, 0], [0.5, 0, 1]];

type Range = [number, number] | null;

export interface Strip {
  /** column coordinate range and the number of tile columns across it */
  c0: number;
  c1: number;
  cols: number;
  /** samples along each column */
  steps: number;
  /** extents along the column; `cc` is the column centre, so a whole column makes one decision */
  segs: Array<(c: number, cc: number) => Range>;
  pos: (c: number, a: number, out: THREE.Vector3) => THREE.Vector3;
  /** texture v, in tile lengths */
  vOf: (a: number) => number;
  /** smooth sheet instead of tiles (soffit), lowered by `drop` */
  flat?: boolean;
  drop?: number;
}

export function stripGeometry(s: Strip): THREE.BufferGeometry {
  const p = (s.c1 - s.c0) / s.cols;
  const prof = s.flat ? FLAT : TILE;
  const radius = 0.26 * p;
  const drop = s.drop ?? 0;
  const pos: number[] = [];
  const uv: number[] = [];
  const idx: number[] = [];
  const v = new THREE.Vector3();
  for (let k = 0; k < s.cols; k++) {
    const cc = s.c0 + (k + 0.5) * p;
    for (const seg of s.segs) {
      const starts = prof.map(([dc, hh, u]) => {
        const c = cc + dc * p;
        const r = seg(c, cc);
        if (!r || r[1] - r[0] < 1e-5) return -1;
        const start = pos.length / 3;
        for (let i = 0; i <= s.steps; i++) {
          const a = r[0] + ((r[1] - r[0]) * i) / s.steps;
          s.pos(c, a, v);
          pos.push(v.x, v.y + hh * radius - drop, v.z);
          uv.push(u, s.vOf(a));
        }
        return start;
      });
      for (let j = 0; j < prof.length - 1; j++) {
        const l0 = starts[j]!;
        const l1 = starts[j + 1]!;
        if (l0 < 0 || l1 < 0) continue;
        for (let i = 0; i < s.steps; i++) idx.push(l0 + i, l1 + i, l1 + i + 1, l0 + i, l1 + i + 1, l0 + i + 1);
      }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.computeVertexNormals();
  // make the sheet face up, whichever way the caller's parameters run
  const nrm = g.getAttribute("normal");
  let up = 0;
  for (let i = 0; i < nrm.count; i++) up += nrm.getY(i);
  if (up < 0) {
    const ix = g.index!;
    for (let i = 0; i < ix.count; i += 3) {
      const b = ix.getX(i + 1);
      ix.setX(i + 1, ix.getX(i + 2));
      ix.setX(i + 2, b);
    }
    g.computeVertexNormals();
  }
  return g;
}

export type Side = "front" | "right" | "back" | "left";
export const SIDES: readonly Side[] = ["front", "right", "back", "left"];
export const HEADING: Record<Side, number> = { front: 0, right: Math.PI / 2, back: Math.PI, left: -Math.PI / 2 };

/** (u along the eave, w outward from the centre) on each side of a rectangular roof. */
export function place(side: Side, u: number, w: number, y: number, out: THREE.Vector3): THREE.Vector3 {
  if (side === "front") return out.set(u, y, w);
  if (side === "back") return out.set(-u, y, -w);
  if (side === "right") return out.set(w, y, -u);
  return out.set(-w, y, u);
}

const evenCols = (half: number, pitch: number) => 2 * Math.max(1, Math.round(half / pitch));

function mesh(name: string, parts: THREE.BufferGeometry[], mat: THREE.Material): THREE.Mesh {
  const g = parts.length === 1 ? parts[0]! : mergeGeometries(parts, false);
  if (!g) throw new Error(`could not merge ${name}`);
  const m = new THREE.Mesh(g, mat);
  m.name = name;
  m.castShadow = true;
  m.receiveShadow = true;
  return m;
}

/** 瓦当: the round end of each 丸瓦 along an eave. */
function eaveCaps(b: Batch, M: Mats, side: Side, c0: number, c1: number, cols: number, at: (cc: number, out: THREE.Vector3) => THREE.Vector3 | null): void {
  const p = (c1 - c0) / cols;
  const r = 0.26 * p;
  const disc = new THREE.CylinderGeometry(r, r, 0.05, 10);
  const v = new THREE.Vector3();
  for (let k = 0; k < cols; k++) {
    if (!at(c0 + (k + 0.5) * p, v)) continue;
    b.add(M.plaster, disc, xf(v.x, v.y + r * 0.3, v.z, Math.PI / 2, HEADING[side]));
  }
}

/** A plastered ridge with a row of round tiles on top, following points on the roof. */
export function ridge(b: Batch, M: Mats, pts: THREE.Vector3[], w: number, h: number): void {
  b.add(M.plaster, sweepBox(pts, w, h, 1));
  const top = pts.map((p) => p.clone().add(new THREE.Vector3(0, h + w * 0.1, 0)));
  b.add(M.roofCap, tube(top, w * 0.36, 8, 2));
}

/** 鬼瓦: a small glazed face closing the end of a ridge. `ry` is the way it looks. */
function onigawara(b: Batch, M: Mats, x: number, y: number, z: number, ry: number, s: number): void {
  b.add(M.glazeSkin, new THREE.BoxGeometry(0.5, 0.5, 0.22), xf(x, y + 0.25 * s, z, 0, ry, 0, s));
  b.add(M.glazeGreen, new THREE.SphereGeometry(0.2, 8, 6), xf(x, y + 0.3 * s, z, 0, ry, 0, s, s, s * 0.9));
  for (const sx of [-1, 1]) {
    const o = new THREE.Vector3(sx * 0.2 * s, 0.6 * s, 0).applyAxisAngle(new THREE.Vector3(0, 1, 0), ry);
    b.add(M.glazeWhite, new THREE.ConeGeometry(0.07, 0.3, 6), xf(x + o.x, y + o.y, z + o.z, 0, ry, -sx * 0.4, s));
  }
}

// ---------------------------------------------------------------------------
// Skirt roof: a ring of four slopes between an outer eave rectangle and an inner
// rectangle higher up (the lower roof of the Seiden).

export interface SkirtSpec {
  oHX: number;
  oHZ: number;
  iHX: number;
  iHZ: number;
  yEave: number;
  rise: number;
  /** section concavity, see `curve` */
  a: number;
  /** how far the eave corners lift (反り) */
  lift: number;
  pitch: number;
  tileLen: number;
  steps: number;
  /** the front eave carried further out over the middle bays (庇) */
  ext?: { halfW: number; len: number };
}

export function skirtSurface(sp: SkirtSpec) {
  const f = curve(sp.a);
  const dims = (side: Side) =>
    side === "front" || side === "back"
      ? { Uo: sp.oHX, Ui: sp.iHX, Wo: sp.oHZ, Wi: sp.iHZ }
      : { Uo: sp.oHZ, Ui: sp.iHZ, Wo: sp.oHX, Wi: sp.iHX };
  const pos = (side: Side, u: number, t: number, out: THREE.Vector3) => {
    const d = dims(side);
    const tc = clamp01(t);
    const s = Math.min(1, Math.abs(u) / lerp(d.Uo, d.Ui, tc));
    const y = sp.yEave + sp.rise * f(t) + sp.lift * (1 - tc) ** 2 * s ** 3;
    return place(side, u, lerp(d.Wo, d.Wi, t), y, out);
  };
  const tmax = (side: Side, u: number) => {
    const d = dims(side);
    return d.Uo === d.Ui ? 1 : clamp01((d.Uo - Math.abs(u)) / (d.Uo - d.Ui));
  };
  return { pos, tmax, dims };
}

export function buildSkirtRoof(M: Mats, sp: SkirtSpec, name: string): THREE.Group {
  const S = skirtSurface(sp);
  const group = new THREE.Group();
  group.name = name;
  const b = new Batch();
  const tiles: THREE.BufferGeometry[] = [];
  const under: THREE.BufferGeometry[] = [];
  const v = new THREE.Vector3();
  for (const side of SIDES) {
    const d = S.dims(side);
    const cols = evenCols(d.Uo, sp.pitch);
    const p = (2 * d.Uo) / cols;
    const extHalf = side === "front" && sp.ext ? Math.round(sp.ext.halfW / p) * p : 0;
    const tExt = side === "front" && sp.ext ? -sp.ext.len / (d.Wo - d.Wi) : 0;
    const t0 = (cc: number) => (Math.abs(cc) < extHalf ? tExt : 0);
    const slope = Math.hypot(d.Wo - d.Wi, sp.rise);
    const strip: Strip = {
      c0: -d.Uo,
      c1: d.Uo,
      cols,
      steps: sp.steps,
      segs: [(c, cc) => (S.tmax(side, c) > t0(cc) ? [t0(cc), S.tmax(side, c)] : null)],
      pos: (c, a, out) => S.pos(side, c, a, out),
      vOf: (a) => (a * slope) / sp.tileLen,
    };
    tiles.push(stripGeometry(strip));
    under.push(stripGeometry({ ...strip, flat: true, drop: 0.13, steps: Math.max(4, sp.steps >> 1), vOf: (a) => a * 2 }));
    eaveCaps(b, M, side, -d.Uo, d.Uo, cols, (cc, out) => S.pos(side, cc, t0(cc), out));
    // 茅負: the painted board closing the eave, in runs between the steps of the 庇
    const runs: Array<[number, number, number]> = extHalf
      ? [[-d.Uo, -extHalf, 0], [-extHalf, extHalf, tExt], [extHalf, d.Uo, 0]]
      : [[-d.Uo, d.Uo, 0]];
    for (const [u0, u1, t] of runs) {
      const n = Math.max(2, Math.round((u1 - u0) / 0.6));
      const pts = Array.from({ length: n + 1 }, (_, i) => S.pos(side, lerp(u0, u1, i / n), t, v).clone().add(new THREE.Vector3(0, -0.3, 0)));
      b.add(M.lacquer, sweepBox(pts, 0.12, 0.2, 1));
    }
    if (extHalf) {
      // the cut ends of the 庇
      for (const sx of [-1, 1]) {
        const pts = Array.from({ length: 5 }, (_, i) => S.pos(side, sx * extHalf, lerp(tExt, 0.05, i / 4), v).clone().add(new THREE.Vector3(0, -0.3, 0)));
        b.add(M.lacquer, sweepBox(pts, 0.12, 0.34, 1));
      }
    }
  }
  // 隅棟 on the four hips, from the upper wall down to the eave corner
  for (const side of ["front", "back"] as const) {
    const d = S.dims(side);
    for (const sx of [-1, 1]) {
      const pts = Array.from({ length: 9 }, (_, i) => {
        const t = 1 - i / 8;
        return S.pos(side, sx * lerp(d.Uo, d.Ui, t), t, v).clone();
      });
      const tip = pts[pts.length - 1]!;
      const dir = tip.clone().sub(pts[pts.length - 2]!).setY(0).normalize();
      pts.push(tip.clone().addScaledVector(dir, 0.35).add(new THREE.Vector3(0, 0.22, 0)));
      ridge(b, M, pts, 0.34, 0.3);
      onigawara(b, M, tip.x + dir.x * 0.5, tip.y + 0.3, tip.z + dir.z * 0.5, Math.atan2(dir.x, dir.z), 0.8);
    }
  }
  group.add(mesh(`${name}/tiles`, tiles, M.roofTile), mesh(`${name}/soffit`, under, M.soffit), b.build(`${name}/trim`));
  return group;
}

// ---------------------------------------------------------------------------
// 入母屋造: hipped below, gabled above.

export interface IrimoyaSpec {
  /** half extents of the eave rectangle */
  eHX: number;
  eHZ: number;
  yEave: number;
  /** eave to the roof surface at the ridge */
  rise: number;
  a: number;
  lift: number;
  /** fraction of the way up the front slope where the gable begins */
  tb: number;
  /** where the 隅棟 meets the 降棟, measured from the centre */
  hipX: number;
  /** the edge of the gable roof (螻羽) */
  kerabaX: number;
  pitch: number;
  tileLen: number;
  steps: number;
  /** 大棟 section */
  ridgeW: number;
  ridgeH: number;
}

export interface Irimoya {
  group: THREE.Group;
  /** top of the 大棟 */
  ridgeTopY: number;
  ridgeHalf: number;
  hipX: number;
}

export function buildIrimoya(M: Mats, spIn: IrimoyaSpec, gableMat: THREE.Material, name: string): Irimoya {
  // the hip and gable edges must fall between tile columns
  const colsX = evenCols(spIn.eHX, spIn.pitch);
  const px = (2 * spIn.eHX) / colsX;
  const sp = { ...spIn, hipX: Math.round(spIn.hipX / px) * px, kerabaX: Math.round(spIn.kerabaX / px) * px };
  const f = curve(sp.a);
  const zb = sp.eHZ * (1 - sp.tb);
  const yAt = (t: number) => sp.yEave + sp.rise * f(t);
  const v = new THREE.Vector3();

  const frontPos = (side: "front" | "back", u: number, t: number, out: THREE.Vector3) => {
    let lift = 0;
    if (t < sp.tb) {
      const q = t / sp.tb;
      const s = Math.min(1, Math.abs(u) / lerp(sp.eHX, sp.hipX, q));
      lift = sp.lift * (1 - q) ** 2 * s ** 3;
    }
    return place(side, u, sp.eHZ * (1 - t), yAt(t) + lift, out);
  };
  const sidePos = (side: "left" | "right", u: number, q: number, out: THREE.Vector3) => {
    const s = Math.min(1, Math.abs(u) / lerp(sp.eHZ, zb, q));
    return place(side, u, lerp(sp.eHX, sp.hipX, q), yAt(q * sp.tb) + sp.lift * (1 - q) ** 2 * s ** 3, out);
  };

  const group = new THREE.Group();
  group.name = name;
  const b = new Batch();
  const tiles: THREE.BufferGeometry[] = [];
  const under: THREE.BufferGeometry[] = [];
  const slopeMain = Math.hypot(sp.eHZ, sp.rise);
  const slopeSide = Math.hypot(sp.eHX - sp.hipX, sp.rise * f(sp.tb));
  const boardDrop = new THREE.Vector3(0, -0.3, 0);

  for (const side of ["front", "back"] as const) {
    const strip: Strip = {
      c0: -sp.eHX,
      c1: sp.eHX,
      cols: colsX,
      steps: sp.steps,
      segs: [
        (c, cc) => {
          if (Math.abs(cc) < sp.hipX) return [0, 1];
          const t = (sp.tb * (sp.eHX - Math.abs(c))) / (sp.eHX - sp.hipX);
          return t > 0 ? [0, Math.min(sp.tb, t)] : null;
        },
        (_c, cc) => (Math.abs(cc) > sp.hipX && Math.abs(cc) < sp.kerabaX ? [sp.tb, 1] : null),
      ],
      pos: (c, a, out) => frontPos(side, c, a, out),
      vOf: (a) => (a * slopeMain) / sp.tileLen,
    };
    tiles.push(stripGeometry(strip));
    under.push(stripGeometry({ ...strip, flat: true, drop: 0.13, steps: Math.max(4, sp.steps >> 1), vOf: (a) => a * 3 }));
    eaveCaps(b, M, side, -sp.eHX, sp.eHX, colsX, (cc, out) => frontPos(side, cc, 0, out));
    const n = Math.round((2 * sp.eHX) / 0.6);
    const eave = Array.from({ length: n + 1 }, (_, i) => frontPos(side, lerp(-sp.eHX, sp.eHX, i / n), 0, v).clone().add(boardDrop));
    b.add(M.lacquer, sweepBox(eave, 0.12, 0.2, 1));

    for (const sx of [-1, 1]) {
      // 破風板 under the edge of the gable roof
      const barge = Array.from({ length: 9 }, (_, i) => frontPos(side, sx * (sp.kerabaX - 0.05), lerp(sp.tb, 1, i / 8), v).clone().add(new THREE.Vector3(0, -0.52, 0)));
      b.add(M.lacquer, sweepBox(barge, 0.1, 0.42, 1));
      // 降棟 from the ridge to the gable foot, running on as the 隅棟 to the eave corner
      const pts: THREE.Vector3[] = [];
      for (let i = 0; i <= 6; i++) pts.push(frontPos(side, sx * sp.hipX, lerp(1, sp.tb, i / 6), v).clone());
      for (let i = 1; i <= 8; i++) {
        const t = sp.tb * (1 - i / 8);
        pts.push(frontPos(side, sx * lerp(sp.eHX, sp.hipX, t / sp.tb), t, v).clone());
      }
      const tip = pts[pts.length - 1]!;
      const dir = tip.clone().sub(pts[pts.length - 2]!).setY(0).normalize();
      pts.push(tip.clone().addScaledVector(dir, 0.4).add(new THREE.Vector3(0, 0.25, 0)));
      ridge(b, M, pts, 0.36, 0.32);
      onigawara(b, M, tip.x + dir.x * 0.55, tip.y + 0.32, tip.z + dir.z * 0.55, Math.atan2(dir.x, dir.z), 0.9);
    }
  }

  const colsZ = evenCols(sp.eHZ, sp.pitch);
  for (const side of ["left", "right"] as const) {
    const strip: Strip = {
      c0: -sp.eHZ,
      c1: sp.eHZ,
      cols: colsZ,
      steps: Math.max(6, Math.round(sp.steps * sp.tb)),
      segs: [
        (c) => {
          const q = clamp01((sp.eHZ - Math.abs(c)) / (sp.eHZ - zb));
          return q > 0 ? [0, q] : null;
        },
      ],
      pos: (c, a, out) => sidePos(side, c, a, out),
      vOf: (a) => (a * slopeSide) / sp.tileLen,
    };
    tiles.push(stripGeometry(strip));
    under.push(stripGeometry({ ...strip, flat: true, drop: 0.13, vOf: (a) => a * 2 }));
    eaveCaps(b, M, side, -sp.eHZ, sp.eHZ, colsZ, (cc, out) => sidePos(side, cc, 0, out));
    const n = Math.round((2 * sp.eHZ) / 0.6);
    const eave = Array.from({ length: n + 1 }, (_, i) => sidePos(side, lerp(-sp.eHZ, sp.eHZ, i / n), 0, v).clone().add(boardDrop));
    b.add(M.lacquer, sweepBox(eave, 0.12, 0.2, 1));
  }

  // 妻壁: the triangular gable walls, set in from the edge of the gable roof
  const xw = sp.kerabaX - 0.75;
  const shape = new THREE.Shape();
  const yBase = yAt(sp.tb) - 0.8;
  shape.moveTo(-zb, yBase);
  for (let i = 0; i <= 16; i++) {
    const z = lerp(-zb, zb, i / 16);
    shape.lineTo(z, yAt(1 - Math.abs(z) / sp.eHZ) - 0.1);
  }
  shape.lineTo(zb, yBase);
  const gable = new THREE.ShapeGeometry(shape);
  for (const sx of [-1, 1]) {
    b.add(gableMat, gable, xf(sx * xw, 0, 0, 0, (sx * Math.PI) / 2));
    // 懸魚 hanging under the peak
    const yg = yAt(1) - 0.75;
    b.add(M.gold, new THREE.CylinderGeometry(0.28, 0.28, 0.06, 12), xf(sx * (sp.kerabaX - 0.02), yg, 0, 0, 0, Math.PI / 2));
    b.add(M.lacquer, new THREE.ConeGeometry(0.3, 0.7, 4), xf(sx * (sp.kerabaX - 0.04), yg - 0.5, 0, Math.PI, Math.PI / 2, 0, 1, 1, 0.25));
  }

  // 大棟
  const ridgeHalf = sp.hipX + 0.15;
  const y0 = yAt(1) - 0.15;
  const line = [-1, -0.5, 0, 0.5, 1].map((k) => new THREE.Vector3(k * ridgeHalf, y0, 0));
  ridge(b, M, line, sp.ridgeW, sp.ridgeH);
  for (const hh of [0.28, 0.56]) b.add(M.roofCap, sweepBox(line.map((p) => p.clone().add(new THREE.Vector3(0, sp.ridgeH * hh, 0))), sp.ridgeW + 0.07, 0.06, 1));
  // 雲型飾瓦 along both faces of the ridge
  const nCloud = Math.max(2, Math.round((2 * ridgeHalf) / 1.5));
  for (let i = 0; i < nCloud; i++) {
    const x = lerp(-ridgeHalf, ridgeHalf, (i + 0.5) / nCloud);
    for (const sz of [-1, 1])
      for (let k = -1; k <= 1; k++)
        b.add(M.roofCap, new THREE.SphereGeometry(0.11, 8, 6), xf(x + k * 0.13, y0 + sp.ridgeH * 0.42 + (k === 0 ? 0.06 : 0), sz * (sp.ridgeW / 2 + 0.03), 0, 0, 0, 1, 1, 0.45));
  }

  group.add(mesh(`${name}/tiles`, tiles, M.roofTile), mesh(`${name}/soffit`, under, M.soffit), b.build(`${name}/trim`));
  return { group, ridgeTopY: y0 + sp.ridgeH + sp.ridgeW * 0.46, ridgeHalf, hipX: sp.hipX };
}
