import * as THREE from "three";
import { HEADING, place, type Side } from "./roofs";
import { Batch, boxGeo, xf } from "./util";

const total = (a: readonly number[]) => a.reduce((s, v) => s + v, 0);

/** One textured panel per bay along a wall standing `half` from the centre. `pick` may skip a bay. */
export function wallRun(b: Batch, side: Side, bays: readonly number[], half: number, y0: number, y1: number, pick: (i: number, n: number) => THREE.Material | null): void {
  const v = new THREE.Vector3();
  let u = -total(bays) / 2;
  bays.forEach((w, i) => {
    const uc = u + w / 2;
    u += w;
    const mat = pick(i, bays.length);
    if (!mat) return;
    place(side, uc, half, (y0 + y1) / 2, v);
    b.add(mat, new THREE.PlaneGeometry(w, y1 - y0), xf(v.x, v.y, v.z, 0, HEADING[side]));
  });
}

/** Round posts on every bay line of a wall, including both corners. */
export function postRun(b: Batch, mat: (j: number) => THREE.Material, side: Side, bays: readonly number[], half: number, y0: number, y1: number, r: number): void {
  const v = new THREE.Vector3();
  let u = -total(bays) / 2;
  for (let j = 0; j <= bays.length; j++) {
    place(side, u, half, y0, v);
    b.cyl(mat(j), r, r, y1 - y0, v.x, y0, v.z, 12);
    u += bays[j] ?? 0;
  }
}

/** A straight bar along a wall between two eave-wise coordinates (beams, sills, 霧除). */
export function barRun(b: Batch, mat: THREE.Material, side: Side, u0: number, u1: number, half: number, y: number, h: number, depth: number, tilt = 0): void {
  const v = new THREE.Vector3();
  place(side, (u0 + u1) / 2, half, y + h / 2, v);
  b.add(mat, new THREE.BoxGeometry(Math.abs(u1 - u0), h, depth), xf(v.x, v.y, v.z, tilt, HEADING[side]));
}

/**
 * A flat panel on a wall between two eave-wise coordinates. With `uvScale` the texture tiles at that many
 * metres per repeat; otherwise `uRange` picks the part of the texture shown (reverse it to mirror). */
export function panel(b: Batch, mat: THREE.Material, side: Side, u0: number, u1: number, half: number, y0: number, y1: number, uvScale = 0, uRange: readonly [number, number] = [0, 1]): void {
  const v = new THREE.Vector3();
  const g = new THREE.PlaneGeometry(Math.abs(u1 - u0), y1 - y0);
  const uv = g.getAttribute("uv") as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) {
    if (uvScale > 0) uv.setXY(i, (uv.getX(i) * Math.abs(u1 - u0)) / uvScale, (uv.getY(i) * (y1 - y0)) / uvScale);
    else uv.setX(i, uRange[0] + (uRange[1] - uRange[0]) * uv.getX(i));
  }
  place(side, (u0 + u1) / 2, half, (y0 + y1) / 2, v);
  b.add(mat, g, xf(v.x, v.y, v.z, 0, HEADING[side]));
}

/** A box on a wall: `u0..u1` along it, `depth` thick about `half`, from `y0` to `y1`, optionally tipped outward by `tilt`. */
export function block(b: Batch, mat: THREE.Material, side: Side, u0: number, u1: number, half: number, y0: number, y1: number, depth: number, tilt = 0, uvScale = 0): void {
  const v = new THREE.Vector3();
  place(side, (u0 + u1) / 2, half, (y0 + y1) / 2, v);
  b.add(mat, boxGeo(Math.abs(u1 - u0), y1 - y0, depth, uvScale), xf(v.x, v.y, v.z, tilt, HEADING[side]));
}
