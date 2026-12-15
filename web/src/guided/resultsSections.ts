/**
 * The words and the remembered folds of the Results card's sections. Pure apart from the two storage calls,
 * which fail quietly (a private window, blocked site data): a fold is a per-viewer convenience, never state the
 * card depends on.
 *
 * Import rule: no React, no store, no DOM beyond `localStorage`.
 */
import { SMOOTH } from "../panels/fieldsModel";

/** The sections that fold, and whether each starts open: the look first, the finer controls folded away. */
export const SECTION_DEFAULTS = {
  display: true,
  colour: false,
  analyse: false,
  compare: false,
} as const;

export type SectionId = keyof typeof SECTION_DEFAULTS;

const KEY = "stokes.results.sections";

/** The folds a viewer left, over the defaults; the defaults when nothing is stored or storage is unavailable. */
export function readFolds(): Record<SectionId, boolean> {
  const out: Record<SectionId, boolean> = { ...SECTION_DEFAULTS };
  try {
    const raw = window.localStorage.getItem(KEY);
    const stored: unknown = raw === null ? null : JSON.parse(raw);
    if (stored !== null && typeof stored === "object") {
      for (const id of Object.keys(SECTION_DEFAULTS) as SectionId[]) {
        const value = (stored as Record<string, unknown>)[id];
        if (typeof value === "boolean") out[id] = value;
      }
    }
  } catch {
    /* storage unavailable or not JSON: the defaults stand */
  }
  return out;
}

/** Remember the folds; nothing happens when storage is unavailable. */
export function writeFolds(folds: Record<SectionId, boolean>): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(folds));
  } catch {
    /* a fold that is not remembered is still applied */
  }
}

/** The one line a folded Colour scale shows: "Auto · Viridis · Smooth", "Manual · Jet, reversed · 8 bands · lines". */
export function colourSummary(range: string, mapLabel: string, reversed: boolean, bands: number, lines: boolean): string {
  const parts = [range, reversed ? `${mapLabel}, reversed` : mapLabel, bands === SMOOTH ? "Smooth" : `${bands} bands`];
  if (lines) parts.push("lines");
  return parts.join(" · ");
}
