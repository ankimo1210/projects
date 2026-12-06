import * as THREE from "three";
import { ONIGAWARA } from "../dims";
import type { Mats } from "./materials";
import { Batch, V, tube, xf } from "./util";

/** A glazed lion seen looking down the 降棟 (+Z). The clay shape and relief
 * follow both installation views on p.5 of the Okinawa pottery WG report. */
export function buildOnigawara(M: Mats, name: string, open: boolean): THREE.Group {
  const b = new Batch();
  const egg = new THREE.SphereGeometry(1, 16, 12);
  const oval = (mat: THREE.Material, x: number, y: number, z: number, rx: number, ry: number, rz: number, tilt = 0) =>
    b.add(mat, egg, xf(x, y, z, 0, 0, tilt, rx, ry, rz));
  const curl = (radius: number, hand: number, surface: (dx: number, dy: number) => THREE.Vector3) => {
    const spiral = Array.from({ length: 19 }, (_, i) => {
      const t = i / 18;
      const a = Math.PI * (0.45 + 2.05 * t);
      const r = radius * (1 - 0.85 * t);
      return surface(hand * Math.cos(a) * r, Math.sin(a) * r);
    });
    b.add(M.glazeGreen, tube(spiral, radius * 0.23, 8, 1));
  };

  // Broad, skirt-shaped beard tapering up to the jaws. Cross-sections are
  // elliptical and the flat foot beds into the ridge.
  const profile = [[0, 0], [0.22, 0], [0.28, 0.045], [0.295, 0.12],
    [0.27, 0.24], [0.22, 0.36], [0.18, 0.48], [0, 0.50]] as const;
  const beard = new THREE.LatheGeometry(profile.map(([r, h]) => new THREE.Vector2(r, h)), 24);
  b.add(M.glazeGreen, beard, xf(0, 0, -0.02, 0, 0, 0, 1, 1, 1.22));
  // Wrap each lock around the actual turned profile, including its flanks.
  const beardPoint = (angle: number, y: number) => {
    const i = profile.findIndex(([, h]) => h >= y);
    const [r0, h0] = profile[i - 1]!;
    const [r1, h1] = profile[i]!;
    const r = THREE.MathUtils.lerp(r0, r1, (y - h0) / (h1 - h0)) + 0.006;
    return V(r * Math.sin(angle), y, -0.02 + 1.22 * r * Math.cos(angle));
  };
  for (const s of [-1, 1]) {
    b.add(M.glazeGreen, tube([beardPoint(s * 0.07, 0.445), beardPoint(s * 0.19, 0.29),
      beardPoint(s * 0.38, 0.16), beardPoint(s * 0.55, 0.09)], 0.015));
    for (const [angle, y, r] of [[0.44, 0.31, 0.060], [0.72, 0.15, 0.076], [1.29, 0.24, 0.067]] as const) {
      curl(r, s, (dx, dy) => beardPoint(s * angle + dx / 0.28, y + dy));
    }
  }
  oval(M.glazeAmber, 0, 0.72, -0.03, 0.235, 0.272, 0.26);
  oval(M.glazeAmber, 0, 0.80, 0.12, 0.19, 0.19, 0.145);
  for (const s of [-1, 1]) {
    oval(M.glazeAmber, s * 0.205, 0.67, 0.045, 0.08, 0.15, 0.13, -s * 0.32);
    oval(M.glazeWhite, s * 0.11, 0.78, 0.197, 0.071, 0.07, 0.074);
    oval(M.glazeBlack, s * 0.108, 0.78, 0.256, 0.048, 0.05, 0.028);
    for (const [x, y, z, r] of [[0.113, 0.887, 0.212, 0.058], [0.169, 0.685, 0.252, 0.048]] as const) {
      const rx = r * 1.22, ry = r * 1.1, rz = 0.033;
      oval(M.glazeGreen, s * x, y, z, rx, ry, rz);
      curl(r, s, (dx, dy) => V(s * x + dx, y + dy, z + rz * Math.sqrt(1 - (dx / rx) ** 2 - (dy / ry) ** 2) + 0.004));
    }
  }

  // The closed form has a continuous tooth line; the open form shows two
  // levels of teeth, a tongue, and a separated lower lip.
  const lowerY = open ? 0.43 : 0.48;
  oval(M.glazeAmber, 0, lowerY, 0.13, 0.185, 0.068, 0.16);
  oval(M.glazeBlack, 0, 0.535, 0.149, 0.176, open ? 0.10 : 0.057, 0.094);
  if (open) oval(M.glazeAmber, 0, lowerY + 0.03, 0.225, 0.084, 0.04, 0.064);
  for (const s of [-1, 1]) {
    oval(M.glazeAmber, s * 0.079, 0.647, 0.201, 0.118, 0.079, 0.106);
    oval(M.glazeAmber, s * 0.052, 0.693, 0.254, 0.071, 0.072, 0.081);
    oval(M.glazeBlack, s * 0.054, 0.698, 0.323, 0.026, 0.027, 0.015);
    b.add(M.glazeWhite, new THREE.ConeGeometry(0.034, open ? 0.095 : 0.067, 9),
      xf(s * 0.135, open ? 0.558 : 0.542, 0.26, Math.PI, 0, s * 0.12));
    if (open) b.add(M.glazeWhite, new THREE.ConeGeometry(0.026, 0.064, 8), xf(s * 0.11, 0.49, 0.245));
    for (let i = 0; i < 3; i++) {
      oval(M.glazeWhite, s * (0.022 + 0.04 * i), 0.57, 0.266 - i * 0.005, 0.027, open ? 0.025 : 0.041, 0.025);
    }
  }
  const group = b.build(name);
  const size = b.bounds().getSize(new THREE.Vector3());
  group.scale.set(ONIGAWARA.width / size.x, (ONIGAWARA.height + (open ? ONIGAWARA.openHeightDelta : 0)) / size.y,
    ONIGAWARA.length / size.z);
  return group;
}
