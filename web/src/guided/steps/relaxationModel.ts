/**
 * The relaxation boxes of the Run card as a model: `solve.relaxation` read, the words on each box, and what a typed
 * factor means. The factors and the engine's own values are the server's.
 *
 * Import rule: no React, no store, no DOM.
 */
export interface Factor {
  name: string;
  label: string;
  /** The user's factor, or null for the engine's own. */
  value: number | null;
  /** The engine's own, as the empty box shows it. */
  placeholder: string;
}

const LABELS: Record<string, string> = { relax_pressure: "Pressure", relax_velocity: "Velocity", relax_turbulence: "Turbulence", relax_energy: "Energy" };

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** The factors this set-up reads, in the server's order; a name without a label here is left to Full mode. */
export function readFactors(raw: unknown): Factor[] {
  const list = (raw as { factors?: unknown } | null)?.factors;
  if (!Array.isArray(list)) return [];
  const out: Factor[] = [];
  for (const f of list as { name?: unknown; default?: unknown; value?: unknown }[]) {
    const name = typeof f?.name === "string" ? f.name : "";
    const own = num(f?.default);
    if (LABELS[name] === undefined || own === null) continue;
    out.push({ name, label: LABELS[name], value: num(f.value), placeholder: own === 1 ? "1 (none)" : String(own) });
  }
  return out;
}

/** The folded line: "Solver's own", or the factors the user has set. */
export function relaxationSummary(factors: readonly Factor[]): string {
  const set = factors.filter((f) => f.value !== null);
  return set.length === 0 ? "Solver's own" : set.map((f) => `${f.label} ${f.value}`).join(" · ");
}

/** A typed factor: empty is the engine's own (null), else a number above 0 and at most 1. */
export function factorInput(text: string): { value: number | null } | { error: string } {
  const t = text.trim().replace(",", ".");
  if (t === "") return { value: null };
  const v = Number(t);
  return Number.isFinite(v) && v > 0 && v <= 1 ? { value: v } : { error: "relaxation is a number above 0 and up to 1, or empty for the solver's own." };
}
