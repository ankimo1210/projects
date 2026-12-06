// 御庭 and the buildings that enclose it. Only the courtyard's overall size is
// published (東西約40m・南北約44m); the halls are estimates from photographs.
import * as THREE from "three";
import { HALLS, UNA } from "../dims";
import { senMaterial, type BayMats, type Mats } from "./materials";
import { buildIrimoya, SIDES } from "./roofs";
import { PLATFORM_FRONT, STAIR_FOOT } from "./seiden";
import { Batch, prismGeo } from "./util";
import { barRun, postRun, wallRun } from "./walls";

interface HallSpec {
  name: string;
  len: number;
  depth: number;
  wallH: number;
  baseH: number;
  storeys: 1 | 2;
  /** 弁柄 lacquer, or bare timber as on the 南殿 and 番所 */
  painted: boolean;
  /** gateways through the front and back walls: centre offset and width */
  gates?: Array<{ x: number; w: number }>;
}

const split = (len: number, target: number) => {
  const n = Math.max(2, Math.round(len / target));
  return Array.from({ length: n }, () => len / n);
};

/** A hall with its long side along X and its front toward +Z. */
function buildHall(M: Mats, sp: HallSpec): THREE.Group {
  const group = new THREE.Group();
  group.name = sp.name;
  const b = new Batch();
  const bay: BayMats = sp.painted ? M.red : M.plainWood;
  const frame = sp.painted ? M.lacquer : M.wood;
  const hx = sp.len / 2;
  const hz = sp.depth / 2;
  const y0 = sp.baseH;
  const y1 = sp.baseH + sp.wallH;
  b.box(M.stone, sp.len + 1.2, sp.baseH, sp.depth + 1.2, 0, 0, 0, 0, 4);

  for (const side of SIDES) {
    const frontBack = side === "front" || side === "back";
    const bays = split(frontBack ? sp.len : sp.depth, 2.6);
    const half = frontBack ? hz : hx;
    const len = frontBack ? sp.len : sp.depth;
    const gateAt = (i: number) => {
      if (!frontBack || !sp.gates) return false;
      const sgn = side === "front" ? 1 : -1;
      const uc = -len / 2 + (i + 0.5) * bays[0]!;
      return sp.gates.some((g) => Math.abs(uc - sgn * g.x) < g.w / 2);
    };
    if (sp.storeys === 2) {
      const ym = y0 + sp.wallH * 0.52;
      wallRun(b, side, bays, half - 0.08, y0 + 0.2, ym - 0.15, () => bay.grid);
      wallRun(b, side, bays, half - 0.08, ym + 0.1, y1 - 0.15, () => bay.bars);
      barRun(b, frame, side, -len / 2, len / 2, half, ym - 0.15, 0.25, 0.4);
      barRun(b, frame, side, -len / 2, len / 2, half + 0.4, ym + 0.12, 0.06, 0.85, 0.36);
    } else {
      wallRun(b, side, bays, half - 0.08, y0 + 0.2, y1 - 0.15, (i) => (gateAt(i) ? null : bay.grid));
    }
    postRun(b, () => frame, side, bays, half, y0, y1, 0.17);
    barRun(b, frame, side, -len / 2, len / 2, half, y0, 0.2, 0.4);
    barRun(b, frame, side, -len / 2, len / 2, half, y1 - 0.2, 0.22, 0.42);
  }
  if (sp.gates) {
    // a dark passage right through the building, with a stone sill
    b.box(M.dark, sp.len - 0.4, sp.wallH - 0.3, sp.depth - 0.5, 0, y0, 0);
    for (const g of sp.gates) {
      b.box(M.stone, g.w + 1.6, sp.baseH + 0.02, sp.depth + 3.4, g.x, 0, 0, 0, 4);
      for (const sz of [-1, 1]) for (const sx of [-1, 1]) b.box(frame, 0.34, sp.wallH - 0.2, 0.34, g.x + sx * (g.w / 2 + 0.1), y0, sz * hz);
    }
  }

  const over = 1.5;
  const eHX = hx + over;
  const eHZ = hz + over;
  const tb = 0.58;
  const hipX = eHX - eHZ * tb * 0.95;
  const roof = buildIrimoya(M, {
    eHX, eHZ, yEave: y1, rise: eHZ * 0.52, a: 0.65, lift: 0.6, tb, hipX, kerabaX: hipX + 1.1,
    pitch: 0.32, tileLen: 0.2, steps: 14, ridgeW: 0.42, ridgeH: 0.5,
  }, frame, `${sp.name}/roof`);
  group.add(b.build(`${sp.name}/body`), roof.group);
  return group;
}

export function buildPrecinct(M: Mats): THREE.Group {
  const precinct = new THREE.Group();
  precinct.name = "precinct";
  const z0 = PLATFORM_FRONT;
  const z1 = z0 + UNA.ew;
  const hx = UNA.ns / 2;
  const b = new Batch();

  // 御庭: bands of red and pale 磚 lying parallel to the Seiden's front
  const una = new THREE.Mesh(new THREE.PlaneGeometry(UNA.ns, UNA.ew), senMaterial(UNA.ns, UNA.ew, 3.3, 2.1));
  una.name = "una/pavement";
  una.rotation.x = -Math.PI / 2;
  una.position.set(0, 0, (z0 + z1) / 2);
  una.receiveShadow = true;

  // 浮道: from the centre gate of the 奉神門 to the stair, a few degrees off the Seiden's axis
  const gateX = 2.2;
  const w = 1.8;
  b.add(M.redTile, prismGeo([[-w, STAIR_FOOT], [w, STAIR_FOOT], [gateX + w, z1], [gateX - w, z1]], 0, 0.04, 2.4));

  // the ground the precinct stands on
  b.box(M.paving, 700, 0.5, 700, 0, -0.53, 30, 0, 4);
  // inside the lines of 高欄 at the sides, between the 基壇 and the halls
  b.box(M.paving, UNA.ns + 12, 0.02, 4, 0, -0.02, z0 - 2, 0, 4);

  const hall = (sp: HallSpec, x: number, z: number, ry: number) => {
    const g = buildHall(M, sp);
    g.position.set(x, 0, z);
    g.rotation.y = ry;
    precinct.add(g);
  };
  const H = HALLS;
  // 北殿: lacquered, on the north side, its front toward the courtyard
  hall({ name: "hokuden", len: H.hokuden.len, depth: H.hokuden.depth, wallH: H.hokuden.wallH, baseH: 0.7, storeys: 1, painted: true }, -hx - H.hokuden.depth / 2 - 0.6, z0 + 1 + H.hokuden.len / 2, Math.PI / 2);
  // 南殿 (two storeys) and 番所, both left as bare timber
  hall({ name: "nanden", len: H.nanden.len, depth: H.nanden.depth, wallH: H.nanden.wallH, baseH: 0.7, storeys: 2, painted: false }, hx + H.nanden.depth / 2 + 0.6, z0 + 0.5 + H.nanden.len / 2, -Math.PI / 2);
  hall({ name: "bansho", len: H.bansho.len, depth: H.bansho.depth, wallH: H.bansho.wallH, baseH: 0.7, storeys: 1, painted: false }, hx + H.bansho.depth / 2 + 0.6, z0 + 0.5 + H.nanden.len + 3.2 + H.bansho.len / 2, -Math.PI / 2);
  // 奉神門: three gateways, the centre one for the king and for envoys
  hall({ name: "houshinmon", len: H.houshinmon.len, depth: H.houshinmon.depth, wallH: H.houshinmon.wallH, baseH: 0.45, storeys: 1, painted: true, gates: [{ x: 0, w: 3.6 }, { x: -10, w: 2.9 }, { x: 10, w: 2.9 }] }, gateX, z1 + H.houshinmon.depth / 2 + 1.2, Math.PI);

  precinct.add(una, b.build("precinct/ground"));
  return precinct;
}
