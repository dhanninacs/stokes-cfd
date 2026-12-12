/**
 * The words the cards print, kept pure so the rules are tested.
 *
 * Import rule: no React, no store, no DOM.
 */

/** A server sentence without the identifier in front of it ("mesh.no_host: the host has..." reads "the host has..."). */
export function plainSentence(text: string): string {
  return text.replace(/^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+:\s*/, "");
}

/**
 * A dynamic viscosity in the prefix it is read in: water is "0.854 mPa·s" and air "18.5 µPa·s", where
 * plain pascal-seconds wrote "0.000854" and "1.85e-5" (Fluid card, 2026-11-25). Three significant figures.
 */
export function viscosityText(pascalSeconds: number): string {
  const a = Math.abs(pascalSeconds);
  const [scale, unit] = a === 0 || a >= 0.1 ? [1, "Pa·s"] : a >= 1e-4 ? [1e3, "mPa·s"] : [1e6, "µPa·s"];
  return `${Number((pascalSeconds * scale).toPrecision(3))} ${unit}`;
}
