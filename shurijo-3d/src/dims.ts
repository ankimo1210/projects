// Dimensions of the Shuri Castle Seiden and the Una precinct, in metres.
// Model axes: +Z is the front of the Seiden (it faces west), +X is the viewer's
// right when facing the Seiden (south), Y is up, y = 0 is the Una pavement.
//
// Every number carries its provenance:
//   SOURCE   — stated in 沖縄総合事務局「前回復元時の首里城正殿等の設計（概要）」(2020)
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

/** DRAWING plan positions on the front. */
export const FRONT = {
  /** half-width of the stone stair at the top and at the foot (末広がり) */
  stairTopHalf: 1.98,
  stairFootHalf: 3.9,
  /** 大龍柱 stand this far either side of the axis */
  dragonX: 4.65,
  /** half-width of the 唐破風 roof */
  karahafuHalf: 5.95,
  /** half-width of the 5-bay 庇 including its eaves */
  hisashiHalf: 8.4,
  /** half-length of the 大棟 between the 降棟 */
  ridgeHalf: 9.6,
  /** height of the 台石 under each 大龍柱 */
  dragonBaseH: 1.1,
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
