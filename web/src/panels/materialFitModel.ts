/**
 * Fitting measured points to a material property, without a renderer: what the form sends to
 * `material.compare_fits` and `material.fit_data`, and how their replies are worded and plotted. The server
 * does every conversion and every fit.
 */
import type { Evaluated, EvaluatedProperty, Sweep } from "./materialEditorModel";

export type FitSweep = Extract<Sweep, "temperature" | "strain_rate">;

/** One form `material.compare_fits` tried. */
export interface FittedForm {
  method: string;
  label: string;
  degree: number;
  max_rel_err: number;
  rms_rel_err: number;
  cross_rel_err: number | null;
  note: string;
  chosen: boolean;
  curve: { x: number[]; values: number[] };
}

export interface Compared {
  property: string;
  sweep: FitSweep;
  points: number;
  within_tolerance: boolean;
  advice: string | null;
  data: { x: number[]; values: number[] };
  x_unit: string;
  unit: string;
  fits: FittedForm[];
  refused: { method: string; label: string; degree: number; reason: string }[];
}

/** The points a property was fitted to, as its node keeps them (SI). */
export interface StoredPoints {
  x: number[];
  values: number[];
  sweep: FitSweep;
  source: string;
}

export const FITTED: ReadonlySet<string> = new Set(["density", "viscosity", "specific_heat", "thermal_conductivity"]);

/** What x can be for a property: a flow curve exists for a viscosity only. */
export function fitSweeps(property: string): FitSweep[] {
  return property === "viscosity" ? ["temperature", "strain_rate"] : ["temperature"];
}

/** Units the values may be typed in beyond the property's own: a data sheet's cSt, a rheometer's stress. */
export function extraUnits(property: string, sweep: FitSweep): string[] {
  if (property !== "viscosity") return [];
  return sweep === "strain_rate" ? ["Pa", "mm**2/s"] : ["mm**2/s"];
}

/** The unit a data sheet gives a property in, where the project's own would be read wrong: mPa·s for a viscosity. */
export function sheetUnit(property: string, own: string): string {
  return property === "viscosity" ? "mPa*s" : own;
}

const NUMBER = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

function numberOf(text: string): number | null {
  const plain = text.trim().replace(/^([-+]?\d+),(\d+([eE][-+]?\d+)?)$/, "$1.$2");
  return NUMBER.test(plain) ? Number(plain) : null;
}

/** The points as the commands take them, or what to put right first. Empty rows are left out. */
export function pointsCall(
  property: string,
  sweep: FitSweep,
  rows: readonly (readonly [string, string])[],
  units: readonly [string, string],
): { params: Record<string, unknown> } | { error: string } {
  const filled = rows.filter(([x, y]) => x.trim() !== "" || y.trim() !== "");
  if (filled.length === 0) return { error: "" };
  const numbers = filled.map(([x, y]) => [numberOf(x), numberOf(y)] as const);
  const wrong = numbers.findIndex(([x, y]) => x === null || y === null);
  if (wrong >= 0) return { error: `Row ${wrong + 1} needs two numbers.` };
  return {
    params: { property, sweep, x: numbers.map(([x]) => x), values: numbers.map(([, y]) => y), units: { x: units[0], values: units[1] } },
  };
}

export function isStoredPoints(value: unknown): value is StoredPoints {
  if (typeof value !== "object" || value === null) return false;
  const held = value as Partial<StoredPoints>;
  return Array.isArray(held.x) && Array.isArray(held.values) && (held.sweep === "temperature" || held.sweep === "strain_rate");
}

/** "Polynomial, degree 2"; a law with no degree reads as itself. */
export function formName(form: { label: string; degree: number }): string {
  return form.degree > 0 ? `${form.label}, degree ${form.degree}` : form.label;
}

export function percent(value: number): string {
  if (value < 0.0005) return "< 0.1 %";
  const shown = value * 100;
  return `${shown < 10 ? shown.toFixed(1) : shown.toFixed(0)} %`;
}

/** The forms worth choosing between, best first: the chosen one leads, then by the error on unseen points. */
export function ranked(fits: readonly FittedForm[]): FittedForm[] {
  const error = (f: FittedForm) => f.cross_rel_err ?? Number.POSITIVE_INFINITY;
  return [...fits].sort((a, b) => Number(b.chosen) - Number(a.chosen) || error(a) - error(b));
}

/** A form and the points in the shape the plot draws. */
export function previewOf(found: Compared, form: FittedForm): Evaluated {
  const entry: EvaluatedProperty = {
    unit: found.unit,
    display_unit: found.unit,
    method_id: form.method,
    method: form.curve.values,
    library: null,
    data: { x: found.data.x, values: found.data.values, max_rel_err: form.max_rel_err, rms_rel_err: form.rms_rel_err },
  };
  return { x: form.curve.x, x_unit: found.x_unit, sweep: found.sweep, properties: { [found.property]: entry } };
}

type Column = (number | null)[];

/**
 * The curve's columns with the measured points in their own: one x for all, as the chart needs, in increasing
 * order. Repeats at one x take a row each. A line has a gap at a point's row, which the chart spans.
 */
export function withPoints(x: readonly number[], columns: readonly Column[], points: { x: readonly number[]; values: readonly number[] } | null | undefined): { x: number[]; columns: Column[]; measured: Column | null } {
  if (points == null || points.x.length === 0) return { x: [...x], columns: columns.map((c) => [...c]), measured: null };
  const rows = [
    ...x.map((at, i) => ({ at, held: columns.map((c) => c[i] ?? null), measured: null as number | null })),
    ...points.x.map((at, i) => ({ at, held: columns.map(() => null as number | null), measured: points.values[i] ?? null })),
  ].sort((a, b) => a.at - b.at);
  return { x: rows.map((r) => r.at), columns: columns.map((_, c) => rows.map((r) => r.held[c])), measured: rows.map((r) => r.measured) };
}
