import * as THREE from "three";
import { beforeAll, describe, expect, it } from "vitest";
import { BAYS_X, BAYS_Z, checks, CORRIDORS, ELEV, FRONT, KOHAI, KOHAI_PROJ, LOWER_D, SEIDEN, WALL } from "../src/dims";
import { buildShurijo, modelStats } from "../src/model";
import { curve, stripGeometry } from "../src/model/roofs";

let root: THREE.Group;
const box = (name: string) => {
  const o = root.getObjectByName(name);
  if (!o) throw new Error(`no object named ${name}`);
  return new THREE.Box3().setFromObject(o);
};
const size = (name: string) => box(name).getSize(new THREE.Vector3());

beforeAll(() => {
  root = buildShurijo();
  root.updateMatrixWorld(true);
});

describe("dimensions", () => {
  it("bays add up to the published 桁行 and 梁間", () => {
    expect(BAYS_X).toHaveLength(11);
    expect(BAYS_Z).toHaveLength(7);
    expect(checks.baysX).toBeCloseTo(SEIDEN.lowerW, 3);
    expect(checks.upperFromBaysX).toBeCloseTo(SEIDEN.upperW, 3);
    expect(checks.upperFromBaysZ).toBeCloseTo(SEIDEN.upperD, 3);
    expect(checks.baysZ).toBeCloseTo(LOWER_D, 3);
  });
  it("the derived depth reproduces the 1F floor area and the 向拝 reach", () => {
    expect(LOWER_D * SEIDEN.lowerW).toBeCloseTo(SEIDEN.floor1Area, 0);
    expect(LOWER_D + KOHAI_PROJ).toBeCloseTo(SEIDEN.depthToKohai, 3);
  });
});

describe("Seiden geometry", () => {
  it("lower and upper tiers have the published widths (post centre to post centre)", () => {
    const post = 0.2 * 2;
    expect(size("seiden/lower-body").x).toBeGreaterThan(SEIDEN.lowerW);
    // the 霧除 hoods stand out about a metre on each side
    expect(size("seiden/lower-body").x).toBeLessThan(SEIDEN.lowerW + post + 2.4);
    expect(size("seiden/upper-body").x).toBeCloseTo(SEIDEN.upperW + 0.44, 1);
    expect(size("seiden/upper-body").z).toBeCloseTo(SEIDEN.upperD + 0.44, 1);
  });
  it("the 基壇 is 1.879 m high", () => {
    const b = box("seiden/platform");
    expect(b.min.y).toBeCloseTo(0, 3);
    const paving = root.getObjectByName("seiden/platform/paving");
    expect(paving).toBeTruthy();
    expect(new THREE.Box3().setFromObject(paving!).max.y).toBeCloseTo(SEIDEN.platformH, 1);
  });
  it("the 大龍柱 are 3.106 m, stand on their 台石 and face each other", () => {
    for (const n of ["a", "un"]) {
      const b = box(`seiden/dragon-pillar-${n}`);
      expect(b.min.y).toBeCloseTo(FRONT.dragonBaseH, 2);
      expect(b.max.y - b.min.y).toBeGreaterThan(SEIDEN.dragonPillarH - 0.12);
      expect(b.max.y - b.min.y).toBeLessThan(SEIDEN.dragonPillarH + 0.12);
    }
    const a = root.getObjectByName("seiden/dragon-pillar-a")!;
    const un = root.getObjectByName("seiden/dragon-pillar-un")!;
    const fa = new THREE.Vector3(0, 0, 1).applyQuaternion(a.getWorldQuaternion(new THREE.Quaternion()));
    const fu = new THREE.Vector3(0, 0, 1).applyQuaternion(un.getWorldQuaternion(new THREE.Quaternion()));
    expect(a.position.x).toBeGreaterThan(0);
    expect(fa.x).toBeCloseTo(-1, 5);
    expect(fu.x).toBeCloseTo(1, 5);
  });
  it("roof heights match the elevation drawing", () => {
    const upper = box("seiden/roof-upper");
    expect(upper.max.y).toBeCloseTo(ELEV.ridgeTop, 1);
    expect(box("seiden/roof-upper/tiles").min.y).toBeCloseTo(ELEV.upperEave, 1);
    const lower = box("seiden/roof-lower/tiles");
    expect(lower.max.y).toBeCloseTo(ELEV.upperBase, 0);
    const dragons = ["north", "south", "karahafu"].map((n) => box(`seiden/ridge-dragon-${n}`));
    expect(dragons).toHaveLength(3);
    expect(Math.max(dragons[0]!.max.y, dragons[1]!.max.y)).toBeGreaterThan(ELEV.dragonTop - 0.4);
    expect(Math.max(dragons[0]!.max.y, dragons[1]!.max.y)).toBeLessThan(ELEV.dragonTop + 0.4);
  });
  it("the 龍頭棟飾 on the 大棟 look inward at each other, the third looks out from the 唐破風", () => {
    const facing = (n: string) => new THREE.Vector3(0, 0, 1).applyQuaternion(root.getObjectByName(n)!.getWorldQuaternion(new THREE.Quaternion()));
    const north = root.getObjectByName("seiden/ridge-dragon-north")!;
    expect(north.position.x).toBeLessThan(0);
    expect(facing("seiden/ridge-dragon-north").x).toBeCloseTo(1, 5);
    expect(facing("seiden/ridge-dragon-south").x).toBeCloseTo(-1, 5);
    expect(facing("seiden/ridge-dragon-karahafu").z).toBeCloseTo(1, 5);
    // each stays within the length of the ridge
    expect(box("seiden/ridge-dragon-north").min.x).toBeGreaterThan(box("seiden/roof-upper").min.x);
  });
  it("the front wall is divided at the levels read from the photograph", () => {
    const levels = [SEIDEN.platformH, WALL.floor, WALL.win1Bottom, WALL.win1Top, WALL.hoodBottom, WALL.hoodTop, WALL.win2Top, WALL.top, ELEV.lowerEave];
    for (let i = 1; i < levels.length; i++) expect(levels[i]!).toBeGreaterThan(levels[i - 1]!);
    const floor = root.getObjectByName("seiden/platform/limestone-new")!;
    expect(new THREE.Box3().setFromObject(floor).max.y).toBeCloseTo(WALL.floor, 3);
    // the 霧除 stands out from the wall but stays under the eave
    const lower = box("seiden/lower-body");
    expect(lower.max.z).toBeGreaterThan(LOWER_D / 2 + 0.5);
    expect(lower.max.z).toBeLessThan(box("seiden/roof-lower/tiles").max.z);
  });
  it("the 唐破風 crowns at the drawn height and its 妻飾 sits under it", () => {
    const tiles = box("seiden/karahafu/tiles");
    expect(tiles.max.y).toBeGreaterThan(KOHAI.roofCrown);
    expect(tiles.max.y).toBeLessThan(KOHAI.roofCrown + 0.15);
    expect(tiles.max.x).toBeCloseTo(FRONT.karahafuHalf, 2);
    const ground = box("seiden/karahafu/trim/gofun");
    expect(ground.min.y).toBeCloseTo(KOHAI.friezeBottom, 1);
    const gable = box("seiden/karahafu/trim/navy");
    expect(gable.min.y).toBeGreaterThan(KOHAI.gableBase);
    expect(gable.max.y).toBeLessThan(KOHAI.roofCrown - KOHAI.vergeBand - KOHAI.vergeBoard);
  });
  it("the corridors join the Seiden's sides under its lower eave", () => {
    const n = box("corridor-north");
    const s = box("corridor-south");
    expect(n.max.x).toBeCloseTo(-SEIDEN.lowerW / 2, 0);
    expect(s.min.x).toBeCloseTo(SEIDEN.lowerW / 2, 0);
    expect(n.max.x - n.min.x).toBeGreaterThan(CORRIDORS.north.len);
    expect(s.max.x - s.min.x).toBeGreaterThan(CORRIDORS.south.len);
    for (const b of [n, s]) {
      expect(b.min.y).toBeCloseTo(0, 3);
      expect(b.max.y).toBeLessThan(ELEV.lowerEave);
    }
  });
  it("is symmetric about the axis", () => {
    for (const n of ["seiden/roof-upper", "seiden/roof-lower", "seiden/platform", "seiden/karahafu"]) {
      const b = box(n);
      expect(b.min.x + b.max.x).toBeCloseTo(0, 2);
    }
  });
});

describe("mesh health", () => {
  it("has no NaN and no empty meshes", () => {
    let meshes = 0;
    root.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return;
      meshes++;
      const g = o.geometry as THREE.BufferGeometry;
      const pos = g.getAttribute("position");
      expect(pos.count, o.name).toBeGreaterThan(0);
      for (const name of ["position", "normal", "uv"]) {
        const arr = g.getAttribute(name).array as ArrayLike<number>;
        for (let i = 0; i < arr.length; i++) if (!Number.isFinite(arr[i])) throw new Error(`${o.name}: ${name}[${i}] is not finite`);
      }
      const nrm = g.getAttribute("normal");
      for (let i = 0; i < nrm.count; i++) {
        const len = Math.hypot(nrm.getX(i), nrm.getY(i), nrm.getZ(i));
        if (Math.abs(len - 1) > 1e-3) throw new Error(`${o.name}: normal ${i} has length ${len}`);
      }
      if (g.index) {
        let max = 0;
        for (let i = 0; i < g.index.count; i++) max = Math.max(max, g.index.getX(i));
        expect(max, o.name).toBeLessThan(pos.count);
      }
    });
    expect(meshes).toBeGreaterThan(20);
    const s = modelStats(root);
    expect(s.triangles).toBeGreaterThan(200_000);
    expect(s.triangles).toBeLessThan(2_500_000);
  });
  it("roof tiles face the sky", () => {
    for (const n of ["seiden/roof-upper/tiles", "seiden/roof-lower/tiles", "seiden/karahafu/tiles", "corridor-north/roof/tiles", "hokuden/roof/tiles"]) {
      const m = root.getObjectByName(n) as THREE.Mesh;
      const nrm = m.geometry.getAttribute("normal");
      let up = 0;
      for (let i = 0; i < nrm.count; i++) up += nrm.getY(i);
      expect(up / nrm.count, n).toBeGreaterThan(0.3);
    }
  });
  it("clips tile columns exactly along a hip", () => {
    // a 45° hip: every column must stop on the line t = 1 - |c|
    const g = stripGeometry({
      c0: -1, c1: 1, cols: 8, steps: 4,
      segs: [(c) => (1 - Math.abs(c) > 0 ? [0, 1 - Math.abs(c)] : null)],
      pos: (c, a, out) => out.set(c, 0, a),
      vOf: (a) => a,
    });
    const pos = g.getAttribute("position");
    for (let i = 0; i < pos.count; i++) expect(pos.getZ(i)).toBeLessThanOrEqual(1 - Math.abs(pos.getX(i)) + 1e-6);
    expect(curve(0.6)(0)).toBe(0);
    expect(curve(0.6)(1)).toBeCloseTo(1, 12);
  });
});
