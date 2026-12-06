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
    g.fillStyle = "#7a2f1f";
    g.fillRect(0, 0, w, h);
    const x0 = w * 0.24;
    const x1 = w * 0.76;
    const grad = g.createLinearGradient(x0, 0, x1, 0);
    grad.addColorStop(0, "#9a3a22");
    grad.addColorStop(0.5, "#b9492a");
    grad.addColorStop(1, "#9a3a22");
    g.fillStyle = grad;
    g.fillRect(x0, 0, x1 - x0, h);
    g.fillStyle = "#e6dfcd";
    g.fillRect(x0 - w * 0.02, 0, w * 0.035, h);
    g.fillRect(x1 - w * 0.015, 0, w * 0.035, h);
    g.fillRect(x0 - w * 0.02, 0, x1 - x0 + w * 0.04, h * 0.13);
    g.fillStyle = "rgba(45,16,10,0.55)";
    g.fillRect(0, h * 0.58, x0 - w * 0.03, 2);
    g.fillRect(x1 + w * 0.03, h * 0.58, w, 2);
    speckle(g, w, h, 260, 0.1, rand);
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
