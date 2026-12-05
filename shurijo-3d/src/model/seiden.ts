// 首里城正殿: 木造二重三階建て・入母屋造・本瓦葺, 桁行11間・梁間7間,
// 正面中央5間庇及び3間向拝付き.
import * as THREE from "three";
import { BAYS_X, BAYS_Z, ELEV, FRONT, KOHAI_PROJ, LOWER_D, SEIDEN } from "../dims";
import { dragonPillar, reliefDragon, ridgeDragon } from "./dragon";
import type { Mats } from "./materials";
import { buildIrimoya, buildSkirtRoof, ridge, SIDES, stripGeometry, type Side } from "./roofs";
import { Batch, lerp, prismGeo, rng, sweepBox, V, xf } from "./util";
import { barRun, postRun, wallRun } from "./walls";

const HX = SEIDEN.lowerW / 2;
const HZ = LOWER_D / 2;
const UX = SEIDEN.upperW / 2;
const UZ = SEIDEN.upperD / 2;
const P = SEIDEN.platformH;
const Z_KOHAI = HZ + KOHAI_PROJ;
/** front edge of the 基壇, where the stair begins */
export const PLATFORM_FRONT = Z_KOHAI + 1.9;
const STEPS = 10;
const TREAD = 0.36;
/** where the stair meets the pavement */
export const STAIR_FOOT = PLATFORM_FRONT + (STEPS - 1) * TREAD;

const baysFor = (side: Side) => (side === "front" || side === "back" ? BAYS_X : BAYS_Z);
const halfFor = (side: Side) => (side === "front" || side === "back" ? HZ : HX);

/** 石高欄 between two points on the same or different levels. */
function balustrade(b: Batch, M: Mats, a: THREE.Vector3, c: THREE.Vector3): void {
  const H = 0.85;
  const n = Math.max(1, Math.round(a.distanceTo(c) / 1.45));
  const lift = (p: THREE.Vector3, dy: number) => p.clone().add(V(0, dy, 0));
  b.add(M.stone, sweepBox([lift(a, H - 0.12), lift(c, H - 0.12)], 0.2, 0.12, 4));
  b.add(M.stone, sweepBox([a, c], 0.2, 0.1, 4));
  b.add(M.stone, sweepBox([lift(a, 0.16), lift(c, 0.16)], 0.08, 0.5, 4));
  for (let i = 0; i <= n; i++) {
    const p = a.clone().lerp(c, i / n);
    b.box(M.stone, 0.2, H + 0.1, 0.2, p.x, p.y, p.z, 0, 4);
    b.add(M.stone, new THREE.ConeGeometry(0.14, 0.18, 4), xf(p.x, p.y + H + 0.19, p.z, 0, Math.PI / 4));
  }
}

function buildPlatform(M: Mats): THREE.Group {
  const b = new Batch();
  const zBack = -HZ - 1.2;
  const W = 2 * (HX + 1.9);
  const D = PLATFORM_FRONT - zBack;
  const zc = (PLATFORM_FRONT + zBack) / 2;
  b.box(M.stone, W, P, D, 0, 0, zc, 0, 4);
  b.box(M.stone, W + 0.16, 0.16, D + 0.16, 0, P - 0.17, zc, 0, 4);
  b.box(M.paving, W - 0.2, 0.03, D - 0.2, 0, P - 0.02, zc, 0, 4);

  // 石階段: it widens toward the foot (末広がり)
  const r = P / STEPS;
  const hw = (z: number) => lerp(FRONT.stairTopHalf, FRONT.stairFootHalf, (z - PLATFORM_FRONT) / ((STEPS - 1) * TREAD));
  for (let k = 1; k < STEPS; k++) {
    const z0 = PLATFORM_FRONT + (STEPS - 1 - k) * TREAD;
    const z1 = z0 + TREAD;
    b.add(M.stone, prismGeo([[-hw(z0), z0 - 0.01], [hw(z0), z0 - 0.01], [hw(z1), z1], [-hw(z1), z1]], 0, k * r, 4));
  }
  const edge = HX + 1.75;
  const zRail = PLATFORM_FRONT - 0.15;
  for (const s of [-1, 1]) {
    balustrade(b, M, V(s * edge, P, zRail), V(s * (FRONT.stairTopHalf + 0.2), P, zRail));
    balustrade(b, M, V(s * edge, P, zRail - 1.45), V(s * edge, P, zBack + 0.3));
    balustrade(b, M, V(s * (FRONT.stairTopHalf + 0.2), P, PLATFORM_FRONT + 0.15), V(s * (FRONT.stairFootHalf + 0.2), r, STAIR_FOOT));
    // 台石 under the 大龍柱
    b.box(M.stone, 1.15, FRONT.dragonBaseH, 1.15, s * FRONT.dragonX, 0, STAIR_FOOT - 0.3, 0, 4);
    b.box(M.stone, 1.3, 0.14, 1.3, s * FRONT.dragonX, FRONT.dragonBaseH - 0.14, STAIR_FOOT - 0.3, 0, 4);
  }
  return b.build("seiden/platform");
}

function buildLowerBody(M: Mats): THREE.Group {
  const b = new Batch();
  const y2 = ELEV.floor2;
  const yTop = ELEV.lowerEave - 0.25;
  const inset = 0.1;
  for (const side of SIDES) {
    const bays = baysFor(side);
    const half = halfFor(side);
    const len = bays.reduce((s, w) => s + w, 0);
    const mid = (bays.length - 1) / 2;
    wallRun(b, side, bays, half - inset, P + 0.25, y2 - 0.2, (i) => (side === "front" && i === mid ? M.red.door : M.red.grid));
    wallRun(b, side, bays, half - inset, y2 + 0.1, yTop, () => M.red.bars);
    // the four posts round the entrance carry gold dragons (内側柱: 桐油朱ぬりに金龍)
    postRun(b, (j) => (side === "front" && Math.abs(j - bays.length / 2) < 2 ? M.dragonColumn : M.lacquer), side, bays, half, P, yTop + 0.2, 0.2);
    barRun(b, M.lacquerDark, side, -len / 2, len / 2, half, P, 0.25, 0.5);
    barRun(b, M.lacquer, side, -len / 2, len / 2, half, y2 - 0.2, 0.3, 0.46);
    barRun(b, M.lacquer, side, -len / 2, len / 2, half, yTop, 0.24, 0.5);
    // 霧除: board hoods over each row of windows, broken where the 向拝 stands
    const runs: Array<[number, number]> = side === "front" ? [[-len / 2, -4.75], [4.75, len / 2]] : [[-len / 2, len / 2]];
    for (const [u0, u1] of runs) {
      barRun(b, M.lacquer, side, u0, u1, half + 0.5, y2 + 0.12, 0.06, 1.0, 0.36);
      barRun(b, M.lacquer, side, u0, u1, half + 0.3, yTop - 0.42, 0.06, 0.62, 0.36);
      let u = -len / 2;
      for (let j = 0; j <= bays.length; j++) {
        if (u >= u0 - 1e-6 && u <= u1 + 1e-6) barRun(b, M.lacquerDark, side, u - 0.06, u + 0.06, half + 0.36, y2 - 0.05, 0.1, 0.72, 0.36);
        u += bays[j] ?? 0;
      }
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
    const len = bays.reduce((s, w) => s + w, 0);
    wallRun(b, side, bays, half - 0.08, y0, y1 - 0.2, () => M.red.band);
    postRun(b, () => M.lacquer, side, bays, half, y0, y1, 0.17);
    barRun(b, M.lacquer, side, -len / 2, len / 2, half, y1 - 0.22, 0.24, 0.44);
  }
  return b.build("seiden/upper-body");
}

/** 唐破風: the cusped gable over the 向拝, with its carved and gilded 妻飾. */
function buildKarahafu(M: Mats): THREE.Group {
  const KW = FRONT.karahafuHalf;
  const yEnd = 7.67;
  const KH = 2.75;
  const zF = Z_KOHAI + 1.05;
  const zB = UZ;
  const yk = (x: number) => yEnd + KH * 0.5 * (1 + Math.cos(Math.PI * Math.min(1, Math.abs(x) / KW) ** 0.9));
  const group = new THREE.Group();
  group.name = "seiden/karahafu";
  const b = new Batch();

  const cols = Math.round((zF - zB) / 0.24);
  const strip = {
    c0: zB, c1: zF, cols, steps: 60,
    segs: [(): [number, number] => [-KW, KW]],
    pos: (c: number, a: number, out: THREE.Vector3) => out.set(a, yk(a), c),
    vOf: (a: number) => (a * 1.12) / 0.18,
  };
  const tiles = new THREE.Mesh(stripGeometry(strip), M.roofTile);
  tiles.name = "seiden/karahafu/tiles";
  const under = new THREE.Mesh(stripGeometry({ ...strip, flat: true, drop: 0.14, steps: 40, vOf: (a) => a }), M.soffit);
  under.name = "seiden/karahafu/soffit";
  for (const m of [tiles, under]) {
    m.castShadow = true;
    m.receiveShadow = true;
  }
  const p = (zF - zB) / cols;
  for (let k = 0; k < cols; k++)
    for (const s of [-1, 1]) b.add(M.plaster, new THREE.CylinderGeometry(0.26 * p, 0.26 * p, 0.05, 10), xf(s * KW, yEnd + 0.02, zB + (k + 0.5) * p, 0, 0, Math.PI / 2));

  // 破風板 with gilt edges
  const arc = (dy: number, z: number, half = KW) => Array.from({ length: 49 }, (_, i) => V(lerp(-half, half, i / 48), yk(lerp(-half, half, i / 48)) + dy, z));
  b.add(M.lacquer, sweepBox(arc(-0.56, zF - 0.05), 0.16, 0.46, 1));
  b.add(M.gold, sweepBox(arc(-0.6, zF - 0.02), 0.18, 0.05, 1));
  b.add(M.gold, sweepBox(arc(-0.13, zF - 0.02), 0.18, 0.04, 1));
  ridge(b, M, [V(0, yk(0) + 0.02, zB + 0.4), V(0, yk(0) + 0.02, (zB + zF) / 2), V(0, yk(0) + 0.02, zF - 0.1)], 0.4, 0.42);

  // 唐破風妻飾: 火焔宝珠 flanked by two golden dragons among auspicious clouds
  const half = 4.95;
  const yBeam = 7.22;
  const shape = new THREE.Shape();
  shape.moveTo(-half, yBeam);
  for (let i = 0; i <= 40; i++) shape.lineTo(lerp(-half, half, i / 40), yk(lerp(-half, half, i / 40)) - 0.5);
  shape.lineTo(half, yBeam);
  const zT = zF - 0.22;
  b.add(M.tympanum, new THREE.ShapeGeometry(shape), xf(0, 0, zT));
  const zR = zT + 0.1;
  b.sphere(M.gold, 0.24, xf(0, 9.2, zR), 14);
  for (let i = 0; i < 7; i++) {
    const a = ((i - 3) / 3) * 1.25;
    b.add(M.glazeRed, new THREE.ConeGeometry(0.09, 0.42 - Math.abs(a) * 0.1, 5), xf(Math.sin(a) * 0.3, 9.2 + Math.cos(a) * 0.36, zR, 0, 0, -a, 1, 1, 0.5));
  }
  for (const s of [-1, 1]) {
    const path = Array.from({ length: 17 }, (_, i) => {
      const q = i / 16;
      return V(s * (0.85 + 3.45 * q), lerp(8.85, 7.44, q) + 0.22 * (1 - q) * Math.sin(q * Math.PI * 3), zR);
    });
    reliefDragon(b, M, path, (-s * Math.PI) / 2);
  }
  const rand = rng(77);
  const cloudMats = [M.cloudBlue, M.cloudGreen, M.glazeWhite, M.gold, M.glazeRed];
  for (let i = 0; i < 26; i++) {
    const x = (rand() * 2 - 1) * 4.5;
    const top = yk(x) - 0.72;
    if (top < yBeam + 0.2) continue;
    const y = lerp(yBeam + 0.14, top, rand());
    if (Math.abs(x) < 0.6 && y > 8.6) continue;
    const mat = cloudMats[i % cloudMats.length]!;
    for (let k = 0; k < 3; k++) b.sphere(mat, 0.11 - k * 0.02, xf(x + k * 0.13, y + (k === 1 ? 0.05 : 0), zR - 0.05, 0, 0, 0, 1, 0.8, 0.35), 8);
  }

  // 向拝: four dragon columns, the beam they carry, and the 透欄間 between them
  const colX = [-BAYS_X[5]! / 2 - BAYS_X[4]!, -BAYS_X[5]! / 2, BAYS_X[5]! / 2, BAYS_X[5]! / 2 + BAYS_X[4]!];
  for (const x of colX) {
    b.cyl(M.stone, 0.34, 0.4, 0.18, x, P, Z_KOHAI, 14);
    b.cyl(M.dragonColumn, 0.24, 0.25, yBeam - 0.4 - P - 0.18, x, P + 0.18, Z_KOHAI, 18);
    b.box(M.gold, 0.6, 0.1, 0.6, x, yBeam - 0.5, Z_KOHAI);
    // 海老虹梁 back to the wall
    b.box(M.lacquer, 0.26, 0.32, KOHAI_PROJ, x, 6.4, (HZ + Z_KOHAI) / 2);
  }
  b.box(M.lacquer, 2 * half + 0.5, 0.42, 0.42, 0, yBeam - 0.42, Z_KOHAI);
  for (const s of [-1, 1]) b.box(M.gold, 0.08, 0.46, 0.46, s * (half + 0.27), yBeam - 0.44, Z_KOHAI);
  for (let i = 0; i < 3; i++) {
    const x0 = colX[i]! + 0.25;
    const x1 = colX[i + 1]! - 0.25;
    b.add(M.ranma, new THREE.PlaneGeometry(x1 - x0, 0.62), xf((x0 + x1) / 2, yBeam - 0.42 - 0.34, Z_KOHAI));
  }

  group.add(tiles, under, b.build("seiden/karahafu/trim"));
  return group;
}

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

  seiden.add(
    buildSkirtRoof(M, {
      oHX: HX + 1.6, oHZ: HZ + 1.6, iHX: UX + 0.05, iHZ: UZ + 0.05,
      yEave: ELEV.lowerEave, rise: ELEV.upperBase - ELEV.lowerEave, a: 0.6, lift: 1.1,
      pitch: 0.24, tileLen: 0.18, steps: 12,
      ext: { halfW: FRONT.hisashiHalf, len: 2.4 },
    }, "seiden/roof-lower"),
  );

  // the rise is chosen so that the top of the 大棟 lands on the drawing's 16.97 m
  const ridgeW = 0.55;
  const ridgeH = 0.75;
  const upper = buildIrimoya(M, {
    eHX: UX + 1.9, eHZ: UZ + 1.9, yEave: ELEV.upperEave,
    rise: ELEV.ridgeTop - ELEV.upperEave + 0.15 - ridgeH - 0.46 * ridgeW,
    a: 0.6, lift: 0.9, tb: 0.62, hipX: FRONT.ridgeHalf, kerabaX: FRONT.ridgeHalf + 1.5,
    pitch: 0.24, tileLen: 0.18, steps: 26, ridgeW, ridgeH,
  }, M.lacquer, "seiden/roof-upper");
  seiden.add(upper.group, buildKarahafu(M));

  // 龍頭棟飾: one at each end of the 大棟 looking outward, one on the 唐破風 looking forward
  const xd = upper.ridgeHalf - 0.35;
  seiden.add(
    placed("seiden/ridge-dragon-north", ridgeDragon(M), -xd, upper.ridgeTopY - 0.2, 0, -Math.PI / 2),
    placed("seiden/ridge-dragon-south", ridgeDragon(M), xd, upper.ridgeTopY - 0.2, 0, Math.PI / 2),
    placed("seiden/ridge-dragon-karahafu", ridgeDragon(M), 0, 10.42 + 0.02 + 0.42 + 0.1, Z_KOHAI + 0.55, 0),
  );

  // 大龍柱: facing each other, as in the 寸法記 and both reconstructions; 阿形 on the right
  const zd = STAIR_FOOT - 0.3;
  seiden.add(
    placed("seiden/dragon-pillar-a", dragonPillar(M, SEIDEN.dragonPillarH, true), FRONT.dragonX, FRONT.dragonBaseH, zd, -Math.PI / 2),
    placed("seiden/dragon-pillar-un", dragonPillar(M, SEIDEN.dragonPillarH, false), -FRONT.dragonX, FRONT.dragonBaseH, zd, Math.PI / 2),
    placed("seiden/small-dragon-a", dragonPillar(M, 1.55, true), FRONT.stairTopHalf + 0.2, P, PLATFORM_FRONT - 0.15, -Math.PI / 2),
    placed("seiden/small-dragon-un", dragonPillar(M, 1.55, false), -FRONT.stairTopHalf - 0.2, P, PLATFORM_FRONT - 0.15, Math.PI / 2),
  );
  return seiden;
}
