// Dragons, sculpted from primitives: the 龍頭棟飾 on the roof, the stone 大龍柱 and
// 小龍柱 at the stair, and the gilded pair in the 唐破風 gable.
import * as THREE from "three";
import type { Mats } from "./materials";
import { Batch, tube, xf } from "./util";

export interface DragonSkin {
  skin: THREE.Material;
  accent: THREE.Material;
  horn: THREE.Material;
  eye: THREE.Material;
  pupil: THREE.Material;
  mouth: THREE.Material;
  teeth: THREE.Material;
}

export const glazed = (M: Mats): DragonSkin => ({
  skin: M.glazeSkin, accent: M.glazeGreen, horn: M.glazeWhite, eye: M.glazeWhite, pupil: M.glazeBlack, mouth: M.glazeRed, teeth: M.glazeWhite,
});
export const mono = (m: THREE.Material): DragonSkin => ({ skin: m, accent: m, horn: m, eye: m, pupil: m, mouth: m, teeth: m });

/**
 * A dragon head about 1 unit long, looking along +Z, centred on the skull.
 * `open` parts the jaws (阿形); closed is 吽形.
 */
export function dragonHead(b: Batch, k: DragonSkin, at: THREE.Matrix4, open: boolean): void {
  const put = (mat: THREE.Material, geo: THREE.BufferGeometry, m: THREE.Matrix4) => b.add(mat, geo, at.clone().multiply(m));
  const ball = (r: number, seg = 12) => new THREE.SphereGeometry(r, seg, Math.round(seg * 0.75));
  const jaw = open ? 0.36 : 0.06;

  put(k.skin, ball(0.5, 14), xf(0, 0, 0, 0, 0, 0, 0.86, 0.8, 1));
  put(k.skin, ball(0.5, 12), xf(0, -0.04, 0.68, -0.08, 0, 0, 0.54, 0.38, 0.92));
  put(k.skin, ball(0.5, 12), xf(0, -0.34, 0.42, jaw, 0, 0, 0.5, 0.2, 0.74));
  if (open) put(k.mouth, ball(0.5, 10), xf(0, -0.24, 0.5, jaw / 2, 0, 0, 0.4, 0.14, 0.62));
  for (const s of [-1, 1]) {
    put(k.skin, ball(0.1, 8), xf(s * 0.12, 0.1, 1.04));
    put(k.eye, ball(0.13, 10), xf(s * 0.3, 0.2, 0.36));
    put(k.pupil, ball(0.05, 8), xf(s * 0.335, 0.19, 0.475));
    // heavy brows slanting down toward the nose
    put(k.accent, ball(0.5, 8), xf(s * 0.29, 0.31, 0.36, 0.3, 0, s * 0.42, 0.3, 0.12, 0.36));
    put(k.horn, new THREE.ConeGeometry(0.085, 0.95, 7), xf(s * 0.24, 0.72, -0.5, -1.0, 0, s * -0.22));
    put(k.accent, new THREE.ConeGeometry(0.12, 0.42, 5), xf(s * 0.5, 0.26, -0.12, -0.9, 0, s * -1.0, 1, 1, 0.5));
    // whiskers
    put(k.horn, tube([new THREE.Vector3(s * 0.24, -0.02, 1.0), new THREE.Vector3(s * 0.6, 0.14, 0.98), new THREE.Vector3(s * 0.86, 0.5, 0.6), new THREE.Vector3(s * 0.8, 0.96, 0.16)], 0.028, 6, 4), xf());
    // fangs and the row of teeth along the upper jaw
    put(k.teeth, new THREE.ConeGeometry(0.045, 0.2, 6), xf(s * 0.17, -0.27, 0.9, Math.PI));
    for (let i = 0; i < 4; i++) put(k.teeth, new THREE.ConeGeometry(0.028, 0.11, 5), xf(s * (0.25 - i * 0.012), -0.24, 0.72 - i * 0.14, Math.PI));
  }
  // mane: flames swept back from the crown and cheeks
  for (let i = 0; i < 7; i++) {
    const phi = ((i - 3) / 3) * 1.75;
    put(k.accent, new THREE.ConeGeometry(0.14, 0.85, 5), xf(Math.sin(phi) * 0.36, Math.cos(phi) * 0.3, -0.62, -Math.PI / 2 + 0.35 * Math.cos(phi), 0, -0.4 * Math.sin(phi), 1, 1, 0.45));
  }
  // beard
  put(k.accent, new THREE.ConeGeometry(0.12, 0.5, 5), xf(0, -0.6, 0.2, Math.PI + 0.5, 0, 0, 1, 1, 0.5));
}

/** 龍頭棟飾: a glazed dragon head rising from the ridge, looking along +Z. About 1.4 m tall. */
export function ridgeDragon(M: Mats): Batch {
  const b = new Batch();
  const k = glazed(M);
  const neck = [new THREE.Vector3(0, 0, -1.0), new THREE.Vector3(0, 0.25, -0.45), new THREE.Vector3(0, 0.62, -0.1), new THREE.Vector3(0, 0.85, 0.2)];
  b.add(k.skin, tube(neck, 0.36, 10, 4));
  for (let i = 0; i < 5; i++) {
    const t = i / 4;
    b.add(k.accent, new THREE.ConeGeometry(0.16, 0.5, 5), xf(0, 0.42 + t * 0.62, -0.95 + t * 0.85, -0.5, 0, 0, 1, 1, 0.4));
  }
  b.add(M.plaster, new THREE.BoxGeometry(0.5, 0.2, 1.1), xf(0, 0, -0.5));
  dragonHead(b, k, xf(0, 0.92, 0.42, -0.12, 0, 0, 0.92), true);
  return b;
}

/**
 * A stone dragon pillar `h` tall, base at the origin, the head looking along +Z.
 * The shaft is the dragon's own body, coiled.
 */
export function dragonPillar(M: Mats, h: number, open: boolean): Batch {
  // sculpt at a nominal size, then scale so the tips of the horns reach exactly `h`
  const raw = sculptPillar(M, open);
  return new Batch().merge(raw, xf(0, 0, 0, 0, 0, 0, h / raw.bounds().max.y));
}

function sculptPillar(M: Mats, open: boolean): Batch {
  const b = new Batch();
  const s = 1;
  const stone = mono(M.sandstonePlain);
  b.box(M.sandstonePlain, 0.82 * s, 0.16 * s, 0.82 * s, 0, 0, 0);
  b.cyl(M.sandstonePlain, 0.34 * s, 0.4 * s, 0.16 * s, 0, 0.16 * s, 0, 14);
  b.cyl(M.sandstone, 0.23 * s, 0.27 * s, 2.1 * s, 0, 0.32 * s, 0, 16);
  const coil: THREE.Vector3[] = [];
  for (let i = 0; i <= 44; i++) {
    const t = i / 44;
    const a = t * Math.PI * 2 * 3.25;
    const r = (0.29 - 0.04 * t) * s;
    coil.push(new THREE.Vector3(Math.sin(a) * r, (0.38 + t * 1.95) * s, Math.cos(a) * r));
  }
  b.add(M.sandstone, tube(coil, 0.085 * s, 7, 3));
  // dorsal fin along the coil
  for (let i = 2; i < 44; i += 2) {
    const p = coil[i]!;
    const out = new THREE.Vector3(p.x, 0, p.z).normalize();
    b.add(M.sandstonePlain, new THREE.ConeGeometry(0.035 * s, 0.14 * s, 4), xf(p.x + out.x * 0.09 * s, p.y, p.z + out.z * 0.09 * s, Math.PI / 2, Math.atan2(out.x, out.z)));
  }
  const neck = [new THREE.Vector3(0, 2.3 * s, 0), new THREE.Vector3(0, 2.5 * s, -0.04 * s), new THREE.Vector3(0, 2.66 * s, 0.02 * s)];
  b.add(M.sandstone, tube(neck, 0.24 * s, 10, 4));
  dragonHead(b, stone, xf(0, 2.74 * s, 0.05 * s, -0.1, 0, 0, 0.62 * s), open);
  return b;
}

/** A gilded dragon in low relief for the gable, head at the origin end of the path. */
export function reliefDragon(b: Batch, M: Mats, path: THREE.Vector3[], headRy: number): void {
  b.add(M.gold, tube(path, 0.085, 7, 4));
  const gold = mono(M.gold);
  const h = path[0]!;
  dragonHead(b, gold, xf(h.x, h.y, h.z + 0.05, 0, headRy, 0, 0.36), true);
  for (let i = 2; i < path.length - 1; i += 2) {
    const p = path[i]!;
    b.add(M.gold, new THREE.ConeGeometry(0.05, 0.22, 4), xf(p.x, p.y + 0.12, p.z));
    b.add(M.gold, new THREE.ConeGeometry(0.03, 0.2, 4), xf(p.x, p.y - 0.14, p.z + 0.03, Math.PI));
  }
}
