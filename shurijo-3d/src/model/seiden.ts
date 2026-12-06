// 首里城正殿: 木造二重三階建て・入母屋造・本瓦葺, 桁行11間・梁間7間,
// 正面中央5間庇及び3間向拝付き. The two corridors that join its sides are here too.
import * as THREE from "three";
import { BAYS_X, BAYS_Z, CORRIDORS, ELEV, FRONT, KOHAI, KOHAI_PROJ, LOWER_D, RIDGE_DRAGON, SEIDEN, WALL } from "../dims";
import { crownDragon, dragonPillar, reliefDragon, ridgeDragon } from "./dragon";
import type { Mats } from "./materials";
import { buildGableRoof, buildIrimoya, buildSkirtRoof, cloudTile, ridge, SIDES, stripGeometry, type Side } from "./roofs";
import { Batch, lerp, prismGeo, rng, sweepBox, tube, V, xf } from "./util";
import { block, panel } from "./walls";

const HX = SEIDEN.lowerW / 2;
const HZ = LOWER_D / 2;
const UX = SEIDEN.upperW / 2;
const UZ = SEIDEN.upperD / 2;
const P = SEIDEN.platformH;
const FLOOR = WALL.floor;
const Z_KOHAI = HZ + KOHAI_PROJ;
const KARAHAFU_RIDGE_BACK = UZ + 0.4;
/** front edge of the 基壇, where the stair begins */
export const PLATFORM_FRONT = Z_KOHAI + 1.9;
const STEPS = 10;
const TREAD = 0.36;
const RISER = P / STEPS;
const RUN = (STEPS - 1) * TREAD;
/** where the stair meets the pavement */
export const STAIR_FOOT = PLATFORM_FRONT + RUN;
const PH = FRONT.platformHalf;
/** the front walls of the corridors; the 基壇 runs back as far as these */
const Z_WING = HZ - 1.0;
/** the four 向拝 columns stand on the lines of the three middle bays */
const COL_X = [-BAYS_X[5]! / 2 - BAYS_X[4]!, -BAYS_X[5]! / 2, BAYS_X[5]! / 2, BAYS_X[5]! / 2 + BAYS_X[4]!] as const;
const POST = 0.16;

const baysFor = (side: Side) => (side === "front" || side === "back" ? BAYS_X : BAYS_Z);
const halfFor = (side: Side) => (side === "front" || side === "back" ? HZ : HX);
const total = (a: readonly number[]) => a.reduce((s, v) => s + v, 0);

// ---------------------------------------------------------------------------
// 基壇

/** 石高欄 in dark sandstone between two points: 地覆, 平桁, 架木 and posts with 宝珠. */
function balustrade(b: Batch, M: Mats, a: THREE.Vector3, c: THREE.Vector3): void {
  const m = M.railStone;
  const H = 0.95;
  const n = Math.max(1, Math.round(a.distanceTo(c) / 1.8));
  const lifted = (dy: number) => [a.clone().add(V(0, dy, 0)), c.clone().add(V(0, dy, 0))];
  b.add(m, sweepBox(lifted(0), 0.24, 0.12, 4));
  b.add(m, sweepBox(lifted(0.44), 0.1, 0.1, 4));
  b.add(m, sweepBox(lifted(H - 0.16), 0.15, 0.12, 4));
  for (let i = 0; i <= n; i++) {
    const p = a.clone().lerp(c, i / n);
    b.box(m, 0.2, H + 0.04, 0.2, p.x, p.y, p.z);
    b.box(m, 0.27, 0.05, 0.27, p.x, p.y + H + 0.04, p.z);
    b.sphere(m, 0.1, xf(p.x, p.y + H + 0.18, p.z, 0, 0, 0, 1, 1.15, 1), 8);
    if (i === n) break;
    // 束 between the rails, two to a span
    for (const t of [1 / 3, 2 / 3]) {
      const q = a.clone().lerp(c, (i + t) / n);
      b.box(m, 0.09, 0.34, 0.09, q.x, q.y + 0.12, q.z);
      b.box(m, 0.07, 0.26, 0.07, q.x, q.y + 0.54, q.z);
    }
  }
}

/** 持送り石: the row of corbels with hanging pendants that carries the 高欄 out past the face of the 基壇. */
function corbels(b: Batch, M: Mats, a: THREE.Vector3, c: THREE.Vector3, out: THREE.Vector3): void {
  const n = Math.max(1, Math.round(a.distanceTo(c) / 0.95));
  const ry = Math.atan2(out.x, out.z);
  for (let i = 0; i < n; i++) {
    const p = a.clone().lerp(c, (i + 0.5) / n);
    b.add(M.railStone, new THREE.BoxGeometry(0.22, 0.2, 0.5), xf(p.x + out.x * 0.16, P - 0.12, p.z + out.z * 0.16, 0, ry));
    b.add(M.railStone, new THREE.CylinderGeometry(0.12, 0.05, 0.5, 4), xf(p.x + out.x * 0.3, P - 0.47, p.z + out.z * 0.3, 0, ry + Math.PI / 4));
    b.sphere(M.railStone, 0.065, xf(p.x + out.x * 0.3, P - 0.76, p.z + out.z * 0.3), 6);
  }
}

function buildPlatform(M: Mats): THREE.Group {
  const b = new Batch();
  const zBack = -HZ - 1.2;
  // the 基壇 proper, before the building and the corridors, and the podium under the building
  const D = PLATFORM_FRONT - Z_WING;
  const zc = (PLATFORM_FRONT + Z_WING) / 2;
  b.box(M.weathered, 2 * PH, P, D, 0, 0, zc, 0, 3);
  b.box(M.weathered, 2 * (HX + 1.0), P, Z_WING - zBack, 0, 0, (Z_WING + zBack) / 2, 0, 3);
  b.box(M.stone, 2 * PH + 0.1, 0.2, D + 0.1, 0, P - 0.21, zc, 0, 4);
  b.box(M.paving, 2 * PH - 0.3, 0.03, D - 0.3, 0, P - 0.02, zc, 0, 4);

  // the building stands two steps above the 基壇, and its floor runs out under the 向拝
  b.box(M.whiteStone, 2 * (HX + 0.85), 0.18, 2 * (HZ + 0.85), 0, P, 0);
  b.box(M.whiteStone, 2 * (HX + 0.5), FLOOR - P - 0.18, 2 * (HZ + 0.5), 0, P + 0.18, 0);
  const zFloor = Z_KOHAI + 0.5;
  b.box(M.whiteStone, 2 * (COL_X[3] + 0.75), FLOOR - P, zFloor - HZ, 0, P, (HZ + zFloor) / 2);
  b.box(M.whiteStone, 2 * COL_X[2] + 0.5, 0.18, 0.36, 0, P, zFloor + 0.18);

  // 石階段: it widens toward the foot (末広がり)
  const hw = (z: number) => lerp(FRONT.stairTopHalf, FRONT.stairFootHalf, (z - PLATFORM_FRONT) / RUN);
  for (let k = 1; k < STEPS; k++) {
    const z0 = PLATFORM_FRONT + (STEPS - 1 - k) * TREAD;
    const z1 = z0 + TREAD;
    b.add(M.weathered, prismGeo([[-hw(z0), z0 - 0.01], [hw(z0), z0 - 0.01], [hw(z1), z1], [-hw(z1), z1]], 0, k * RISER, 3));
    // 耳石: the stepped cheeks the rails stand on
    for (const s of [-1, 1]) b.add(M.weathered, prismGeo([[s * hw(z0), z0 - 0.01], [s * (hw(z0) + 0.22), z0 - 0.01], [s * (hw(z1) + 0.22), z1], [s * hw(z1), z1]], 0, k * RISER + 0.2, 3));
  }

  const zRail = PLATFORM_FRONT + 0.12;
  const xEnd = PH + 0.12;
  // side stairs at both ends of the 基壇
  const zs0 = PLATFORM_FRONT - 2.7;
  for (const s of [-1, 1]) {
    // along the front, down the main stair, and round the end to the corridor
    balustrade(b, M, V(s * (FRONT.stairTopHalf + 0.5), P - 0.02, zRail), V(s * PH, P - 0.02, zRail));
    balustrade(b, M, V(s * (FRONT.stairTopHalf + 0.11), P + 0.1, PLATFORM_FRONT + 0.1), V(s * (FRONT.stairFootHalf + 0.11), RISER + 0.2, STAIR_FOOT - 0.12));
    balustrade(b, M, V(s * xEnd, P - 0.02, zs0 - 0.12), V(s * xEnd, P - 0.02, Z_WING + 0.25));
    corbels(b, M, V(s * (FRONT.stairTopHalf + 0.4), 0, PLATFORM_FRONT), V(s * PH, 0, PLATFORM_FRONT), V(0, 0, 1));
    corbels(b, M, V(s * PH, 0, zs0 - 0.2), V(s * PH, 0, Z_WING + 0.2), V(s, 0, 0));
    for (let k = 1; k < STEPS; k++) {
      const x = PH + (STEPS - 1 - k + 0.5) * TREAD;
      b.box(M.weathered, TREAD + 0.01, k * RISER, PLATFORM_FRONT - zs0, s * x, 0, (PLATFORM_FRONT + zs0) / 2, 0, 3);
    }
    for (const z of [zRail, zs0 - 0.12]) balustrade(b, M, V(s * (PH + 0.1), P - 0.02, z), V(s * (PH + RUN - 0.1), RISER, z));
    // 台石 under the 大龍柱
    const zd = STAIR_FOOT - 0.3;
    b.box(M.stone, 1.15, FRONT.dragonBaseH, 1.15, s * FRONT.dragonX, 0, zd, 0, 4);
    b.box(M.stone, 1.28, 0.14, 1.28, s * FRONT.dragonX, FRONT.dragonBaseH - 0.14, zd, 0, 4);
  }
  return b.build("seiden/platform");
}

// ---------------------------------------------------------------------------
// Walls

/** 連子窓: upright bars before a dark opening, tied at half height. */
function lattice(b: Batch, M: Mats, side: Side, u0: number, u1: number, face: number, y0: number, y1: number, pitch = 0.125): void {
  panel(b, M.dark, side, u0, u1, face + 0.01, y0, y1);
  const n = Math.max(2, Math.round((u1 - u0) / pitch));
  for (let i = 1; i < n; i++) {
    const u = lerp(u0, u1, i / n);
    block(b, M.lacquer, side, u - 0.018, u + 0.018, face + 0.05, y0, y1, 0.04);
  }
  block(b, M.lacquer, side, u0, u1, face + 0.05, (y0 + y1) / 2 - 0.025, (y0 + y1) / 2 + 0.025, 0.05);
}

/** A framed opening filled with `mat` (障子, doors, painted panels). */
function framed(b: Batch, M: Mats, mat: THREE.Material, side: Side, u0: number, u1: number, face: number, y0: number, y1: number, uRange: readonly [number, number] = [0, 1]): void {
  panel(b, mat, side, u0, u1, face + 0.03, y0, y1, 0, uRange);
  const t = 0.07;
  for (const y of [y0 - t, y1]) block(b, M.lacquerDark, side, u0 - t, u1 + t, face + 0.03, y, y + t, 0.08);
  for (const u of [u0 - t, u1]) block(b, M.lacquerDark, side, u, u + t, face + 0.03, y0, y1, 0.08);
}

/** Which bays of a wall have a 障子 window on the ground floor; `j` counts in from the nearer corner. */
function hasShoji(side: Side, j: number): boolean {
  if (side === "front") return j !== 1 && j !== 5;
  if (side === "back") return j !== 1;
  return j === 1 || j === 3;
}

function buildLowerBody(M: Mats): THREE.Group {
  const b = new Batch();
  const W = WALL;
  const yTop = ELEV.lowerEave - 0.2;
  // 霧除: a steep apron of boards between the two rows of windows
  const run = 0.62;
  const drop = W.hoodTop - W.hoodBottom;
  const yMid = (W.hoodTop + W.hoodBottom) / 2;
  for (const side of SIDES) {
    const bays = baysFor(side);
    const half = halfFor(side);
    const face = half - 0.1;
    const len = total(bays);
    const n = bays.length;
    const front = side === "front";
    panel(b, M.plank, side, -len / 2, len / 2, face, FLOOR, yTop, 2);
    // 貫 and 長押 that divide the wall
    block(b, M.lacquerDark, side, -len / 2, len / 2, half, FLOOR, FLOOR + 0.3, 0.3);
    block(b, M.lacquer, side, -len / 2, len / 2, half, W.win1Top + 0.07, W.win1Top + 0.21, 0.26);
    block(b, M.lacquer, side, -len / 2, len / 2, half, W.hoodTop - 0.07, W.hoodTop + 0.06, 0.3);
    block(b, M.lacquer, side, -len / 2, len / 2, half, W.win2Top, W.win2Top + 0.14, 0.28);
    block(b, M.lacquer, side, -len / 2, len / 2, half, yTop - 0.02, yTop + 0.24, 0.46);

    const kohaiEdge = COL_X[3] + POST;
    const spans: Array<[number, number]> = front ? [[-len / 2 - run, -kohaiEdge], [kohaiEdge, len / 2 + run]] : [[-len / 2 - run, len / 2 + run]];
    for (const [u0, u1] of spans) {
      block(b, M.plank, side, u0, u1, half + run / 2 + 0.02, yMid - 0.025, yMid + 0.025, Math.hypot(run, drop), Math.atan2(drop, run), 2);
      block(b, M.lacquerDark, side, u0, u1, half + run + 0.02, W.hoodBottom - 0.08, W.hoodBottom + 0.05, 0.07);
    }

    let u = -len / 2;
    for (let i = 0; i <= n; i++) {
      // 柱 on every bay line, and the arm that carries the 霧除
      block(b, M.lacquer, side, u - POST, u + POST, half, FLOOR, yTop, 2 * POST);
      if (spans.some(([u0, u1]) => u > u0 + 0.5 && u < u1 - 0.5)) block(b, M.lacquer, side, u - 0.05, u + 0.05, half + run / 2, W.hoodBottom - 0.02, W.hoodBottom + 0.07, run);
      const w = bays[i];
      if (w === undefined) break;
      const u0 = u + POST;
      const u1 = u + w - POST;
      const uc = u + w / 2;
      const j = Math.min(i, n - 1 - i);
      const underKohai = front && j >= 4;
      if (!underKohai) lattice(b, M, side, u0, u1, face, W.hoodTop + 0.06, W.win2Top);
      if (front && j === 5) {
        // the entrance: slatted doors, a painted 欄間 and a lattice transom
        framed(b, M, M.door, side, u0 + 0.05, u1 - 0.05, face, FLOOR + 0.3, W.win1Top);
        framed(b, M, M.doorRanma, side, u0 + 0.05, u1 - 0.05, face, W.win1Top + 0.16, W.win1Top + 0.66);
        lattice(b, M, side, u0, u1, face, W.win1Top + 0.8, KOHAI.columnTop - 0.1, 0.16);
      } else if (hasShoji(side, j)) {
        framed(b, M, M.shoji, side, uc - 0.5, uc + 0.5, face, W.win1Bottom, W.win1Top);
      }
      if (front && j === 4) {
        // a gilded 獅子 either side of the entrance, each looking toward it
        framed(b, M, M.lionPanel, side, u0 + 0.05, u1 - 0.05, face, W.win1Top + 0.16, W.win1Top + 1.08, i < n / 2 ? [0, 1] : [1, 0]);
        lattice(b, M, side, u0, u1, face, W.win1Top + 1.24, KOHAI.columnTop - 0.1, 0.16);
      }
      u += w;
    }
  }
  return b.build("seiden/lower-body");
}

function buildUpperBody(M: Mats): THREE.Group {
  const b = new Batch();
  const y0 = ELEV.upperBase - 0.5;
  const y1 = ELEV.upperEave - 0.12;
  for (const side of SIDES) {
    const frontBack = side === "front" || side === "back";
    const bays = (frontBack ? BAYS_X : BAYS_Z).slice(1, -1);
    const half = frontBack ? UZ : UX;
    const len = total(bays);
    // the third storey is a blind band of boards between posts
    panel(b, M.plank, side, -len / 2, len / 2, half - 0.08, y0, y1, 2);
    block(b, M.lacquer, side, -len / 2, len / 2, half, y1 - 0.24, y1, 0.44);
    block(b, M.lacquerDark, side, -len / 2, len / 2, half, y1 - 0.62, y1 - 0.54, 0.2);
    let u = -len / 2;
    for (let i = 0; i <= bays.length; i++) {
      block(b, M.lacquer, side, u - 0.15, u + 0.15, half, y0, y1, 0.3);
      u += bays[i] ?? 0;
    }
  }
  return b.build("seiden/upper-body");
}

// ---------------------------------------------------------------------------
// 向拝 and 唐破風

/** The carving in the gable, built about z = 0 on the face of the white ground. */
function gableRelief(M: Mats, top: (x: number) => number): Batch {
  const r = new Batch();
  const y0 = KOHAI.gableBase;
  const yJ = y0 + 0.72;
  const flat = (z: number, sz = 0.35) => xf(0, 0, z, 0, 0, 0, 1, 1, sz);
  // 火焔宝珠: a golden jewel wrapped in red flame, and the red heart at the apex
  r.sphere(M.gold, 0.16, xf(0, yJ, 0.08, 0, 0, 0, 1, 1, 0.5), 14);
  for (let i = 0; i < 7; i++) {
    const a = ((i - 3) / 3) * 1.9;
    const len = 0.46 - Math.abs(a) * 0.12;
    r.add(M.glazeRed, new THREE.ConeGeometry(0.085, len, 5), xf(Math.sin(a) * (0.2 + len / 2), yJ + Math.cos(a) * (0.2 + len / 2), 0.05, 0, 0, -a, 1, 1, 0.45));
  }
  for (const s of [-1, 1]) r.sphere(M.glazeRed, 0.11, xf(s * 0.085, y0 + 1.4, 0.06, 0, 0, 0, 1, 1, 0.4), 8);
  r.add(M.glazeRed, new THREE.ConeGeometry(0.16, 0.22, 4), xf(0, y0 + 1.27, 0.06, Math.PI, 0, 0, 1, 1, 0.3));
  r.sphere(M.teal, 0.13, xf(0, y0 + 0.2, 0.04, 0, 0, 0, 1.6, 0.7, 0.3), 8);

  // the bold dark frame round the jewel, a 火灯 arch: wide feet that sweep in and up to a point
  const half = [V(1.82, y0 + 0.18, 0), V(1.45, y0 + 0.21, 0), V(1.06, y0 + 0.45, 0), V(0.84, y0 + 0.86, 0), V(0.56, y0 + 1.14, 0), V(0.16, y0 + 1.25, 0)];
  const arch = [...half.map((q) => V(-q.x, q.y, 0)), ...half.reverse()];
  r.add(M.navy, tube(arch, 0.14, 8, 5), flat(0.05));
  for (const s of [-1, 1]) {
    r.sphere(M.navy, 0.3, xf(s * 1.32, y0 + 0.24, 0.04, 0, 0, s * 0.2, 1.55, 0.7, 0.22), 12);
    r.sphere(M.navy, 0.2, xf(s * 0.62, y0 + 0.2, 0.04, 0, 0, 0, 1.3, 0.75, 0.25), 10);
    r.add(M.navy, tube([V(s * 0.84, y0 + 0.86, 0), V(s * 0.58, y0 + 0.62, 0), V(s * 0.62, y0 + 0.3, 0)], 0.09, 8, 4), flat(0.05));
    // a small cloud inside the frame, either side of the jewel
    for (let k = 0; k < 3; k++) r.sphere(k === 1 ? M.cloudBlue : M.teal, 0.1 - k * 0.012, xf(s * (0.5 + (k - 1) * 0.02), y0 + 0.86 - k * 0.14, 0.03, 0, 0, 0, 1, 0.9, 0.3), 8);
    // 金龍, its head toward the jewel and its body coiling away into the corner
    const path = Array.from({ length: 16 }, (_, i) => {
      const q = i / 15;
      return V(s * (2.05 + 1.85 * q), lerp(y0 + 0.74, y0 + 0.3, q) + 0.2 * (1 - 0.5 * q) * Math.sin(q * Math.PI * 3), 0.16);
    });
    reliefDragon(r, M, path, (-s * Math.PI) / 2, 0.15, 0.46);
  }
  // 瑞雲 filling what is left of the ground, the same on both sides
  const rand = rng(77);
  const mats = [M.teal, M.navy, M.cloudGreen, M.glazeRed, M.teal, M.cloudBlue];
  for (let i = 0; i < 40; i++) {
    const x = 1.9 + rand() * 2.3;
    const y = lerp(y0 + 0.12, top(x + 0.3) - 0.14, rand());
    if (y < y0 + 0.1) continue;
    const mat = mats[i % mats.length]!;
    for (const s of [-1, 1]) for (let k = 0; k < 3; k++) r.sphere(mat, 0.11 - k * 0.02, xf(s * (x + k * 0.13), y + (k === 1 ? 0.05 : 0), 0.02, 0, 0, 0, 1, 0.8, 0.3), 8);
  }
  return r;
}

/** 雲形の持送り: a white cloud-shaped block that parts the panels of the frieze. */
function cloudBracket(b: Batch, M: Mats, x: number, y0: number, y1: number, z: number): void {
  const h = y1 - y0;
  b.box(M.gofun, 0.62, h, 0.3, x, y0, z);
  for (const s of [-1, 1]) {
    b.sphere(M.gofun, h * 0.6, xf(x + s * 0.34, y0 + h * 0.62, z, 0, 0, 0, 1, 0.75, 0.55), 10);
    b.sphere(M.gofun, h * 0.42, xf(x + s * 0.5, y0 + h * 0.3, z, 0, 0, 0, 1, 0.75, 0.55), 8);
  }
  b.sphere(M.gold, 0.06, xf(x, y0 + h * 0.5, z + 0.16, 0, 0, 0, 1, 1, 0.5), 8);
}

/** 唐破風: the cusped gable over the 向拝, with its carved and painted 妻飾. */
function buildKarahafu(M: Mats): THREE.Group {
  const KW = FRONT.karahafuHalf;
  const BAND = KOHAI.vergeBand;
  const BOARD = KOHAI.vergeBoard;
  const DEEP = BAND + BOARD + 0.02;
  // the tile surface: a broad crown that sweeps out nearly level at the ends
  const yEnd = KOHAI.roofEnd + DEEP;
  const KH = KOHAI.roofCrown - yEnd;
  const zF = Z_KOHAI + 1.05;
  const zB = UZ;
  const yk = (x: number) => yEnd + KH * 0.5 * (1 + Math.cos(Math.PI * Math.min(1, Math.abs(x) / KW) ** 1.35));
  const group = new THREE.Group();
  group.name = "seiden/karahafu";
  const b = new Batch();

  // the tiles run over the arch from one eave to the other
  const cols = Math.round((zF - zB) / 0.24);
  const strip = {
    c0: zB, c1: zF, cols, steps: 60,
    segs: [(): [number, number] => [-KW, KW]],
    pos: (c: number, a: number, out: THREE.Vector3) => out.set(a, yk(a), c),
    vOf: (a: number) => (a * 1.05) / 0.18,
  };
  const tiles = new THREE.Mesh(stripGeometry(strip), M.roofTile);
  tiles.name = "seiden/karahafu/tiles";
  const under = new THREE.Mesh(stripGeometry({ ...strip, flat: true, drop: DEEP - 0.04, steps: 40, vOf: (a) => a }), M.soffit);
  under.name = "seiden/karahafu/soffit";
  for (const m of [tiles, under]) {
    m.castShadow = true;
    m.receiveShadow = true;
  }
  const p = (zF - zB) / cols;
  const zSide = UZ + 2.6;
  for (const s of [-1, 1]) {
    for (let k = 0; k < cols; k++) {
      const z = zB + (k + 0.5) * p;
      b.add(M.plaster, new THREE.CylinderGeometry(0.34 * p, 0.34 * p, 0.05, 10), xf(s * KW, yEnd + 0.02, z, 0, 0, Math.PI / 2));
      b.add(M.roofCap, new THREE.CylinderGeometry(0.24 * p, 0.24 * p, 0.04, 10), xf(s * (KW + 0.03), yEnd + 0.02, z, 0, 0, Math.PI / 2));
    }
    // the eaves at the two ends are closed the same way as the front
    b.box(M.plaster, 0.1, BAND, zF - zSide, s * (KW - 0.06), yEnd - BAND - 0.02, (zF + zSide) / 2);
    b.box(M.lacquer, 0.12, BOARD, zF - zSide, s * (KW - 0.1), KOHAI.roofEnd, (zF + zSide) / 2);
  }

  // the front edge: a deep band of plaster between two rows of 掛瓦, set with 雲型飾瓦, and the 破風板 below
  const arc = (dy: number, z: number, half: number = KW, n = 64) => Array.from({ length: n + 1 }, (_, i) => V(lerp(-half, half, i / n), yk(lerp(-half, half, i / n)) + dy, z));
  b.add(M.plaster, sweepBox(arc(-BAND - 0.02, zF - 0.04), 0.2, BAND, 1));
  b.add(M.lacquer, sweepBox(arc(-DEEP, zF - 0.1, KW - 0.04), 0.16, BOARD, 1));
  b.add(M.gold, sweepBox(arc(-DEEP - 0.02, zF - 0.07, KW - 0.04), 0.18, 0.045, 1));
  const front = V(0, 0, 1);
  const nDisc = 2 * Math.round(KW / 0.25);
  for (let i = 0; i <= nDisc; i++) {
    const x = lerp(-KW, KW, i / nDisc);
    for (const dy of [0.03, -BAND + 0.06]) {
      b.add(M.plaster, new THREE.CylinderGeometry(0.085, 0.085, 0.05, 10), xf(x, yk(x) + dy, zF + 0.05, Math.PI / 2));
      b.add(M.roofCap, new THREE.CylinderGeometry(0.058, 0.058, 0.04, 10), xf(x, yk(x) + dy, zF + 0.08, Math.PI / 2));
    }
    if (Math.abs(i - nDisc / 2) % 5 === 3) cloudTile(b, M, V(x, yk(x) - BAND * 0.46, zF + 0.07), front, 1.0);
  }
  ridge(b, M, [V(0, yk(0) + 0.02, KARAHAFU_RIDGE_BACK), V(0, yk(0) + 0.02, (zB + zF) / 2), V(0, yk(0) + 0.02, zF - 0.6)], 0.4, 0.4);

  // 妻飾 on a white ground
  const zT = Z_KOHAI + 0.22;
  const top = (x: number) => yk(x) - DEEP;
  let T = 0;
  while (top(T + 0.05) > KOHAI.gableBase) T += 0.05;
  const shape = new THREE.Shape();
  shape.moveTo(-T, KOHAI.gableBase);
  for (let i = 0; i <= 48; i++) shape.lineTo(lerp(-T, T, i / 48), top(lerp(-T, T, i / 48)));
  shape.lineTo(T, KOHAI.gableBase);
  b.add(M.gofun, new THREE.ShapeGeometry(shape), xf(0, 0, zT));
  b.merge(gableRelief(M, top), xf(0, 0, zT + 0.01));

  // the columns of the 向拝: the inner pair carry gold dragons among five-coloured clouds
  const yCol = KOHAI.columnTop;
  COL_X.forEach((x, i) => {
    const inner = i === 1 || i === 2;
    b.cyl(M.whiteStone, 0.33, 0.38, 0.16, x, FLOOR, Z_KOHAI, 14);
    b.cyl(inner ? M.dragonColumn : M.lacquer, 0.23, 0.24, yCol - FLOOR - 0.16, x, FLOOR + 0.16, Z_KOHAI, 18);
    // 海老虹梁 back to the wall
    b.box(M.lacquer, 0.24, 0.3, KOHAI_PROJ, x, yCol - 0.5, (HZ + Z_KOHAI) / 2);
    if (inner) return;
    // 挿肘木 in ochre reaching out under the end of the beam
    const s = Math.sign(x);
    b.box(M.ochre, 0.3, 0.52, 0.52, x, yCol - 0.56, Z_KOHAI);
    b.box(M.ochre, 1.0, 0.17, 0.22, x + s * 0.62, yCol - 0.2, Z_KOHAI);
    b.add(M.ochre, tube([V(x + s * 0.3, yCol - 0.5, Z_KOHAI), V(x + s * 0.75, yCol - 0.42, Z_KOHAI), V(x + s * 1.05, yCol - 0.22, Z_KOHAI)], 0.07, 7, 4));
    b.sphere(M.ochre, 0.12, xf(x + s * 1.14, yCol - 0.12, Z_KOHAI, 0, 0, 0, 1, 1, 0.9), 8);
  });
  // 虹梁, the 透欄間 of lions and peonies between cloud brackets, and the beam under the gable
  const beamHalf = COL_X[3] + 1.1;
  b.box(M.lacquer, 2 * beamHalf, KOHAI.friezeBottom - yCol, 0.44, 0, yCol, Z_KOHAI);
  b.box(M.lacquer, 2 * beamHalf - 0.6, KOHAI.gableBase - KOHAI.friezeTop, 0.4, 0, KOHAI.friezeTop, Z_KOHAI);
  for (const s of [-1, 1]) {
    b.box(M.gold, 0.07, KOHAI.friezeBottom - yCol + 0.04, 0.48, s * (beamHalf + 0.03), yCol - 0.02, Z_KOHAI);
    cloudBracket(b, M, s * (COL_X[3] + 0.75), KOHAI.friezeBottom, KOHAI.friezeTop, Z_KOHAI);
    // 桁 that carry the feet of the 唐破風 back to the wall
    b.box(M.lacquer, 0.26, 0.28, zF - 0.3 - HZ, s * (KW - 0.95), KOHAI.roofEnd - 0.2, (zF - 0.3 + HZ) / 2);
  }
  for (const x of COL_X) cloudBracket(b, M, x, KOHAI.friezeBottom, KOHAI.friezeTop, Z_KOHAI);
  const cut = 0.52;
  for (let i = 0; i < 3; i++) {
    const x0 = COL_X[i]! + cut;
    const x1 = COL_X[i + 1]! - cut;
    const g = new THREE.PlaneGeometry(x1 - x0, KOHAI.friezeTop - KOHAI.friezeBottom);
    // show as much of the painted strip as the panel is long, so the lions keep their proportions
    const uv = g.getAttribute("uv") as THREE.BufferAttribute;
    const part = Math.min(1, (x1 - x0) / 3.2);
    for (let k = 0; k < uv.count; k++) uv.setX(k, 0.5 + (uv.getX(k) - 0.5) * part);
    b.add(M.frieze, g, xf((x0 + x1) / 2, (KOHAI.friezeBottom + KOHAI.friezeTop) / 2, Z_KOHAI + 0.04));
  }

  group.add(tiles, under, b.build("seiden/karahafu/trim"));
  return group;
}

// ---------------------------------------------------------------------------

function placed(name: string, b: Batch, x: number, y: number, z: number, ry: number): THREE.Group {
  const g = b.build(name);
  g.position.set(x, y, z);
  g.rotation.y = ry;
  return g;
}

export function buildSeiden(M: Mats): THREE.Group {
  const seiden = new THREE.Group();
  seiden.name = "seiden";
  seiden.add(buildPlatform(M), buildLowerBody(M), buildUpperBody(M));

  const overhang = 2.0;
  seiden.add(
    buildSkirtRoof(M, {
      oHX: HX + overhang, oHZ: HZ + overhang, iHX: UX + 0.05, iHZ: UZ + 0.05,
      yEave: ELEV.lowerEave, rise: ELEV.upperBase - ELEV.lowerEave, a: 0.6, lift: 0.9,
      pitch: 0.24, tileLen: 0.18, steps: 12,
      ext: { halfW: FRONT.hisashiHalf, len: 4.0 - overhang, gapHalf: FRONT.karahafuHalf - 0.5 },
    }, "seiden/roof-lower"),
  );

  // the rise is chosen so that the top of the 大棟 lands on the drawing's 16.97 m
  const ridgeW = 0.55;
  const ridgeH = 0.75;
  const upper = buildIrimoya(M, {
    eHX: UX + 1.9, eHZ: UZ + 1.9, yEave: ELEV.upperEave,
    rise: ELEV.ridgeTop - ELEV.upperEave + 0.15 - ridgeH - 0.4 * ridgeW,
    a: 0.6, lift: 0.75, tb: 0.62, hipX: FRONT.ridgeHalf, kerabaX: FRONT.ridgeHalf + 1.5,
    pitch: 0.24, tileLen: 0.18, steps: 26, ridgeW, ridgeH, seidenOnigawara: true,
  }, M.lacquer, "seiden/roof-upper");
  seiden.add(upper.group, buildKarahafu(M));

  // The round cap passes between the two jaw rims, 0.27 m above the ceramic's base.
  // The sources establish an A/Un pair; the assignment to north/south is provisional.
  for (const s of [-1, 1]) {
    const g = ridgeDragon(M, "seiden/ridge-dragon-" + (s < 0 ? "north" : "south"), s > 0);
    g.position.set(s * (upper.ridgeHalf - RIDGE_DRAGON.length / 2), ELEV.dragonTop - RIDGE_DRAGON.height, 0);
    g.rotation.y = -s * Math.PI / 2;
    seiden.add(g);
  }
  const crown = crownDragon(M);
  crown.position.set(0, KOHAI.roofCrown + 0.12, KARAHAFU_RIDGE_BACK);
  seiden.add(crown);

  // 大龍柱: facing each other, as in the 寸法記 and both reconstructions; 阿形 on the right
  const zd = STAIR_FOOT - 0.3;
  const xs = FRONT.stairTopHalf + 0.11;
  seiden.add(
    placed("seiden/dragon-pillar-a", dragonPillar(M, SEIDEN.dragonPillarH, true), FRONT.dragonX, FRONT.dragonBaseH, zd, -Math.PI / 2),
    placed("seiden/dragon-pillar-un", dragonPillar(M, SEIDEN.dragonPillarH, false), -FRONT.dragonX, FRONT.dragonBaseH, zd, Math.PI / 2),
    placed("seiden/small-dragon-a", dragonPillar(M, 1.5, true), xs, P, PLATFORM_FRONT - 0.2, -Math.PI / 2),
    placed("seiden/small-dragon-un", dragonPillar(M, 1.5, false), -xs, P, PLATFORM_FRONT - 0.2, Math.PI / 2),
  );
  return seiden;
}

/**
 * 両廊下: the corridors that join the Seiden's sides, 切妻造 under the eaves of
 * its lower roof. `s` is -1 for the north (left) one and +1 for the south.
 */
function buildCorridor(M: Mats, name: string, s: number, len: number, depth: number): THREE.Group {
  const g = new THREE.Group();
  g.name = name;
  const b = new Batch();
  const H = CORRIDORS.wallH;
  const xc = s * (HX + len / 2);
  const zc = Z_WING - depth / 2;
  b.box(M.stone, len + 0.3, 0.3, depth + 0.3, xc, 0, zc, 0, 4);
  b.box(M.plank, len, H - 0.3, depth, xc, 0.3, zc, 0, 2);
  for (const z of [Z_WING, Z_WING - depth]) {
    const n = Math.round(len / 2.25);
    for (let i = 0; i <= n; i++) b.box(M.lacquer, 0.26, H - 0.3, 0.26, s * (HX + (len * i) / n), 0.3, z);
    for (const [y, h, d] of [[0.3, 0.22, 0.24], [2.35, 0.16, 0.2], [H - 0.26, 0.26, 0.3]] as const) b.box(M.lacquer, len, h, d, xc, y, z);
  }
  g.add(b.build(`${name}/body`));
  const roof = buildGableRoof(M, { hx: len / 2 + 0.3, hz: depth / 2 + 0.9, yEave: H + 0.15, rise: CORRIDORS.roofRise, pitch: 0.24, tileLen: 0.18 }, `${name}/roof`);
  roof.position.set(s * (HX + len / 2 + 0.3), 0, zc);
  g.add(roof);
  return g;
}

export function buildCorridors(M: Mats): THREE.Group[] {
  return [
    buildCorridor(M, "corridor-north", -1, CORRIDORS.north.len, CORRIDORS.north.depth),
    buildCorridor(M, "corridor-south", 1, CORRIDORS.south.len, CORRIDORS.south.depth),
  ];
}
