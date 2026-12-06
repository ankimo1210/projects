import * as THREE from "three";
import { makeMaterials } from "./materials";
import { buildPrecinct } from "./precinct";
import { buildCorridors, buildSeiden } from "./seiden";

export interface ModelStats {
  meshes: number;
  triangles: number;
  vertices: number;
}

export function buildShurijo(): THREE.Group {
  const M = makeMaterials();
  const root = new THREE.Group();
  root.name = "shurijo";
  root.add(buildSeiden(M), ...buildCorridors(M), buildPrecinct(M));
  root.traverse((o) => {
    if (o instanceof THREE.Mesh) unitNormals(o.geometry as THREE.BufferGeometry);
  });
  return root;
}

/** Zero-area triangles (where a tile column is clipped to nothing at a hip) leave zero normals; glTF wants unit ones. */
function unitNormals(g: THREE.BufferGeometry): void {
  const n = g.getAttribute("normal") as THREE.BufferAttribute;
  for (let i = 0; i < n.count; i++) {
    const x = n.getX(i), y = n.getY(i), z = n.getZ(i);
    const len = Math.hypot(x, y, z);
    if (len < 1e-6) n.setXYZ(i, 0, 1, 0);
    else if (Math.abs(len - 1) > 1e-4) n.setXYZ(i, x / len, y / len, z / len);
  }
}

export function modelStats(root: THREE.Object3D): ModelStats {
  const s: ModelStats = { meshes: 0, triangles: 0, vertices: 0 };
  root.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return;
    const g = o.geometry as THREE.BufferGeometry;
    s.meshes++;
    s.vertices += g.getAttribute("position").count;
    s.triangles += (g.index ? g.index.count : g.getAttribute("position").count) / 3;
  });
  return s;
}
