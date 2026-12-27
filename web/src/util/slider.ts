/**
 * The filled part of a range input: `--at` is where the thumb stands, which panels.css paints the track up to.
 * WebKit draws no progress part of its own. Import rule: types only, so this loads in Node.
 */
import type { CSSProperties } from "react";

/** Style for a range input at `value`; the ends of the thumb's travel are inset by half a thumb, as WebKit draws it. */
export function sliderFill(value: number, min: number, max: number): CSSProperties {
  const span = max - min;
  const t = span > 0 && Number.isFinite(value) ? Math.min(1, Math.max(0, (value - min) / span)) : 0;
  // 14 px thumb: its centre runs from 7 px to 100% - 7 px.
  return { "--at": `calc(${(t * 100).toFixed(2)}% + ${(7 - 14 * t).toFixed(2)}px)` } as CSSProperties;
}
