// Dimensions of the Shuri Castle Seiden and the Una precinct, in metres.
// Model axes: +Z is the front of the Seiden (it faces west), +X is the viewer's
// right when facing the Seiden (south), Y is up, y = 0 is the Una pavement.
//
// Every number carries its provenance:
//   SOURCE   — published in the 2020 design overview or the source named at the declaration
//   DERIVED  — computed from SOURCE numbers
//   DRAWING  — scaled off the elevation "正殿の各部名称" in the same document
//              (51.1 px/m, calibrated on the two 桁行 values)
//   ESTIMATE — no dimension found; judged from photographs and general knowledge

const sum = (a: readonly number[]) => a.reduce((s, v) => s + v, 0);

export const SEIDEN = {
  /** SOURCE 桁行 下層 */
  lowerW: 28.749,
  /** SOURCE 桁行 上層 */
  upperW: 24.749,
  /** SOURCE 梁間 上層 */
  upperD: 12.955,
  /** SOURCE 梁間 下層（向拝柱まで） */
  depthToKohai: 21.257,
  /** SOURCE 1階床面積 (m²) */
  floor1Area: 516.86,
  /** SOURCE 正面基壇の高さ 6尺2寸 */
  platformH: 1.879,
  /** SOURCE 大龍柱の高さ 一丈二寸五分 */
  dragonPillarH: 3.106,
} as const;

// SOURCE 沖縄県「焼物ワーキング部会の検討状況」資料3 (2025年9月), pp.3–5.
// https://www.pref.okinawa.jp/_res/projects/default_project/_page_/001/012/866/03yakimono.pdf
// Approximate fired dimensions in metres. Length runs along the ridge.
export const RIDGE_DRAGON = { length: 3.2, width: 0.9, height: 1.6 } as const;
export const KARAHAFU_DRAGON = { length: 2.4, width: 1.0, height: 1.8, bodyLength: 4.9 } as const;
// p.5 gives a nominal metre and a 40 mm difference. Use 1.00 m for 吽形.
// Count: 沖縄県展示パネル「Onigawara tile」 (docs/STATUS.md [S3]).
export const ONIGAWARA = { length: 0.72, width: 0.59, height: 1.0, openHeightDelta: 0.04, count: 4 } as const;

/** DERIVED 下層の梁間: 1階床面積 ÷ 桁行 (7 bays). */
export const LOWER_D = Math.round((SEIDEN.floor1Area / SEIDEN.lowerW) * 1000) / 1000; // 17.978
/** DERIVED distance from the front wall to the 向拝 columns. */
export const KOHAI_PROJ = Math.round((SEIDEN.depthToKohai - LOWER_D) * 1000) / 1000; // 3.279

/** DERIVED 桁行 11 間: the outer aisle is (下層 − 上層) / 2 = 2.0 m; the centre bay is DRAWING. */
export const BAYS_X: readonly number[] = [2.0, 2.6, 2.6, 2.6, 2.6, 3.949, 2.6, 2.6, 2.6, 2.6, 2.0];
/** DERIVED 梁間 7 間: 上層 12.955 m is five equal bays; the two outer bays take the rest. */
export const BAYS_Z: readonly number[] = [2.5115, 2.591, 2.591, 2.591, 2.591, 2.591, 2.5115];

/** DRAWING heights above the Una pavement. */
export const ELEV = {
  /** boundary of 1F and 2F, where the lower 霧除 sits */
  floor2: 5.22,
  lowerEave: 8.16,
  /** top of the lower roof = foot of the upper-tier wall */
  upperBase: 10.9,
  upperEave: 12.17,
  /** top of the 大棟 */
  ridgeTop: 16.97,
  /** top of the 龍頭棟飾 */
  dragonTop: 18.3,
} as const;

/**
 * DRAWING + PHOTO levels of the front wall, above the Una pavement. Read from a
 * photograph of the 1992 building and tied to the drawing's eave height; good
 * to about ±0.2 m.
 */
export const WALL = {
  /** the floor stands two steps above the 基壇 */
  floor: SEIDEN.platformH + 0.36,
  /** 1F 障子窓 and the doors, above a sill */
  win1Bottom: 2.6,
  win1Top: 4.68,
  /** 霧除: the plank apron between the two rows of windows */
  hoodBottom: 4.72,
  hoodTop: 5.88,
  /** 2F 連子窓 run from the top of the hood */
  win2Top: 7.22,
  top: 8.0,
} as const;

/** DRAWING + PHOTO levels of the 向拝 and 唐破風. */
export const KOHAI = {
  columnTop: 6.5,
  /** 透欄間 frieze between the two beams */
  friezeBottom: 7.0,
  friezeTop: 7.4,
  /** foot of the 妻飾 */
  gableBase: 7.65,
  /** underside of the 破風板 at the ends of the 唐破風 */
  roofEnd: 7.6,
  /** tile surface at its crown */
  roofCrown: 10.5,
  /** the front edge: a deep plastered band above the 破風板 */
  vergeBand: 0.82,
  vergeBoard: 0.42,
} as const;

/** DRAWING plan positions on the front. */
export const FRONT = {
  /** half-width of the stone stair at the top and at the foot (末広がり) */
  stairTopHalf: 1.98,
  stairFootHalf: 3.9,
  /** 大龍柱 stand this far either side of the axis */
  dragonX: 4.65,
  /** half-width of the 唐破風 roof (drawing 5.95, photograph 6.6) */
  karahafuHalf: 6.3,
  /** half-width of the 5-bay 庇 including its eaves */
  hisashiHalf: 8.4,
  /** half-length of the 大棟 between the 降棟 (drawing 9.6, photograph 9.0) */
  ridgeHalf: 9.3,
  /** height of the 台石 under each 大龍柱 */
  dragonBaseH: 1.1,
  /** PHOTO half-width of the 基壇, which runs on past the corners of the building */
  platformHalf: 17.0,
} as const;

/**
 * PHOTO the two corridors that join the Seiden's sides (両廊下), 切妻造. Lengths and
 * heights are scaled off the photograph; the depths follow the published 梁間
 * (2 間 and 1 間) at an assumed 2.6 m bay.
 */
export const CORRIDORS = {
  north: { len: 9.0, depth: 5.2 },
  south: { len: 10.1, depth: 3.4 },
  wallH: 5.3,
  roofRise: 1.6,
} as const;

/** 御庭: 東西約40m・南北約44m (沖縄県資料). The real plan is an irregular quadrilateral; modelled as a rectangle. */
export const UNA = { ew: 40, ns: 44 } as const;

/** ESTIMATE the surrounding halls — no published dimensions were found. */
export const HALLS = {
  hokuden: { len: 38, depth: 14, wallH: 4.6 },
  nanden: { len: 19, depth: 12, wallH: 7.0 },
  bansho: { len: 15, depth: 10, wallH: 4.0 },
  houshinmon: { len: 40, depth: 7, wallH: 4.6 },
} as const;

export const checks = {
  baysX: sum(BAYS_X),
  baysZ: sum(BAYS_Z),
  upperFromBaysX: sum(BAYS_X.slice(1, -1)),
  upperFromBaysZ: sum(BAYS_Z.slice(1, -1)),
};
