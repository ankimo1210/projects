// Dragons, sculpted from primitives: the 龍頭棟飾 on the roof, the stone 大龍柱 and
// 小龍柱 at the stair, and the gilded pair in the 唐破風 gable.
import * as THREE from "three";
import type { Mats } from "./materials";
import { Batch, tube, V, xf } from "./util";

export interface DragonSkin {
  skin: THREE.Material;
  /** mane, brows and fins */
  accent: THREE.Material;
  horn: THREE.Material;
  eye: THREE.Material;
  iris: THREE.Material;
  pupil: THREE.Material;
  mouth: THREE.Material;
  teeth: THREE.Material;
  whisker: THREE.Material;
}

/** The glazed pottery of the roof dragons: ochre faces, teal manes. */
export const glazed = (M: Mats): DragonSkin => ({
  skin: M.glazeSkin, accent: M.teal, horn: M.glazeScale, eye: M.glazeWhite, iris: M.glazeBlue, pupil: M.glazeBlack, mouth: M.glazeRed, teeth: M.glazeWhite, whisker: M.glazeBlack,
});
/** A tube whose texture repeats `ru` times along it and `rv` times round it. */
function scaly(pts: THREE.Vector3[], r: number, ru: number, rv: number): THREE.BufferGeometry {
  const g = tube(pts, r, 12, 6);
  const uv = g.getAttribute("uv") as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * ru, uv.getY(i) * rv);
  return g;
}

export const mono = (m: THREE.Material): DragonSkin => ({ skin: m, accent: m, horn: m, eye: m, iris: m, pupil: m, mouth: m, teeth: m, whisker: m });

/**
 * A dragon head about 1.5 units long, looking along +Z, the origin at the centre
 * of the skull. `open` parts the jaws (阿形); closed is 吽形.
 */
export function dragonHead(b: Batch, k: DragonSkin, at: THREE.Matrix4, open: boolean): void {
  const put = (mat: THREE.Material, geo: THREE.BufferGeometry, m: THREE.Matrix4) => b.add(mat, geo, at.clone().multiply(m));
  const ball = (r: number, seg = 12) => new THREE.SphereGeometry(r, seg, Math.round(seg * 0.75));
  const jaw = open ? 0.38 : 0.05;
  const HALF = Math.PI / 2;

  // skull, a long tapering muzzle with a bulbous nose, and the lower jaw
  put(k.skin, ball(0.5, 16), xf(0, 0, 0, 0, 0, 0, 0.84, 0.74, 0.98));
  put(k.skin, new THREE.CylinderGeometry(0.2, 0.33, 0.8, 12), xf(0, -0.03, 0.66, HALF - 0.06, 0, 0, 1, 1, 0.66));
  put(k.skin, ball(0.24, 12), xf(0, 0.0, 1.08, 0, 0, 0, 1, 0.7, 0.9));
  put(k.skin, new THREE.CylinderGeometry(0.15, 0.27, 0.86, 10), xf(0, -0.3 - jaw * 0.36, 0.55, HALF + jaw, 0, 0, 1, 1, 0.42));
  if (open) put(k.mouth, new THREE.CylinderGeometry(0.12, 0.22, 0.74, 8), xf(0, -0.22 - jaw * 0.18, 0.58, HALF + jaw / 2, 0, 0, 1, 1, 0.3));
  if (open) put(k.mouth, ball(0.1, 8), xf(0, -0.3, 0.86, 0.5, 0, 0, 0.8, 0.35, 1.6));

  for (const s of [-1, 1]) {
    // nostrils and the curled lip
    put(k.skin, ball(0.1, 8), xf(s * 0.11, 0.1, 1.17));
    put(k.skin, ball(0.1, 8), xf(s * 0.24, -0.1, 0.98, 0, 0, 0, 0.8, 0.9, 1.5));
    // eyes under heavy brows that slant down toward the nose and flare back
    put(k.eye, ball(0.125, 12), xf(s * 0.29, 0.2, 0.36));
    put(k.iris, ball(0.08, 10), xf(s * 0.325, 0.2, 0.445));
    put(k.pupil, ball(0.045, 8), xf(s * 0.34, 0.2, 0.505));
    put(k.accent, ball(0.5, 8), xf(s * 0.29, 0.33, 0.34, 0.3, 0, s * 0.42, 0.32, 0.12, 0.4));
    put(k.accent, new THREE.ConeGeometry(0.1, 0.5, 5), xf(s * 0.42, 0.46, 0.06, -1.15, 0, s * -0.5, 1, 1, 0.5));
    // antlers: a main beam swept back, with one tine
    put(k.horn, tube([V(s * 0.2, 0.3, -0.1), V(s * 0.25, 0.62, -0.42), V(s * 0.3, 0.8, -0.86), V(s * 0.34, 1.02, -1.18)], 0.06, 7, 4), xf());
    put(k.horn, new THREE.ConeGeometry(0.045, 0.34, 6), xf(s * 0.27, 0.86, -0.5, -0.2, 0, s * -0.2));
    // ear and cheek fins
    put(k.accent, new THREE.ConeGeometry(0.11, 0.4, 5), xf(s * 0.48, 0.2, -0.18, -1.0, 0, s * -1.05, 1, 1, 0.45));
    for (let i = 0; i < 3; i++) put(k.accent, new THREE.ConeGeometry(0.1, 0.55 - i * 0.08, 5), xf(s * 0.46, -0.12 - i * 0.13, -0.05, -1.35 - i * 0.12, 0, s * -0.7, 1, 1, 0.4));
    // whiskers
    put(k.whisker, tube([V(s * 0.24, -0.04, 1.02), V(s * 0.52, 0.12, 1.2), V(s * 0.74, 0.5, 1.0), V(s * 0.66, 0.92, 0.6), V(s * 0.74, 1.12, 0.3)], 0.022, 6, 5), xf());
    // fangs and the row of teeth along the upper jaw
    put(k.teeth, new THREE.ConeGeometry(0.045, 0.22, 6), xf(s * 0.15, -0.26, 1.0, Math.PI));
    for (let i = 0; i < 5; i++) put(k.teeth, new THREE.ConeGeometry(0.028, 0.12, 5), xf(s * (0.23 - i * 0.004), -0.23, 0.84 - i * 0.13, Math.PI));
    if (open) for (let i = 0; i < 4; i++) put(k.teeth, new THREE.ConeGeometry(0.024, 0.1, 5), xf(s * 0.15, -0.4 - jaw * (0.5 - i * 0.13), 0.84 - i * 0.14, jaw));
  }
  // mane: flames swept back from the crown and the back of the jaw
  for (let i = 0; i < 9; i++) {
    const phi = ((i - 4) / 4) * 2.0;
    put(k.accent, new THREE.ConeGeometry(0.15, 0.95 - Math.abs(phi) * 0.12, 5), xf(Math.sin(phi) * 0.36, Math.cos(phi) * 0.3, -0.62, -HALF + 0.38 * Math.cos(phi), 0, -0.42 * Math.sin(phi), 1, 1, 0.42));
  }
  // beard
  for (const [x, len] of [[0, 0.5], [-0.12, 0.36], [0.12, 0.36]] as const) put(k.accent, new THREE.ConeGeometry(0.09, len, 5), xf(x, -0.56 - jaw * 0.3, 0.3, Math.PI + 0.55, 0, 0, 1, 1, 0.5));
}

/**
 * 龍頭棟飾 at an end of the 大棟: the scaled neck arches up from the ridge end and
 * the head reaches back along the ridge (+Z). About 3 m long and 1.5 m high.
 */
export function ridgeDragon(M: Mats): Batch {
  const b = new Batch();
  const k = glazed(M);
  const neck = [V(0, -0.25, -1.75), V(0, 0.45, -1.7), V(0, 0.98, -1.25), V(0, 1.02, -0.6), V(0, 0.82, -0.1)];
  b.add(M.glazeScale, scaly(neck, 0.42, 4, 2));
  // dorsal fins over the arch
  for (let i = 0; i < 8; i++) {
    const a = -0.55 + i * 0.3;
    b.add(k.accent, new THREE.ConeGeometry(0.17, 0.56, 5), xf(0, 0.72 + Math.cos(a) * 0.7, -1.05 + Math.sin(a) * -0.75, -a - 0.5, 0, 0, 1, 1, 0.32));
  }
  // side fins where the neck leaves the ridge
  for (const s of [-1, 1]) for (let i = 0; i < 3; i++) b.add(k.accent, new THREE.ConeGeometry(0.13, 0.5, 5), xf(s * 0.38, 0.25 + i * 0.26, -1.6 + i * 0.12, 0.3, 0, s * -1.2, 1, 1, 0.35));
  dragonHead(b, k, xf(0, 0.72, 0.5, 0.1, 0, 0, 0.92), true);
  return b;
}

/**
 * The dragon on the crown of the 唐破風: a face looking straight out (+Z) inside
 * a ring of mane, on a short neck.
 */
export function crownDragon(M: Mats): Batch {
  const b = new Batch();
  const k = glazed(M);
  b.add(M.glazeScale, scaly([V(0, 0.1, -1.3), V(0, 0.5, -0.8), V(0, 0.72, -0.15)], 0.42, 2, 2));
  for (let i = 0; i < 16; i++) {
    const a = (i / 16) * Math.PI * 2;
    b.add(k.accent, new THREE.ConeGeometry(0.15, 0.8, 5), xf(Math.sin(a) * 0.6, 0.72 + Math.cos(a) * 0.56, -0.2, 0.25, 0, -a, 1, 1, 0.4));
  }
  b.add(k.accent, new THREE.SphereGeometry(0.26, 10, 8), xf(0, 1.38, -0.2, 0, 0, 0, 1, 0.8, 1));
  dragonHead(b, k, xf(0, 0.72, 0.2, 0.16, 0, 0, 0.88), true);
  return b;
}

/**
 * A stone dragon pillar `h` tall, base at the origin, the head looking along +Z.
 * The shaft is the dragon's own body standing upright: scales round the back, a
 * ladder of belly plates up the front, a crest behind, and forelegs under the head.
 */
export function dragonPillar(M: Mats, h: number, open: boolean): Batch {
  // sculpt at a nominal size, then scale so the tips of the horns reach exactly `h`
  const raw = sculptPillar(M, open);
  return new Batch().merge(raw, xf(0, 0, 0, 0, 0, 0, h / raw.bounds().max.y));
}

function sculptPillar(M: Mats, open: boolean): Batch {
  const b = new Batch();
  const plain = M.dragonStonePlain;
  const stone = mono(plain);
  // a square plinth, a ring of lotus petals, and the coil the body rises from
  b.box(plain, 0.84, 0.14, 0.84, 0, 0, 0);
  b.cyl(plain, 0.36, 0.4, 0.12, 0, 0.14, 0, 16);
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2;
    b.add(plain, new THREE.SphereGeometry(0.1, 8, 6), xf(Math.sin(a) * 0.33, 0.3, Math.cos(a) * 0.33, 0, a, 0, 0.9, 0.7, 0.5));
  }
  b.add(M.dragonStone, new THREE.TorusGeometry(0.27, 0.11, 8, 20), xf(0, 0.4, 0, Math.PI / 2));
  const shaft = new THREE.CylinderGeometry(0.225, 0.26, 1.95, 18);
  const uv = shaft.getAttribute("uv") as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * 2, uv.getY(i) * 2);
  b.add(M.dragonStone, shaft, xf(0, 0.4 + 1.95 / 2, 0));
  for (let i = 0; i < 17; i++) {
    const y = 0.5 + i * 0.105;
    const r = 0.258 - i * 0.002;
    // 蛇腹: belly plates on the side the head looks toward
    b.add(plain, new THREE.BoxGeometry(0.27, 0.075, 0.07), xf(0, y, r - 0.02));
    // crest down the back
    b.add(plain, new THREE.ConeGeometry(0.05, 0.16, 4), xf(0, y, -r - 0.04, -1.1, 0, 0, 1, 1, 0.5));
  }
  // the neck leans forward into the head; the mane falls down the back of it
  b.add(M.dragonStone, scaly([V(0, 2.3, 0), V(0, 2.52, -0.03), V(0, 2.72, 0.06)], 0.25, 0.25, 1));
  for (let i = 0; i < 6; i++) {
    const a = ((i - 2.5) / 2.5) * 1.1;
    b.add(plain, new THREE.ConeGeometry(0.1, 0.62, 5), xf(Math.sin(a) * 0.24, 2.42, -0.2 - Math.cos(a) * 0.06, Math.PI - 0.35, 0, a * 0.4, 1, 1, 0.45));
  }
  // forelegs clasped against the chest, three claws each
  for (const s of [-1, 1]) {
    b.add(plain, tube([V(s * 0.2, 2.2, 0.02), V(s * 0.34, 2.06, 0.14), V(s * 0.25, 1.9, 0.27)], 0.07, 7, 4));
    for (let c = -1; c <= 1; c++) b.add(plain, new THREE.ConeGeometry(0.03, 0.15, 5), xf(s * 0.25 + c * 0.055, 1.83, 0.31, Math.PI - 0.5, 0, c * 0.3));
  }
  dragonHead(b, stone, xf(0, 2.82, 0.16, 0.02, 0, 0, 0.5), open);
  return b;
}

/**
 * A gilded dragon in relief for the gable, its body `r` thick following `path`
 * away from the head at `path[0]`. `headRy` turns the head, `head` scales it.
 */
export function reliefDragon(b: Batch, M: Mats, path: THREE.Vector3[], headRy: number, r = 0.11, head = 0.3): void {
  b.add(M.gold, tube(path, r, 8, 5), xf(0, 0, 0, 0, 0, 0, 1, 1, 0.6));
  const first = path[0]!;
  dragonHead(b, mono(M.gold), xf(first.x, first.y + r * 0.4, first.z * 0.6 + r * 0.7, 0, headRy, 0, head), true);
  for (let i = 1; i < path.length - 1; i++) {
    const p = path[i]!;
    const n = path[i + 1]!.clone().sub(path[i - 1]!).normalize();
    const z = p.z * 0.6;
    // a fin on the back at every point, and a clawed leg at every third
    b.add(M.teal, new THREE.ConeGeometry(r * 0.55, r * 1.9, 4), xf(p.x - n.y * r * 1.3, p.y + n.x * r * 1.3, z + 0.02, 0, 0, Math.atan2(-n.x, n.y) + Math.PI, 1, 1, 0.5));
    if (i % 3 !== 1) continue;
    const knee = V(p.x + n.y * r * 1.9, p.y - n.x * r * 1.9, z + 0.03);
    const paw = V(knee.x + n.x * r * 1.3 + n.y * r * 0.5, knee.y + n.y * r * 1.3 - n.x * r * 0.5, z + 0.03);
    b.add(M.gold, tube([V(p.x, p.y, z + 0.03), knee, paw], r * 0.42, 6, 3));
    for (let c = -1; c <= 1; c++) b.add(M.gold, new THREE.ConeGeometry(r * 0.16, r * 0.9, 4), xf(paw.x + c * r * 0.3, paw.y - r * 0.4, z + 0.03, 0, 0, Math.PI + c * 0.4));
  }
}
