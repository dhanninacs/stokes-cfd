/**
 * What the Parameters window shows, read from `parameter.table` and `study.inputs`, and the text it sends back.
 * Pure: no React, no store, no DOM.
 */
import type { StudyInput } from "./explore/runEngine";

/** A quantity whose own expression names the parameter. */
export interface ParameterUse {
  node: string;
  label: string;
}

export interface ParameterRow {
  id: string;
  name: string;
  description: string;
  /** The unit a bare number is read in, as the server spells it; "" for a plain number. */
  unit: string;
  /** Its value in that unit; NaN when it could not be worked out. */
  number: number;
  /** "25 mm". */
  display: string;
  /** What it follows ("D / 2"), or "" when it is a number of its own. */
  follows: string;
  error: string;
  usedBy: ParameterUse[];
  changes: "shape" | "mesh" | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** Whether an expression names anything: "D / 2" does, "25 [mm]" and "2 mm" do not. */
export function namesSomething(expression: string): boolean {
  return /[A-Za-z_]\w*/.test(expression.replace(/\[[^\]]*\]/g, "").replace(/(\d|\))\s*[A-Za-zµ°%][\w/^*.µ°-]*/g, "$1").replace(/\d[eE][+-]?\d+/g, ""));
}

export function readParameters(reply: unknown): ParameterRow[] {
  if (!isRecord(reply)) return [];
  return list(reply.parameters).flatMap((p) => {
    if (!isRecord(p) || text(p.name) === "") return [];
    const expression = text(p.expression);
    const display = text(p.display);
    const changes = p.changes === "shape" || p.changes === "mesh" ? p.changes : null;
    return [
      {
        id: text(p.id),
        name: text(p.name),
        description: text(p.description),
        unit: text(p.unit),
        number: Number.parseFloat(display),
        display,
        follows: namesSomething(expression) ? expression : "",
        error: p.status === "failed" ? text(p.error) || "its expression does not work out" : "",
        usedBy: list(p.used_by).flatMap((u) => (isRecord(u) ? [{ node: text(u.node), label: text(u.label) }] : [])),
        changes,
      },
    ];
  });
}

/** What a typed value is sent as: a bare number gets the unit the field shows, anything else goes as it is. */
export function typedValue(typed: string, unit: string): string | number | null {
  const t = typed.trim().replace(/^(-?\d+),(\d+)$/, "$1.$2");
  if (t === "") return null;
  if (!/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(t)) return t;
  return unit === "" ? Number(t) : `${t} [${unit}]`;
}

/** The range and the step of a parameter's slider: half to one and a half times the value it had when it was opened. */
export function sliderRange(value: number, whole: boolean): { min: number; max: number; step: number } | null {
  if (!Number.isFinite(value) || value === 0) return null;
  const size = Math.abs(value);
  if (whole) return { min: Math.max(1, Math.floor(size / 2)), max: Math.max(4, Math.ceil(size * 2)), step: 1 };
  const step = 10 ** Math.floor(Math.log10(size / 50));
  const low = Math.floor((size * 0.5) / step) * step;
  const high = Math.ceil((size * 1.5) / step) * step;
  const tidy = (v: number) => Number(v.toPrecision(6));
  return value > 0 ? { min: tidy(low), max: tidy(high), step: tidy(step) } : { min: tidy(-high), max: tidy(-low), step: tidy(step) };
}

/** The case's own values that are not parameters yet, by group, those that match what is searched. */
export function caseValues(inputs: readonly StudyInput[], groups: ReadonlyArray<readonly [string, string]>, search: string): Array<{ group: string; title: string; items: StudyInput[] }> {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const fits = (i: StudyInput) => words.every((w) => i.label.toLowerCase().includes(w));
  return groups
    .filter(([group]) => group !== "parameter")
    .map(([group, title]) => ({ group, title, items: inputs.filter((i) => i.group === group && fits(i)) }))
    .filter((g) => g.items.length > 0);
}

/** The rows a search keeps: by name, by what they follow, or by what uses them. */
export function matching(rows: readonly ParameterRow[], search: string): ParameterRow[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return rows.filter((r) => {
    const hay = [r.name, r.follows, r.description, ...r.usedBy.map((u) => u.label)].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** "Used by 3", "Not used yet". */
export function usedText(row: ParameterRow): string {
  return row.usedBy.length === 0 ? "Not used yet" : `Used by ${row.usedBy.length}`;
}
