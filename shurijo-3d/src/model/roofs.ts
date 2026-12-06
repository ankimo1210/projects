// Tiled roofs. Every 丸瓦 row is real geometry: a slope is a set of tile columns,
// each a strip with a half-round section, clipped exactly along the hips.
import * as THREE from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { Mats } from "./materials";
import { buildOnigawara } from "./onigawara";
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

const OUT: Record<Side, THREE.Vector3> = {
  front: new THREE.Vector3(0, 0, 1),
  right: new THREE.Vector3(1, 0, 0),
  back: new THREE.Vector3(0, 0, -1),
  left: new THREE.Vector3(-1, 0, 0),
};

/**
 * The eave seen from below: a red 瓦当 in a collar of plaster at the end of each
 * 丸瓦, and two rows of ochre rafter ends under the soffit. `at` gives the roof
 * surface `inset` metres in from the eave on column `cc`.
 */
function eaveCaps(b: Batch, M: Mats, side: Side, c0: number, c1: number, cols: number, at: (cc: number, inset: number, out: THREE.Vector3) => THREE.Vector3 | null): void {
  const p = (c1 - c0) / cols;
  const r = 0.26 * p;
  const collar = new THREE.CylinderGeometry(r * 1.32, r * 1.32, 0.05, 10);
  const face = new THREE.CylinderGeometry(r * 0.92, r * 0.92, 0.04, 10);
  const rafter = new THREE.BoxGeometry(p * 0.42, 0.12, 0.12);
  const o = OUT[side];
  const v = new THREE.Vector3();
  for (let k = 0; k < cols; k++) {
    const cc = c0 + (k + 0.5) * p;
    if (!at(cc, 0, v)) continue;
    b.add(M.plaster, collar, xf(v.x, v.y + r * 0.3, v.z, Math.PI / 2, HEADING[side]));
    b.add(M.roofCap, face, xf(v.x + o.x * 0.03, v.y + r * 0.3, v.z + o.z * 0.03, Math.PI / 2, HEADING[side]));
    for (const inset of [0.22, 0.85]) {
      if (!at(cc + (inset > 0.5 ? p / 2 : 0), inset, v)) continue;
      b.add(M.ochre, rafter, xf(v.x, v.y - 0.21, v.z, 0, HEADING[side]));
    }
  }
}

/** 雲型飾瓦: a red cloud-shaped tile set flat against a plastered ridge. */
export function cloudTile(b: Batch, M: Mats, p: THREE.Vector3, side: THREE.Vector3, s: number): void {
  const ry = Math.atan2(side.x, side.z);
  const along = new THREE.Vector3(side.z, 0, -side.x);
  for (const k of [-1, 1]) b.add(M.roofCap, new THREE.SphereGeometry(0.075 * s, 8, 6), xf(p.x + along.x * k * 0.06 * s, p.y + 0.03 * s, p.z + along.z * k * 0.06 * s, 0, ry, 0, 1, 1, 0.4));
  b.add(M.roofCap, new THREE.ConeGeometry(0.1 * s, 0.14 * s, 4), xf(p.x, p.y - 0.06 * s, p.z, Math.PI, ry, 0, 1, 1, 0.35));
}

/**
 * A plastered ridge with a row of round tiles on top and 雲型飾瓦 spaced along
 * both faces, following points on the roof.
 */
export function ridge(b: Batch, M: Mats, pts: THREE.Vector3[], w: number, h: number, cloudEvery = 0.95): void {
  b.add(M.plaster, sweepBox(pts, w, h, 1));
  const top = pts.map((p) => p.clone().add(new THREE.Vector3(0, h + w * 0.1, 0)));
  b.add(M.roofCap, tube(top, w * 0.3, 8, 2));
  if (cloudEvery <= 0) return;
  const up = new THREE.Vector3(0, 1, 0);
  let carry = cloudEvery / 2;
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i]!;
    const c = pts[i + 1]!;
    const len = a.distanceTo(c);
    const side = new THREE.Vector3().crossVectors(c.clone().sub(a), up).normalize();
    while (carry < len) {
      const q = a.clone().lerp(c, carry / len);
      for (const sg of [-1, 1]) cloudTile(b, M, q.clone().addScaledVector(side, sg * (w / 2 + 0.012)).add(new THREE.Vector3(0, h * 0.52, 0)), side.clone().multiplyScalar(sg), Math.min(1.15, h / 0.34));
      carry += cloudEvery;
    }
    carry -= len;
  }
}

/** 鬼瓦: a glazed lion face closing the end of a ridge. `ry` is the way it looks. */
function onigawara(b: Batch, M: Mats, x: number, y: number, z: number, ry: number, s: number): void {
  const put = (mat: THREE.Material, g: THREE.BufferGeometry, lx: number, ly: number, lz: number, sx = 1, sy = 1, sz = 1, rz = 0) => {
    const o = new THREE.Vector3(lx * s, ly * s, lz * s).applyAxisAngle(new THREE.Vector3(0, 1, 0), ry);
    b.add(mat, g, xf(x + o.x, y + o.y, z + o.z, 0, ry, rz, s * sx, s * sy, s * sz));
  };
  put(M.teal, new THREE.SphereGeometry(0.3, 10, 8), 0, 0.3, 0, 1, 1, 0.7);
  put(M.glazeSkin, new THREE.SphereGeometry(0.17, 8, 6), 0, 0.22, 0.17, 1.2, 0.8, 0.7);
  for (const sx of [-1, 1]) {
    put(M.glazeWhite, new THREE.SphereGeometry(0.055, 6, 5), sx * 0.11, 0.36, 0.19);
    put(M.glazeBlack, new THREE.SphereGeometry(0.028, 6, 5), sx * 0.11, 0.36, 0.235);
    put(M.teal, new THREE.ConeGeometry(0.07, 0.26, 5), sx * 0.2, 0.62, 0, 1, 1, 0.6, -sx * 0.45);
  }
  put(M.glazeRed, new THREE.SphereGeometry(0.08, 6, 5), 0, 0.13, 0.2, 1.4, 0.5, 0.6);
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
  /** the front eave carried further out over the middle bays (庇), except within `gapHalf` of the axis where the 唐破風 stands */
  ext?: { halfW: number; len: number; gapHalf?: number };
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
    const gapHalf = side === "front" && sp.ext?.gapHalf ? Math.round(sp.ext.gapHalf / p) * p : 0;
    const t0 = (cc: number) => (Math.abs(cc) < extHalf && Math.abs(cc) > gapHalf ? tExt : 0);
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
    eaveCaps(b, M, side, -d.Uo, d.Uo, cols, (cc, inset, out) => (S.tmax(side, cc) > 0.02 ? S.pos(side, cc, t0(cc) + inset / (d.Wo - d.Wi), out) : null));
    // a bead of plaster under the tile ends
    // 茅負: the painted board closing the eave, in runs between the steps of the 庇
    const runs: Array<[number, number, number]> = !extHalf
      ? [[-d.Uo, d.Uo, 0]]
      : gapHalf
        ? [[-d.Uo, -extHalf, 0], [-extHalf, -gapHalf, tExt], [-gapHalf, gapHalf, 0], [gapHalf, extHalf, tExt], [extHalf, d.Uo, 0]]
        : [[-d.Uo, -extHalf, 0], [-extHalf, extHalf, tExt], [extHalf, d.Uo, 0]];
    for (const [u0, u1, t] of runs) {
      const n = Math.max(2, Math.round((u1 - u0) / 0.6));
      const pts = Array.from({ length: n + 1 }, (_, i) => S.pos(side, lerp(u0, u1, i / n), t, v).clone().add(new THREE.Vector3(0, -0.3, 0)));
      b.add(M.lacquer, sweepBox(pts, 0.12, 0.2, 1));
      b.add(M.plaster, sweepBox(pts.map((q) => q.clone().add(new THREE.Vector3(0, 0.2, 0))), 0.16, 0.07, 1));
    }
    if (extHalf) {
      // the cut ends of the 庇
      for (const u of gapHalf ? [-extHalf, -gapHalf, gapHalf, extHalf] : [-extHalf, extHalf]) {
        const pts = Array.from({ length: 5 }, (_, i) => S.pos(side, u, lerp(tExt, 0.05, i / 4), v).clone().add(new THREE.Vector3(0, -0.3, 0)));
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
      ridge(b, M, pts, 0.42, 0.36);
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
  /** Install the four measured lion tiles of the Seiden on its descending ridges. */
  seidenOnigawara?: boolean;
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
    eaveCaps(b, M, side, -sp.eHX, sp.eHX, colsX, (cc, inset, out) => (Math.abs(cc) < sp.eHX - 0.3 ? frontPos(side, cc, inset / sp.eHZ, out) : null));
    const n = Math.round((2 * sp.eHX) / 0.6);
    const eave = Array.from({ length: n + 1 }, (_, i) => frontPos(side, lerp(-sp.eHX, sp.eHX, i / n), 0, v).clone().add(boardDrop));
    b.add(M.lacquer, sweepBox(eave, 0.12, 0.2, 1));
    b.add(M.plaster, sweepBox(eave.map((q) => q.clone().add(new THREE.Vector3(0, 0.2, 0))), 0.16, 0.07, 1));

    for (const sx of [-1, 1]) {
      // 破風板 under the edge of the gable roof
      const edge = (dy: number, inset: number) => Array.from({ length: 9 }, (_, i) => frontPos(side, sx * (sp.kerabaX - inset), lerp(sp.tb, 1, i / 8), v).clone().add(new THREE.Vector3(0, dy, 0)));
      b.add(M.lacquer, sweepBox(edge(-0.52, 0.05), 0.1, 0.42, 1));
      // 螻羽: a band of plaster along the verge, with a row of 掛瓦 looking out over the gable end
      b.add(M.plaster, sweepBox(edge(0.02, 0.2), 0.42, 0.13, 1));
      const verge = edge(-0.02, 0);
      for (let i = 0; i < verge.length - 1; i++)
        for (const q of [0.25, 0.75]) {
          const at = verge[i]!.clone().lerp(verge[i + 1]!, q);
          b.add(M.plaster, new THREE.CylinderGeometry(0.085, 0.085, 0.05, 10), xf(at.x, at.y, at.z, 0, 0, Math.PI / 2));
          b.add(M.roofCap, new THREE.CylinderGeometry(0.06, 0.06, 0.04, 10), xf(at.x + sx * 0.03, at.y, at.z, 0, 0, Math.PI / 2));
        }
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
      ridge(b, M, pts, 0.42, 0.36);
      const foot = pts[6]!;
      if (sp.seidenOnigawara) {
        // Each opposing façade carries one pair. Their handedness is provisional.
        const open = sx > 0;
        const lion = buildOnigawara(M, `seiden/onigawara-${side}-${open ? "a" : "un"}`, open);
        lion.rotation.y = HEADING[side];
        lion.position.copy(foot);
        lion.position.y += 0.29;
        group.add(lion);
      } else {
        onigawara(b, M, tip.x + dir.x * 0.45, tip.y + 0.52, tip.z + dir.z * 0.45, Math.atan2(dir.x, dir.z), 0.8);
        onigawara(b, M, foot.x + sx * 0.05, foot.y + 0.36, foot.z + (side === "front" ? 0.3 : -0.3), HEADING[side], 1.1);
      }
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
    eaveCaps(b, M, side, -sp.eHZ, sp.eHZ, colsZ, (cc, inset, out) => (Math.abs(cc) < sp.eHZ - 0.3 ? sidePos(side, cc, inset / (sp.eHX - sp.hipX), out) : null));
    const n = Math.round((2 * sp.eHZ) / 0.6);
    const eave = Array.from({ length: n + 1 }, (_, i) => sidePos(side, lerp(-sp.eHZ, sp.eHZ, i / n), 0, v).clone().add(boardDrop));
    b.add(M.lacquer, sweepBox(eave, 0.12, 0.2, 1));
    b.add(M.plaster, sweepBox(eave.map((q) => q.clone().add(new THREE.Vector3(0, 0.2, 0))), 0.16, 0.07, 1));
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
  ridge(b, M, line, sp.ridgeW, sp.ridgeH, 1.05);

  group.add(mesh(`${name}/tiles`, tiles, M.roofTile), mesh(`${name}/soffit`, under, M.soffit), b.build(`${name}/trim`));
  return { group, ridgeTopY: y0 + sp.ridgeH + sp.ridgeW * 0.4, ridgeHalf, hipX: sp.hipX };
}

// ---------------------------------------------------------------------------
// 切妻造: two plain slopes, for the corridors beside the Seiden.

export interface GableSpec {
  /** half length along the ridge (X) and half depth to the eaves (Z) */
  hx: number;
  hz: number;
  yEave: number;
  rise: number;
  pitch: number;
  tileLen: number;
}

export function buildGableRoof(M: Mats, sp: GableSpec, name: string): THREE.Group {
  const f = curve(0.8);
  const group = new THREE.Group();
  group.name = name;
  const b = new Batch();
  const tiles: THREE.BufferGeometry[] = [];
  const under: THREE.BufferGeometry[] = [];
  const cols = evenCols(sp.hx, sp.pitch);
  const slope = Math.hypot(sp.hz, sp.rise);
  const v = new THREE.Vector3();
  for (const side of ["front", "back"] as const) {
    const pos = (c: number, t: number, out: THREE.Vector3) => place(side, c, sp.hz * (1 - t), sp.yEave + sp.rise * f(t), out);
    const strip: Strip = { c0: -sp.hx, c1: sp.hx, cols, steps: 8, segs: [() => [0, 1]], pos, vOf: (a) => (a * slope) / sp.tileLen };
    tiles.push(stripGeometry(strip));
    under.push(stripGeometry({ ...strip, flat: true, drop: 0.13, steps: 4, vOf: (a) => a * 2 }));
    eaveCaps(b, M, side, -sp.hx, sp.hx, cols, (cc, inset, out) => pos(cc, inset / sp.hz, out));
    const eave = [-1, 0, 1].map((k) => pos(k * sp.hx, 0, v).clone().add(new THREE.Vector3(0, -0.3, 0)));
    b.add(M.lacquer, sweepBox(eave, 0.12, 0.2, 1));
    for (const sx of [-1, 1]) {
      const barge = Array.from({ length: 5 }, (_, i) => pos(sx * (sp.hx - 0.05), i / 4, v).clone().add(new THREE.Vector3(0, -0.5, 0)));
      b.add(M.lacquer, sweepBox(barge, 0.1, 0.4, 1));
      b.add(M.plaster, sweepBox(barge.map((q) => q.clone().add(new THREE.Vector3(0, 0.52, 0))), 0.4, 0.12, 1));
    }
  }
  ridge(b, M, [-1, 0, 1].map((k) => new THREE.Vector3(k * sp.hx, sp.yEave + sp.rise - 0.1, 0)), 0.42, 0.4);
  group.add(mesh(`${name}/tiles`, tiles, M.roofTile), mesh(`${name}/soffit`, under, M.soffit), b.build(`${name}/trim`));
  return group;
}
