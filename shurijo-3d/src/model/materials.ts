import * as THREE from "three";
import * as T from "./textures";

function std(name: string, color: number, roughness: number, metalness = 0, map: THREE.Texture | null = null, side: THREE.Side = THREE.FrontSide) {
  const m = new THREE.MeshStandardMaterial({ color: map ? 0xffffff : color, roughness, metalness, map, side });
  m.name = name;
  return m;
}

function bays(prefix: string, p: T.Palette, seed: number, fallback: number) {
  const mk = (kind: T.BayKind, i: number) => std(`${prefix}-${kind}`, kind === "door" ? 0x2a1410 : fallback, 0.62, 0, T.bayTex(kind, p, seed + i));
  return { plain: mk("plain", 0), grid: mk("grid", 1), bars: mk("bars", 2), band: mk("band", 3), door: mk("door", 4) };
}

export function makeMaterials() {
  const D = THREE.DoubleSide;
  return {
    // 久志間切弁柄: the Reiwa reconstruction's natural pigment, deeper and calmer than the 1992 red
    lacquer: std("lacquer", 0x96241a, 0.5),
    lacquerDark: std("lacquer-dark", 0x5c150e, 0.6),
    tympanum: std("tympanum", 0x6f1810, 0.6),
    gold: std("gold", 0xd9b24a, 0.32, 0.85),
    roofTile: std("roof-tile", 0xa8482d, 0.82, 0, T.tileTex(), D),
    roofCap: std("roof-cap", 0xb04a2c, 0.8),
    soffit: std("soffit", 0x7a1d14, 0.7, 0, T.rafterTex(), D),
    plaster: std("plaster", 0xece5d6, 0.9),
    stone: std("limestone", 0xcbc3ae, 0.95, 0, T.stoneTex(21, 204)),
    paving: std("paving", 0xb9b2a0, 0.97, 0, T.stoneTex(22, 186)),
    // 細粒砂岩 (ニービヌフニ) for the dragon pillars
    sandstone: std("sandstone", 0x9c987f, 0.92, 0, T.scaleTex("#a09c84", "#77735f")),
    sandstonePlain: std("sandstone-plain", 0xa09c84, 0.92),
    dark: std("interior", 0x140c0a, 1),
    redTile: std("red-sen", 0x964630, 0.9, 0, T.redTileTex()),
    dragonColumn: std("gold-dragon-column", 0x9a2318, 0.45, 0.15, T.dragonColumnTex()),
    ranma: std("ranma", 0x6b5a2a, 0.45, 0.4, T.ranmaTex(), D),
    // The installed heads have a pale ochre glaze, the lions a deeper amber-brown.
    glazeSkin: std("glaze-ochre", 0xaa9058, 0.35, 0.1),
    glazeAmber: std("glaze-amber", 0x80462a, 0.31, 0.1),
    glazeGreen: std("glaze-green", 0x2f6f5b, 0.35, 0.1),
    glazeWhite: std("glaze-white", 0xefe9da, 0.35),
    glazeBlack: std("glaze-black", 0x15120f, 0.3),
    glazeRed: std("glaze-red", 0xb5321f, 0.4),
    cloudBlue: std("cloud-blue", 0x2f5f9e, 0.5),
    cloudGreen: std("cloud-green", 0x3f8a5a, 0.5),
    wood: std("wood", 0x7a5a3d, 0.85),
    plank: std("lacquer-plank", 0x96241a, 0.55, 0, T.plankTex(T.RED, 301)),
    shoji: std("shoji", 0xefeadc, 0.9, 0, T.shojiTex()),
    door: std("door", 0x5a1610, 0.5, 0, T.doorTex()),
    frieze: std("frieze", 0x2a4a34, 0.5, 0.2, T.friezeTex(), D),
    doorRanma: std("door-ranma", 0xd9d2c0, 0.7, 0, T.doorRanmaTex()),
    lionPanel: std("lion-panel", 0xe0d6bd, 0.6, 0.1, T.lionPanelTex()),
    // 胡粉 white of the gable and the cloud brackets
    gofun: std("gofun", 0xf2eee2, 0.85),
    navy: std("navy", 0x141a2c, 0.6),
    teal: std("glaze-teal", 0x1f7a72, 0.35, 0.1),
    ochre: std("ochre", 0xd9a441, 0.6),
    weathered: std("limestone-weathered", 0xb9b5a6, 0.96, 0, T.weatheredStoneTex(23)),
    whiteStone: std("limestone-new", 0xe3ddcc, 0.93),
    // 細粒砂岩 of the 高欄 and 持送り石
    railStone: std("sandstone-rail", 0x595a50, 0.93),
    dragonStone: std("sandstone-dragon", 0x62645a, 0.9, 0, T.scaleTex("#66685d", "#3f413a")),
    dragonStonePlain: std("sandstone-dragon-plain", 0x62645a, 0.9),
    glazeScale: std("glaze-scales", 0x9c8156, 0.4, 0.1, T.scaleTex("#9c8156", "#705b3b")),
    glazeBlue: std("glaze-blue", 0x2b5ea8, 0.3),
    red: bays("red", T.RED, 100, 0x96241a),
    plainWood: bays("wood", T.WOOD, 200, 0x7a5a3d),
  };
}

export type Mats = ReturnType<typeof makeMaterials>;
export type BayMats = Mats["red"];

/** The 御庭 pavement is one untiled texture sized to the courtyard. */
export function senMaterial(ns: number, ew: number, period: number, red: number) {
  return std("una-sen", 0xbf8a6c, 0.92, 0, T.senTex(ns, ew, period, red));
}
