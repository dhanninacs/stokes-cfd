/**
 * Where the on-screen colour legend sits and which way its bar runs: a per-viewer convenience, kept in
 * `localStorage` and wrapped so a private window or blocked site data leaves the defaults (the legend still
 * draws). The export's legend has its own placement (`legendModel`'s `placement`); this is the screen's.
 *
 * Import rule: no React, no store; the DOM only for `localStorage`.
 */

export type LegendOrient = "vertical" | "horizontal";

export interface LegendSpot {
  /** Top-left corner in window pixels, or null for the default place (the top left of the viewport). */
  pos: { x: number; y: number } | null;
  orient: LegendOrient;
  hidden: boolean;
}

export const DEFAULT_SPOT: LegendSpot = { pos: null, orient: "vertical", hidden: false };

/** How close to a window edge a dropped legend snaps flush to the margin, and that margin. */
export const SNAP = 24;
export const MARGIN = 12;

const KEY = "stokes.legend.spot";

export function readSpot(): LegendSpot {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw === null) return DEFAULT_SPOT;
    const v = JSON.parse(raw) as Partial<Record<keyof LegendSpot, unknown>>;
    const p = v.pos as { x?: unknown; y?: unknown } | null | undefined;
    const pos = p !== null && p !== undefined && typeof p.x === "number" && typeof p.y === "number" && Number.isFinite(p.x) && Number.isFinite(p.y) ? { x: p.x, y: p.y } : null;
    return { pos, orient: v.orient === "horizontal" ? "horizontal" : "vertical", hidden: v.hidden === true };
  } catch {
    return DEFAULT_SPOT;
  }
}

export function writeSpot(spot: LegendSpot): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(spot));
  } catch {
    /* not remembered; still applied */
  }
}

/**
 * A legend's top-left corner kept inside the window (`margin` from each edge), and snapped flush to that margin
 * when it was dropped within `SNAP` of an edge: the corners and edges a user aims for are easy to hit.
 */
export function placeLegend(x: number, y: number, size: { w: number; h: number }, win: { w: number; h: number }, snap = true): { x: number; y: number } {
  const maxX = Math.max(MARGIN, win.w - size.w - MARGIN);
  const maxY = Math.max(MARGIN, win.h - size.h - MARGIN);
  let nx = Math.min(Math.max(x, MARGIN), maxX);
  let ny = Math.min(Math.max(y, MARGIN), maxY);
  if (snap) {
    if (nx - MARGIN < SNAP) nx = MARGIN;
    else if (maxX - nx < SNAP) nx = maxX;
    if (ny - MARGIN < SNAP) ny = MARGIN;
    else if (maxY - ny < SNAP) ny = maxY;
  }
  return { x: Math.round(nx), y: Math.round(ny) };
}
