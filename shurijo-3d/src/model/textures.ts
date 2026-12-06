// Every texture is painted in code onto a canvas; the project ships no image files.
// Outside a browser (unit tests) there is no canvas, so each function returns null
// and the materials fall back to flat colours.
import * as THREE from "three";
import { rng } from "./util";

type G = CanvasRenderingContext2D;
type Draw = (g: G, w: number, h: number) => void;

export function canvasTexture(w: number, h: number, draw: Draw, repeat = true): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const g = c.getContext("2d");
  if (!g) return null;
  draw(g, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = repeat ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
  t.anisotropy = 8;
  return t;
}

function speckle(g: G, w: number, h: number, n: number, alpha: number, rand: () => number): void {
  for (let i = 0; i < n; i++) {
    g.fillStyle = rand() < 0.5 ? `rgba(0,0,0,${alpha * rand()})` : `rgba(255,255,255,${alpha * rand()})`;
    const s = 1 + rand() * 2.5;
    g.fillRect(rand() * w, rand() * h, s, s);
  }
}

/** One column of 本瓦葺 by one tile length: 平瓦 at the edges, 丸瓦 in the middle, 漆喰 on the joints. */
export const tileTex = () =>
  canvasTexture(64, 64, (g, w, h) => {
    const rand = rng(11);
    // 平瓦 washed pale by the plaster run into its joints, with a sliver of red at each course
    g.fillStyle = "#dcc3b2";
    g.fillRect(0, 0, w, h);
    g.fillStyle = "#b9583a";
    g.fillRect(0, h * 0.5, w, h * 0.09);
    // 丸瓦: a red tile, then a broad ring of 漆喰 over the joint
    const x0 = w * 0.24;
    const x1 = w * 0.76;
    const grad = g.createLinearGradient(x0, 0, x1, 0);
    grad.addColorStop(0, "#a03c23");
    grad.addColorStop(0.5, "#c04e2d");
    grad.addColorStop(1, "#a03c23");
    g.fillStyle = grad;
    g.fillRect(x0, 0, x1 - x0, h);
    g.fillStyle = "#f1ebdd";
    g.fillRect(x0 - w * 0.04, 0, x1 - x0 + w * 0.08, h * 0.36);
    g.fillRect(x0 - w * 0.04, 0, w * 0.06, h);
    g.fillRect(x1 - w * 0.02, 0, w * 0.06, h);
    speckle(g, w, h, 200, 0.07, rand);
  });

/** Underside of the eaves: one 垂木 per column. */
export const rafterTex = () =>
  canvasTexture(32, 32, (g, w, h) => {
    g.fillStyle = "#5c150e";
    g.fillRect(0, 0, w, h);
    g.fillStyle = "#9c261a";
    g.fillRect(w * 0.3, 0, w * 0.4, h);
  });

/** 琉球石灰岩の布積: coursed ashlar, 4 m per repeat. */
export const stoneTex = (seed: number, light: number) =>
  canvasTexture(512, 512, (g, w, h) => {
    const rand = rng(seed);
    const rows = 8;
    const rh = h / rows;
    for (let r = 0; r < rows; r++) {
      let x = -rand() * 80;
      while (x < w) {
        const bw = 56 + rand() * 96;
        const v = light + (rand() - 0.5) * 18;
        g.fillStyle = `rgb(${v + 6},${v},${v - 16})`;
        g.fillRect(x, r * rh, bw, rh);
        g.strokeStyle = "rgba(60,52,40,0.55)";
        g.lineWidth = 2;
        g.strokeRect(x + 1, r * rh + 1, bw - 1, rh - 1);
        x += bw;
      }
    }
    speckle(g, w, h, 9000, 0.09, rand);
  });

export interface Palette {
  wall: string;
  board: string;
  bar: string;
  frame: string;
  dark: string;
}
export const RED: Palette = { wall: "#96241a", board: "#7c1b13", bar: "#a92c1e", frame: "#6d1710", dark: "#170c0a" };
export const WOOD: Palette = { wall: "#7a5a3d", board: "#614630", bar: "#8b6a49", frame: "#4f3824", dark: "#15100b" };

function planks(g: G, x: number, y: number, w: number, h: number, p: Palette, rand: () => number): void {
  g.fillStyle = p.wall;
  g.fillRect(x, y, w, h);
  for (let bx = x; bx < x + w; bx += 22) {
    g.fillStyle = `rgba(0,0,0,${0.03 + rand() * 0.1})`;
    g.fillRect(bx, y, 22, h);
    g.fillStyle = p.board;
    g.fillRect(bx, y, 2, h);
  }
}

function frame(g: G, x: number, y: number, w: number, h: number, p: Palette, t = 8): void {
  g.strokeStyle = p.frame;
  g.lineWidth = t;
  g.strokeRect(x, y, w, h);
}

export type BayKind = "plain" | "grid" | "bars" | "band" | "door";

/** One bay of wall, stretched over a single quad. */
export const bayTex = (kind: BayKind, p: Palette, seed: number) =>
  canvasTexture(512, 512, (g, w, h) => {
    const rand = rng(seed);
    planks(g, 0, 0, w, h, p, rand);
    const open = (x: number, y: number, ww: number, hh: number) => {
      g.fillStyle = p.dark;
      g.fillRect(x, y, ww, hh);
    };
    if (kind === "grid") {
      // 1F: a 格子 window over a boarded dado
      const x = w * 0.16, y = h * 0.2, ww = w * 0.68, hh = h * 0.5;
      open(x, y, ww, hh);
      g.fillStyle = p.bar;
      for (let i = 1; i < 9; i++) g.fillRect(x + (ww * i) / 9 - 3, y, 6, hh);
      for (let j = 1; j < 7; j++) g.fillRect(x, y + (hh * j) / 7 - 3, ww, 6);
      frame(g, x, y, ww, hh, p, 12);
      g.fillStyle = p.frame;
      g.fillRect(0, h * 0.78, w, 10);
    } else if (kind === "bars" || kind === "band") {
      // 2F and 3F: 連子 — close-set vertical bars
      const x = w * 0.05, ww = w * 0.9;
      const y = kind === "bars" ? h * 0.16 : h * 0.14;
      const hh = kind === "bars" ? h * 0.62 : h * 0.72;
      open(x, y, ww, hh);
      g.fillStyle = p.bar;
      const n = 24;
      for (let i = 0; i < n; i++) g.fillRect(x + (ww * (i + 0.3)) / n, y, (ww / n) * 0.45, hh);
      if (kind === "bars") g.fillRect(x, y + hh * 0.5 - 4, ww, 8);
      frame(g, x, y, ww, hh, p, 12);
    } else if (kind === "door") {
      // the centre bay: lattice doors folded back, a glint of the 御差床 inside
      open(0, h * 0.06, w, h * 0.94);
      const glow = g.createRadialGradient(w / 2, h * 0.6, 10, w / 2, h * 0.6, w * 0.3);
      glow.addColorStop(0, "rgba(190,150,60,0.55)");
      glow.addColorStop(1, "rgba(120,40,20,0)");
      g.fillStyle = glow;
      g.fillRect(w * 0.2, h * 0.25, w * 0.6, h * 0.7);
      for (const x of [0, w * 0.8]) {
        g.fillStyle = p.wall;
        g.fillRect(x, h * 0.06, w * 0.2, h * 0.94);
        g.fillStyle = p.dark;
        for (let i = 0; i < 4; i++) for (let j = 0; j < 9; j++) g.fillRect(x + 10 + i * 24, h * 0.1 + j * 34, 15, 24);
      }
      g.fillStyle = "#c9a43f";
      g.fillRect(0, h * 0.05, w, 6);
    }
    g.fillStyle = p.frame;
    g.fillRect(0, 0, w, 14);
    g.fillRect(0, h - 14, w, 14);
    speckle(g, w, h, 1500, 0.05, rand);
  });

/** 御庭の磚: bands of red and pale tiles across the whole courtyard (not tiled). */
export const senTex = (nsMetres: number, ewMetres: number, period: number, red: number) =>
  canvasTexture(2048, 2048, (g, w, h) => {
    const rand = rng(31);
    const tile = 0.3;
    const nx = Math.ceil(nsMetres / tile);
    const nz = Math.ceil(ewMetres / tile);
    const pw = w / nx;
    const ph = h / nz;
    for (let j = 0; j < nz; j++) {
      const isRed = ((j * tile) % period) < red;
      for (let i = 0; i < nx; i++) {
        const v = (rand() - 0.5) * 22;
        g.fillStyle = isRed ? `rgb(${168 + v},${88 + v * 0.6},${62 + v * 0.5})` : `rgb(${214 + v},${202 + v},${180 + v})`;
        g.fillRect(i * pw, j * ph, pw + 0.5, ph + 0.5);
      }
    }
    g.strokeStyle = "rgba(60,40,30,0.28)";
    g.lineWidth = 1;
    for (let i = 0; i <= nx; i++) {
      g.beginPath();
      g.moveTo(i * pw, 0);
      g.lineTo(i * pw, h);
      g.stroke();
    }
    for (let j = 0; j <= nz; j++) {
      g.beginPath();
      g.moveTo(0, j * ph);
      g.lineTo(w, j * ph);
      g.stroke();
    }
  }, false);

/** Red 磚 for the 浮道, 2.4 m per repeat. */
export const redTileTex = () =>
  canvasTexture(256, 256, (g, w, h) => {
    const rand = rng(41);
    const n = 8;
    for (let j = 0; j < n; j++)
      for (let i = 0; i < n; i++) {
        const v = (rand() - 0.5) * 24;
        g.fillStyle = `rgb(${150 + v},${70 + v * 0.6},${48 + v * 0.5})`;
        g.fillRect((i * w) / n, (j * h) / n, w / n, h / n);
        g.strokeStyle = "rgba(50,25,18,0.5)";
        g.strokeRect((i * w) / n + 0.5, (j * h) / n + 0.5, w / n, h / n);
      }
  });

/** 桐油朱ぬりに金龍五色之雲: a gold dragon winding up a red column among five-coloured clouds. */
export const dragonColumnTex = () =>
  canvasTexture(256, 512, (g, w, h) => {
    const rand = rng(51);
    g.fillStyle = "#9a2318";
    g.fillRect(0, 0, w, h);
    const clouds = ["#2f5f9e", "#3f8a5a", "#e9e2cf", "#d9b24a", "#c7452f"];
    for (let i = 0; i < 26; i++) {
      const cx = rand() * w, cy = rand() * h, r = 4 + rand() * 5;
      g.fillStyle = clouds[i % clouds.length]!;
      // a flat-bottomed cloud: three lobes over a bar
      g.fillRect(cx - r * 1.6, cy, r * 3.2, r * 0.6);
      for (let k = -1; k <= 1; k++) {
        g.beginPath();
        g.arc(cx + k * r, cy, r * (k === 0 ? 0.95 : 0.7), Math.PI, 0);
        g.fill();
      }
    }
    // the body is a diagonal band, which becomes a helix once wrapped round the shaft
    for (let y = -40; y < h + 40; y += 3) {
      const x = ((y * 0.5) % w + w) % w;
      for (const dx of [-w, 0, w]) {
        g.fillStyle = "#d9b24a";
        g.beginPath();
        g.arc(x + dx, y, 21, 0, Math.PI * 2);
        g.fill();
      }
    }
    g.strokeStyle = "#8a6a1e";
    g.lineWidth = 2;
    for (let y = -40; y < h + 40; y += 12) {
      const x = ((y * 0.5) % w + w) % w;
      for (const dx of [-w, 0, w]) {
        g.beginPath();
        g.arc(x + dx, y, 13, 0.2, Math.PI - 0.2);
        g.stroke();
      }
    }
  });

/** Fish-scale relief for the stone dragons. */
export const scaleTex = (base: string, line: string) =>
  canvasTexture(128, 128, (g, w, h) => {
    g.fillStyle = base;
    g.fillRect(0, 0, w, h);
    g.strokeStyle = line;
    g.lineWidth = 2.5;
    const r = 16;
    for (let j = -1; j < h / r + 1; j++)
      for (let i = -1; i < w / (2 * r) + 1; i++) {
        g.beginPath();
        g.arc(i * 2 * r + (j % 2 ? r : 0), j * r, r, 0, Math.PI);
        g.stroke();
      }
  });

/** 透欄間: gilded openwork of peonies and scrolling leaves. */
export const ranmaTex = () =>
  canvasTexture(512, 128, (g, w, h) => {
    const rand = rng(61);
    g.fillStyle = "#12241c";
    g.fillRect(0, 0, w, h);
    for (let i = 0; i < 60; i++) {
      const cx = rand() * w, cy = rand() * h, r = 8 + rand() * 16;
      g.strokeStyle = i % 3 ? "#d9b24a" : "#3f8a5a";
      g.lineWidth = 4;
      g.beginPath();
      g.arc(cx, cy, r, rand() * 6, rand() * 6 + 3.6);
      g.stroke();
    }
    for (let i = 0; i < 9; i++) {
      const cx = (i + 0.5) * (w / 9), cy = h / 2 + (rand() - 0.5) * 30;
      for (let k = 0; k < 6; k++) {
        g.fillStyle = k % 2 ? "#e9d9c8" : "#c7452f";
        g.beginPath();
        g.arc(cx + Math.cos(k) * 9, cy + Math.sin(k) * 9, 8, 0, Math.PI * 2);
        g.fill();
      }
      g.fillStyle = "#d9b24a";
      g.beginPath();
      g.arc(cx, cy, 5, 0, Math.PI * 2);
      g.fill();
    }
    g.strokeStyle = "#d9b24a";
    g.lineWidth = 8;
    g.strokeRect(0, 0, w, h);
  }, false);

// ---------------------------------------------------------------------------
// Second pass: surfaces studied from photographs of the building.

/** Vertical boards, 2 m per repeat, for walls and the 霧除. */
export const plankTex = (p: Palette, seed: number) =>
  canvasTexture(256, 256, (g, w, h) => {
    const rand = rng(seed);
    g.fillStyle = p.wall;
    g.fillRect(0, 0, w, h);
    const n = 10;
    for (let i = 0; i < n; i++) {
      g.fillStyle = `rgba(0,0,0,${rand() * 0.1})`;
      g.fillRect((i * w) / n, 0, w / n, h);
      g.fillStyle = "rgba(0,0,0,0.3)";
      g.fillRect((i * w) / n, 0, 1.5, h);
    }
    speckle(g, w, h, 700, 0.05, rand);
  });

/** 障子: white paper behind a thin frame. */
export const shojiTex = () =>
  canvasTexture(128, 256, (g, w, h) => {
    g.fillStyle = "#efeadc";
    g.fillRect(0, 0, w, h);
    g.strokeStyle = "rgba(120,110,95,0.35)";
    g.lineWidth = 2;
    for (let i = 1; i < 3; i++) {
      g.beginPath();
      g.moveTo((i * w) / 3, 0);
      g.lineTo((i * w) / 3, h);
      g.stroke();
    }
    for (let j = 1; j < 7; j++) {
      g.beginPath();
      g.moveTo(0, (j * h) / 7);
      g.lineTo(w, (j * h) / 7);
      g.stroke();
    }
  }, false);

/** The entrance: four leaves of horizontal slats in dark lacquer. */
export const doorTex = () =>
  canvasTexture(512, 512, (g, w, h) => {
    g.fillStyle = "#3a0f0b";
    g.fillRect(0, 0, w, h);
    for (let i = 0; i < 4; i++) {
      const x = (i * w) / 4;
      for (let y = 10; y < h - 10; y += 22) {
        g.fillStyle = "#6c1a12";
        g.fillRect(x + 12, y, w / 4 - 24, 13);
        g.fillStyle = "rgba(255,160,120,0.12)";
        g.fillRect(x + 12, y, w / 4 - 24, 3);
      }
      g.fillStyle = "#2a0a08";
      g.fillRect(x - 5, 0, 10, h);
    }
    g.fillStyle = "#2a0a08";
    g.fillRect(0, 0, w, 10);
    g.fillRect(0, h - 10, w, 10);
  }, false);

function scroll(g: G, x: number, y: number, r: number, turns: number, dir: number): void {
  g.beginPath();
  for (let a = 0; a <= turns * Math.PI * 2; a += 0.2) {
    const rr = r * (1 - a / (turns * Math.PI * 2 + 1));
    const px = x + Math.cos(a * dir) * rr;
    const py = y + Math.sin(a * dir) * rr;
    if (a === 0) g.moveTo(px, py);
    else g.lineTo(px, py);
  }
  g.stroke();
}

function peony(g: G, x: number, y: number, r: number, petal: string, heart: string): void {
  for (let ring = 0; ring < 2; ring++)
    for (let k = 0; k < 8; k++) {
      const a = (k / 8) * Math.PI * 2 + ring * 0.4;
      const d = r * (ring ? 0.35 : 0.7);
      g.fillStyle = ring ? heart : petal;
      g.beginPath();
      g.arc(x + Math.cos(a) * d, y + Math.sin(a) * d, r * (ring ? 0.3 : 0.42), 0, Math.PI * 2);
      g.fill();
    }
  g.fillStyle = "#e3b93f";
  g.beginPath();
  g.arc(x, y, r * 0.2, 0, Math.PI * 2);
  g.fill();
}

/** A gilded 獅子 striding to the right, for the frieze and the door panels. */
function lion(g: G, x: number, y: number, s: number, gold: string, line: string): void {
  const blob = (cx: number, cy: number, rx: number, ry: number, rot = 0) => {
    g.beginPath();
    g.ellipse(x + cx * s, y + cy * s, rx * s, ry * s, rot, 0, Math.PI * 2);
    g.fill();
  };
  g.fillStyle = gold;
  g.strokeStyle = gold;
  g.lineCap = "round";
  // haunch, barrel and chest, with the back arched
  blob(-0.55, 0.0, 0.48, 0.4);
  blob(0.05, -0.02, 0.72, 0.3);
  blob(0.62, -0.14, 0.4, 0.44);
  // four legs in stride
  g.lineWidth = 0.2 * s;
  for (const [x0, y0, x1, y1] of [[-0.72, 0.2, -1.02, 0.86], [-0.42, 0.22, -0.26, 0.9], [0.5, 0.15, 0.36, 0.9], [0.78, 0.05, 1.18, 0.74]] as const) {
    g.beginPath();
    g.moveTo(x + x0 * s, y + y0 * s);
    g.lineTo(x + x1 * s, y + y1 * s);
    g.stroke();
    blob(x1 + 0.08, y1 + 0.02, 0.15, 0.09);
  }
  // the tail: a plume of flame standing over the back
  g.lineWidth = 0.17 * s;
  g.beginPath();
  g.moveTo(x - 0.92 * s, y - 0.12 * s);
  g.quadraticCurveTo(x - 1.5 * s, y - 0.4 * s, x - 1.2 * s, y - 0.95 * s);
  g.stroke();
  blob(-1.22, -1.0, 0.22, 0.2);
  blob(-1.0, -1.16, 0.17, 0.16);
  blob(-1.46, -0.76, 0.18, 0.16);
  // mane and head, the jaw open
  for (let k = 0; k < 9; k++) blob(0.92 + Math.cos(k * 0.7 + 1.2) * 0.42, -0.52 + Math.sin(k * 0.7 + 1.2) * 0.42, 0.2, 0.2);
  blob(1.02, -0.52, 0.4, 0.38);
  blob(1.4, -0.5, 0.2, 0.13, -0.15);
  blob(1.34, -0.26, 0.17, 0.09, 0.3);
  // drawn detail: curls in the mane and tail, eye, brow and the swirl on each flank
  g.strokeStyle = line;
  g.fillStyle = line;
  g.lineWidth = Math.max(1, s * 0.04);
  const curl = (cx: number, cy: number, r: number, a0: number) => {
    g.beginPath();
    g.arc(x + cx * s, y + cy * s, r * s, a0, a0 + 4.4);
    g.stroke();
  };
  for (let k = 0; k < 9; k += 2) curl(0.92 + Math.cos(k * 0.7 + 1.2) * 0.42, -0.52 + Math.sin(k * 0.7 + 1.2) * 0.42, 0.1, k);
  curl(-1.22, -1.0, 0.11, 1);
  curl(-1.46, -0.76, 0.09, 3);
  curl(-0.55, 0.0, 0.2, 2.2);
  curl(0.6, -0.1, 0.17, 5);
  g.beginPath();
  g.arc(x + 1.14 * s, y - 0.62 * s, s * 0.055, 0, Math.PI * 2);
  g.fill();
  g.beginPath();
  g.moveTo(x + 1.0 * s, y - 0.76 * s);
  g.lineTo(x + 1.28 * s, y - 0.7 * s);
  g.moveTo(x + 1.2 * s, y - 0.37 * s);
  g.lineTo(x + 1.52 * s, y - 0.38 * s);
  g.stroke();
}

/** 向拝透欄間: lions among peonies and scrolling leaves, gilt on dark green. */
export const friezeTex = () =>
  canvasTexture(1024, 128, (g, w, h) => {
    const rand = rng(71);
    g.fillStyle = "#10261d";
    g.fillRect(0, 0, w, h);
    g.lineWidth = 5;
    for (let i = 0; i < 70; i++) {
      g.strokeStyle = i % 4 ? "#2f8a55" : "#d9b24a";
      scroll(g, rand() * w, rand() * h, 10 + rand() * 14, 1.2, i % 2 ? 1 : -1);
    }
    for (let i = 0; i < 5; i++) {
      const x = (i + 0.5) * (w / 5);
      if (i % 2 === 0) lion(g, x - 10, h * 0.58, 30, "#e0b744", "#6d5312");
      else peony(g, x, h / 2, 36, "#c7402c", "#f0c9c0");
    }
    g.strokeStyle = "#d9b24a";
    g.lineWidth = 8;
    g.strokeRect(0, 0, w, h);
  }, false);

/** The white panel over the door: green scrollwork about a red peony. */
export const doorRanmaTex = () =>
  canvasTexture(1024, 128, (g, w, h) => {
    const rand = rng(81);
    g.fillStyle = "#ece6d6";
    g.fillRect(0, 0, w, h);
    g.lineWidth = 6;
    // 唐草: a vine waving along the panel, thick with tendrils
    g.strokeStyle = "#1c3f33";
    g.beginPath();
    for (let px = 16; px <= w - 16; px += 8) g.lineTo(px, h / 2 + Math.sin(px / 46) * h * 0.24);
    g.stroke();
    for (let i = 0; i < 64; i++) {
      const px = 28 + ((i + rand() * 0.6) / 64) * (w - 56);
      g.strokeStyle = i % 4 ? "#2c6b4a" : "#1c3f33";
      scroll(g, px, h / 2 + Math.sin(px / 46) * h * 0.24 + (i % 2 ? -1 : 1) * (14 + rand() * 12), 13 + rand() * 9, 1.3, i % 2 ? 1 : -1);
    }
    peony(g, w / 2, h / 2, 46, "#c7402c", "#f0c9c0");
    g.strokeStyle = "#7c1b13";
    g.lineWidth = 10;
    g.strokeRect(0, 0, w, h);
  }, false);

/** The white panel either side of the door, each with one gilded lion facing the entrance. */
export const lionPanelTex = () =>
  canvasTexture(512, 256, (g, w, h) => {
    g.fillStyle = "#ece6d6";
    g.fillRect(0, 0, w, h);
    lion(g, w * 0.46, h * 0.56, 92, "#d9ad3a", "#6d5312");
    g.strokeStyle = "#7c1b13";
    g.lineWidth = 12;
    g.strokeRect(0, 0, w, h);
  }, false);

/** 琉球石灰岩 that has stood in the weather: coursed blocks with dark runs under the joints. */
export const weatheredStoneTex = (seed: number) =>
  canvasTexture(512, 512, (g, w, h) => {
    const rand = rng(seed);
    const rows = 6;
    const rh = h / rows;
    for (let r = 0; r < rows; r++) {
      let x = -rand() * 100;
      while (x < w) {
        const bw = 70 + rand() * 110;
        const v = 190 + (rand() - 0.5) * 26;
        g.fillStyle = `rgb(${v + 4},${v + 2},${v - 10})`;
        g.fillRect(x, r * rh, bw, rh);
        g.strokeStyle = "rgba(50,46,38,0.6)";
        g.lineWidth = 2;
        g.strokeRect(x + 1, r * rh + 1, bw - 1, rh - 1);
        x += bw;
      }
    }
    for (let i = 0; i < 90; i++) {
      const x = rand() * w, y = rand() * h, len = 40 + rand() * 150;
      const grad = g.createLinearGradient(0, y, 0, y + len);
      grad.addColorStop(0, `rgba(40,42,36,${0.12 + rand() * 0.25})`);
      grad.addColorStop(1, "rgba(40,42,36,0)");
      g.fillStyle = grad;
      g.fillRect(x, y, 6 + rand() * 22, len);
    }
    speckle(g, w, h, 12000, 0.12, rand);
  });
