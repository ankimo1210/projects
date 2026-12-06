// Dragons, sculpted from primitives: the 龍頭棟飾 on the roof, the stone 大龍柱 and
// 小龍柱 at the stair, and the gilded pair in the 唐破風 gable.
import * as THREE from "three";
import { KARAHAFU_DRAGON, RIDGE_DRAGON } from "../dims";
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

/** A pointed ceramic moulding with a broad, convex root and a swept tip. */
function spike(b: Batch, mat: THREE.Material, root: THREE.Vector3, tip: THREE.Vector3, radius: number): void {
  const axis = tip.clone().sub(root);
  const length = axis.length();
  const points = [[0, 0], [0.84, 0], [1, 0.16], [0.75, 0.47], [0.38, 0.76], [0, 1]] as const;
  const g = new THREE.LatheGeometry(points.map(([r, y]) => new THREE.Vector2(r * radius, y * length)), 9);
  const q = new THREE.Quaternion().setFromUnitVectors(V(0, 1, 0), axis.normalize());
  b.add(mat, g, new THREE.Matrix4().compose(root, q, V(1, 1, 1)));
}

/** Centre the finished sculpture in plan, with its lowest point on the mounting datum. */
function fitCeramic(g: THREE.Group, dims: { width: number; height: number; length: number }): void {
  const box = new THREE.Box3().setFromObject(g, true);
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const sx = dims.width / size.x, sy = dims.height / size.y, sz = dims.length / size.z;
  const m = xf(-center.x * sx, -box.min.y * sy, -center.z * sz, 0, 0, 0, sx, sy, sz);
  for (const part of g.children) part.applyMatrix4(m);
}

/** The installed ceramics in Okinawa's 焼物WG photographs (pp. 3–4), looking along +Z. */
function ceramicHead(M: Mats, name: string, open: boolean, crown: boolean): THREE.Group {
  const head = new Batch(), upper = new Batch(), lower = new Batch();
  const skin = M.glazeSkin, mane = M.glazeGreen, black = M.glazeBlack;
  const ellipsoid = (b: Batch, m: THREE.Material, x: number, y: number, z: number, rx: number, ry: number, rz: number) =>
    b.sphere(m, 1, xf(x, y, z, 0, 0, 0, rx, ry, rz), 16);

  // A short, shingled nape rises directly into the brows; the jaws dominate the profile.
  const napeEnd = crown ? -0.87 : -1.28;
  ellipsoid(head, M.glazeScale, 0, 0.53, napeEnd + 0.28, 0.39, 0.52, 0.64);
  ellipsoid(head, skin, 0, 0.78, -0.15, 0.43, 0.48, 0.62);
  ellipsoid(head, mane, 0, 1.15, -0.43, 0.34, 0.39, 0.33);
  for (let i = -2; i <= 2; i++) {
    const x = i * 0.085, y = 1.56 - Math.abs(i) * 0.055;
    head.add(mane, tube([V(x * 1.4, 1.19, -0.09), V(x, y, -0.39), V(x, y - 0.05, -0.55)], 0.045));
  }
  for (const s of [-1, 1]) {
    for (let i = 0; i < 4; i++) {
      const z = napeEnd + i * 0.22, y = 0.52 + i * 0.08;
      ellipsoid(head, skin, s * 0.27, y, z, 0.15, 0.32, 0.25);
      spike(head, mane, V(s * 0.25, y + 0.19, z), V(s * 0.37, y + 0.32, z - 0.19), 0.1);
    }
    spike(head, skin, V(s * 0.29, 1.11, -0.34), V(s * 0.4, 1.46, -0.57), 0.115);
    ellipsoid(head, skin, s * 0.29, 0.59, 0, 0.17, 0.32, 0.29);
    // Bulging white eyes and overhanging ochre brows on both the side and front elevations.
    ellipsoid(head, M.glazeWhite, s * 0.31, 0.91, 0.23, 0.17, 0.17, 0.17);
    ellipsoid(head, black, s * (crown ? 0.335 : 0.413), 0.91, crown ? 0.384 : 0.343, 0.082, 0.092, 0.078);
    head.add(skin, tube([V(s * 0.12, 1.09, 0.34), V(s * 0.28, 1.15, 0.31), V(s * 0.43, 1.1, 0.16), V(s * 0.45, 1.04, -0.03)], 0.10));
    for (let i = 0; i < 3; i++) {
      const y = 0.63 + i * 0.12;
      spike(head, mane, V(s * 0.35, y, -0.10), V(s * 0.52, y + 0.10 + i * 0.04, -0.65), 0.12);
    }
  }

  // Paired jaw rims straddle the plaster ridge. Its round cap remains visible between the fangs.
  const lipY = open ? 0.72 : 0.47;
  // On the ridge both lips wrap around the tiled cap. The crown dragon has a free chin.
  const chinY = crown ? 0.19 : open ? 0.065 : 0.10;
  ellipsoid(upper, skin, 0, lipY + 0.04, 0.72, 0.31, 0.18, 0.64);
  for (const s of [-1, 1]) {
    upper.add(skin, tube([V(s * 0.3, 0.57, 0.02), V(s * 0.34, lipY - 0.06, 0.36), V(s * 0.31, lipY, 0.90), V(s * 0.19, lipY + 0.06, 1.25)], 0.082));
    ellipsoid(upper, skin, s * 0.15, lipY + 0.13, 1.1, 0.15, 0.14, 0.19);
    ellipsoid(upper, black, s * 0.175, lipY + 0.18, 1.24, 0.067, 0.052, 0.041);
    lower.add(skin, tube([V(s * 0.31, 0.57, 0.01), V(s * 0.37, 0.29, 0.17), V(s * 0.37, chinY, 0.68), V(s * 0.33, chinY + 0.02, 1.19)], 0.077));
    for (let i = 0; i < 5; i++) {
      const z = 0.38 + i * 0.17;
      const fang = i === 1 || i === 4;
      spike(upper, M.glazeWhite, V(s * 0.34, lipY - 0.04, z), V(s * 0.34, lipY - (fang ? 0.27 : 0.14), z - 0.035), fang ? 0.065 : 0.049);
      spike(lower, M.glazeWhite, V(s * 0.36, chinY + 0.055, z + 0.07), V(s * 0.36, chinY + 0.16, z + 0.085), 0.043);
      spike(head, black, V(s * 0.36, chinY + 0.01, z), V(s * (crown ? 0.59 : 0.47), chinY - (crown ? 0.16 : 0.12), z - 0.11), 0.075);
    }
    // Black whiskers taper away from the nostrils; those on the front-facing head turn up.
    const whisker = crown
      ? [V(s * 0.25, lipY + 0.06, 1.02), V(s * 0.48, lipY + 0.16, 0.94), V(s * 0.57, 1.03, 0.77), V(s * 0.65, 1.2, 0.68)]
      : [V(s * 0.24, lipY + 0.05, 1.05), V(s * 0.37, lipY + 0.13, 1.16), V(s * 0.41, lipY + 0.22, 1.09), V(s * 0.43, lipY + 0.32, 0.98)];
    upper.add(black, tube(whisker.slice(0, 3), 0.028));
    spike(upper, black, whisker[2]!, whisker[3]!, 0.030);
    for (let i = 0; i < 4; i++) {
      const y = 0.32 + i * 0.16;
      spike(head, black, V(s * 0.38, y, 0.06), V(s * 0.61, y + (i - 1.5) * 0.115, -0.18), 0.091);
    }
  }
  if (crown) {
    ellipsoid(lower, skin, 0, chinY + 0.01, 0.73, 0.37, 0.095, 0.53);
    ellipsoid(lower, M.glazeRed, 0, chinY + 0.12, 0.68, 0.23, 0.065, 0.38);
    for (let i = -1; i <= 1; i++) spike(lower, black, V(i * 0.17, chinY, 1.03), V(i * 0.22, chinY - 0.25, 1.1), 0.09);
  }
  const g = new THREE.Group();
  g.name = name;
  // Pitch the ridge dragon's nose onto the cap while keeping its cheek open. Bake
  // the hinge before the dimensional fit so a nonuniform scale introduces no shear.
  const hingeZ = 0.23;
  const pitch = xf(0, lipY, hingeZ, open ? 0.39 : 0.11).multiply(xf(0, -lipY, -hingeZ));
  const muzzle = crown ? upper : new Batch().merge(upper, pitch);
  g.add(head.build(name + "/head"), muzzle.build(name + "/upper-jaw"), lower.build(name + "/lower-jaw"));
  fitCeramic(g, crown ? KARAHAFU_DRAGON : RIDGE_DRAGON);
  return g;
}

export function ridgeDragon(M: Mats, name: string, open: boolean): THREE.Group {
  return ceramicHead(M, name, open, false);
}

/** The body consists of separately fired overlapping scales with green dorsal and side fins. */
export function crownDragon(M: Mats): THREE.Group {
  const name = "seiden/ridge-dragon-karahafu";
  const group = new THREE.Group();
  group.name = name;
  const head = ceramicHead(M, "seiden/karahafu-dragon-head", true, true);
  // The origin is the back end of the ridge. The neck is socketed into the front body section.
  head.position.y = -0.12;
  head.position.z = KARAHAFU_DRAGON.bodyLength + KARAHAFU_DRAGON.length / 2 - 0.22;
  const body = new Batch();
  const segments = 10, pitch = KARAHAFU_DRAGON.bodyLength / segments;
  body.add(M.glazeAmber, new THREE.CylinderGeometry(0.264, 0.21, KARAHAFU_DRAGON.bodyLength - 0.2, 18),
    xf(0, 0.46, KARAHAFU_DRAGON.bodyLength / 2, Math.PI / 2));
  for (let i = 0; i < segments; i++) {
    const z = (i + 0.5) * pitch, r = 0.24 + 0.065 * i / (segments - 1);
    // Shallow round-backed sections sit over the tiled cap; consecutive sections interlock.
    body.sphere(M.glazeAmber, 1, xf(0, 0.46, z, 0, 0, 0, r, r, pitch * 0.64), 16);
    for (const s of [-1, 1]) {
      for (let row = 0; row < 2; row++) {
        body.sphere(M.glazeSkin, 1, xf(s * (r - row * 0.075), 0.45 + row * 0.16, z - row * 0.12, -0.18, s * 0.27, s * -0.3, 0.09, 0.17, pitch * 0.64), 12);
      }
      spike(body, M.glazeGreen, V(s * (r - 0.03), 0.39, z), V(s * (r + 0.1), 0.38, z - 0.18), 0.10);
    }
    spike(body, M.glazeGreen, V(0, 0.43 + r, z), V(0, 0.69 + r, z - 0.15), 0.092);
  }
  // Include the curved end plates in the published 4.9 m overall length.
  const bounds = body.bounds();
  const tail = body.build("seiden/karahafu-dragon-body");
  tail.scale.z = KARAHAFU_DRAGON.bodyLength / (bounds.max.z - bounds.min.z);
  tail.position.z = -bounds.min.z * tail.scale.z;
  group.add(tail, head);
  return group;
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
