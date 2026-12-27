/** Types of `side_by_side.js`, for the front end that bundles it (`web/src/compare/`). */
export interface FlatSide {
  /** u, v per point, metres on the plane. */
  points: Float32Array;
  triangles: Uint32Array;
  edges: Uint32Array;
  /** One value per point, or null for a mesh. */
  values: Float32Array | null;
  /** One region per triangle, or null for a single region. */
  regions: Uint8Array | null;
  /** Each region's colour, 0 to 255; the look's when left out. */
  fills?: number[][];
}
export interface FlatView {
  u: number;
  v: number;
  /** Metres across the picture. */
  wide: number;
}
export interface Probe {
  u: number;
  v: number;
  values: (number | null)[];
}
export interface Look {
  /** 256 RGBA texels, low to high. */
  table: Uint8Array;
  low: number;
  high: number;
  field: boolean;
  lines: boolean;
  fills: number[][];
  none: number[];
  ink: number[];
}
export interface Pair {
  set(i: 0 | 1, side: FlatSide | null): void;
  look(change: Partial<Look>): void;
  fit(): void;
  zoom(f: number): void;
  view(): FlatView;
  destroy(): void;
}
export function boxOf(side: FlatSide | null): [number, number, number, number] | null;
export function finder(side: FlatSide): (u: number, v: number) => { triangle: number; weights: number[] } | null;
export function valueAt(side: FlatSide | null, find: ReturnType<typeof finder>, u: number, v: number): number | null;
export function niceLength(most: number): number;
export function createPair(canvases: HTMLCanvasElement[], on?: { changed?: (view: FlatView) => void; probed?: (at: Probe | null) => void }): Pair;
