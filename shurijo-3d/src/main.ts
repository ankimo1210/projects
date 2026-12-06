import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { Sky } from "three/addons/objects/Sky.js";
import { buildShurijo, modelStats } from "./model";

const canvas = document.getElementById("view") as HTMLCanvasElement;
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 0.62;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(38, 1, 0.3, 2000);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI / 2 - 0.02;
controls.minDistance = 3;
controls.maxDistance = 260;

// The Seiden faces west, so the afternoon sun lights its front. In model axes
// the front is +Z and south is +X.
const sunDir = new THREE.Vector3(0.42, 0.62, 0.66).normalize();
const sky = new Sky();
sky.scale.setScalar(4000);
const u = sky.material.uniforms;
u["turbidity"]!.value = 4;
u["rayleigh"]!.value = 1.4;
u["mieCoefficient"]!.value = 0.004;
u["mieDirectionalG"]!.value = 0.8;
u["sunPosition"]!.value.copy(sunDir);
scene.add(sky);

const pmrem = new THREE.PMREMGenerator(renderer);
const skyScene = new THREE.Scene();
skyScene.add(sky.clone());
scene.environment = pmrem.fromScene(skyScene).texture;
scene.environmentIntensity = 0.04;

const sun = new THREE.DirectionalLight(0xfff1dc, 3.4);
sun.position.copy(sunDir).multiplyScalar(160).add(new THREE.Vector3(0, 0, 25));
sun.target.position.set(0, 0, 25);
sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
const sc = sun.shadow.camera;
sc.left = -75;
sc.right = 75;
sc.top = 75;
sc.bottom = -75;
sc.near = 20;
sc.far = 320;
sun.shadow.bias = -0.0003;
sun.shadow.normalBias = 0.06;
scene.add(sun, sun.target, new THREE.HemisphereLight(0xcfe0ff, 0x9a8468, 0.5));

// the paving runs out to a hazy horizon instead of ending at an edge
scene.fog = new THREE.Fog(0xd6e2ee, 160, 520);

const model = buildShurijo();
scene.add(model);

type View = { label: string; pos: [number, number, number]; target: [number, number, number] };
const VIEWS: Record<string, View> = {
  front: { label: "正面", pos: [0, 5.5, 52], target: [0, 8.2, 0] },
  aerial: { label: "俯瞰", pos: [62, 58, 104], target: [0, 4, 26] },
  oblique: { label: "斜め", pos: [-19, 7, 44], target: [0, 8, 4] },
  roof: { label: "屋根", pos: [21, 21, 27], target: [2, 13.5, 0] },
  karahafu: { label: "唐破風", pos: [5, 6.5, 27], target: [0, 8.6, 12] },
  dragon: { label: "大龍柱", pos: [9.5, 3.4, 25], target: [3.2, 2.9, 17.2] },
  ridge: { label: "龍頭棟飾", pos: [4.8, 18.8, 4.5], target: [7.85, 17.45, 0] },
  una: { label: "御庭", pos: [14, 16, 66], target: [-2, 4, 22] },
};

function setView(name: string): void {
  const v = VIEWS[name];
  if (!v) return;
  camera.position.set(...v.pos);
  controls.target.set(...v.target);
  controls.update();
  for (const b of document.querySelectorAll<HTMLButtonElement>("#views button")) b.setAttribute("aria-pressed", String(b.dataset["view"] === name));
}

const viewBox = document.getElementById("views")!;
for (const [name, v] of Object.entries(VIEWS)) {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = v.label;
  b.dataset["view"] = name;
  b.addEventListener("click", () => setView(name));
  viewBox.append(b);
}

function exportGlb(): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    new GLTFExporter().parse(
      model,
      (out) => (out instanceof ArrayBuffer ? resolve(out) : reject(new Error("expected a binary glTF"))),
      (err) => reject(err),
      { binary: true },
    );
  });
}

document.getElementById("export")!.addEventListener("click", async () => {
  const blob = new Blob([await exportGlb()], { type: "model/gltf-binary" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "shurijo-seiden.glb";
  a.click();
  URL.revokeObjectURL(a.href);
});

const stats = modelStats(model);
document.getElementById("stats")!.textContent = `${stats.meshes} メッシュ ／ ${Math.round(stats.triangles).toLocaleString()} 三角形`;

function resize(): void {
  const w = window.innerWidth;
  const h = window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();

const params = new URLSearchParams(location.search);
if (params.has("bare")) document.body.classList.add("bare");
setView(params.get("view") ?? "front");

let frames = 0;
renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
  frames++;
});

// hook for the screenshot and export scripts in e2e/
declare global {
  interface Window {
    __shuri: {
      setView: (name: string) => void;
      look: (pos: [number, number, number], target: [number, number, number]) => void;
      views: string[];
      stats: typeof stats;
      frames: () => number;
      exportGlbBase64: () => Promise<string>;
    };
  }
}
window.__shuri = {
  setView,
  look: (pos, target) => {
    camera.position.set(...pos);
    controls.target.set(...target);
    controls.update();
  },
  views: Object.keys(VIEWS),
  stats,
  frames: () => frames,
  exportGlbBase64: async () => {
    const bytes = new Uint8Array(await exportGlb());
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(s);
  },
};
