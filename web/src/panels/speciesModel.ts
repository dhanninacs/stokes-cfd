/**
 * The species engine's mechanism as the settings page shows it (ADR-0052): `species.mechanism`'s answer read
 * defensively, and the one line under the Mechanism field.
 *
 * Import rule: no React, no store, no DOM.
 */

export interface MechanismSummary {
  label: string;
  species: string[];
  reactions: number;
  /** Kelvin: what the thermo data cover, or null when unknown. */
  temperatureRange: [number, number] | null;
  warnings: string[];
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** `species.mechanism`'s answer as a summary; null for a payload without species. */
export function readMechanism(payload: unknown): MechanismSummary | null {
  if (typeof payload !== "object" || payload === null) return null;
  const p = payload as Record<string, unknown>;
  const species = strings(p.species);
  if (species.length === 0) return null;
  const range = Array.isArray(p.temperature_range) ? p.temperature_range : [];
  const low = Number(range[0]);
  const high = Number(range[1]);
  return {
    label: typeof p.label === "string" ? p.label : "",
    species,
    reactions: typeof p.reactions === "number" ? p.reactions : 0,
    temperatureRange: Number.isFinite(low) && Number.isFinite(high) && high > low ? [low, high] : null,
    warnings: strings(p.warnings),
  };
}

/** "10 species, 29 reactions, thermo 300-3500 K": the line under the Mechanism field. */
export function mechanismLine(summary: MechanismSummary): string {
  const parts = [`${summary.species.length} species`, `${summary.reactions} reactions`];
  if (summary.temperatureRange !== null) parts.push(`thermo ${summary.temperatureRange[0]}-${summary.temperatureRange[1]} K`);
  return parts.join(", ");
}

/** The tooltip: every species name, then any warning the conversion gave. */
export function mechanismTip(summary: MechanismSummary): string {
  const lines = [`Species: ${summary.species.join(" ")}`];
  if (summary.temperatureRange !== null) lines.push(`Temperatures (initial, inlets, walls) must lie within ${summary.temperatureRange[0]}-${summary.temperatureRange[1]} K.`);
  for (const warning of summary.warnings) lines.push(`Note: ${warning}`);
  return lines.join("\n");
}
