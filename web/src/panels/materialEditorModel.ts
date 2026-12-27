/**
 * The material editor's rules, without a renderer: what each method's form asks for, how a draft
 * becomes one `material.set_method`, and how a spreadsheet's cells become a table.
 *
 * The server owns the physics: the methods and their parameters come from `material.methods`, every
 * plotted value from `material.evaluate`. A number is sent in the unit its field shows, as quantity text;
 * a table is sent with the units it was typed in (`units`) and the server converts it.
 */
import type { NodeSummary } from "../api/types";
import { isQuantity } from "../api/types";

/** One parameter of a method, as `material.methods` lists it. */
export interface MethodParam {
  name: string;
  kind: string;
  dimension: string | null;
  required: boolean;
  doc: string;
}

/** One entry of `material.methods`. */
export interface MaterialMethod {
  id: string;
  label: string;
  property: string;
  params: MethodParam[];
  independent: string;
  pressure_dependent: boolean;
  needs_molar_mass: boolean;
  note: string;
  available: boolean;
}

/** One finding of `material.check`. */
export interface MaterialFinding {
  code: string;
  severity: "error" | "warning" | "info";
  property: string | null;
  message: string;
  suggestion: string | null;
  fix: { label: string; command?: string; params?: Record<string, unknown>; property?: string } | null;
}

/** One property of a `material.evaluate` reply. */
export interface EvaluatedProperty {
  unit: string;
  display_unit: string;
  method_id: string;
  method: (number | null)[] | (number | null)[][] | null;
  library: (number | null)[] | null;
  display?: string;
  /** The measured points the property was fitted to, and how far its present method is from them. */
  data?: { x: number[]; values: number[]; source?: string; max_rel_err?: number; rms_rel_err?: number } | null;
}

export interface Evaluated {
  x: number[];
  x_unit: string;
  sweep: Sweep;
  properties: Record<string, EvaluatedProperty>;
}

export type Sweep = "temperature" | "pressure" | "strain_rate";

export const PROPERTY_LABELS: Readonly<Record<string, string>> = {
  density: "Density",
  viscosity: "Viscosity",
  specific_heat: "Specific heat",
  thermal_conductivity: "Conductivity",
  molar_mass: "Molar mass",
  formation_enthalpy: "Formation enthalpy",
};

/** The parameter names of the form, in words; a name without a row reads as itself. */
const PARAM_LABELS: Readonly<Record<string, string>> = {
  value: "Value",
  reference_temperature: "Reference temperature",
  expansion_coefficient: "Expansion coefficient",
  exponent: "Exponent n",
  consistency: "Consistency k (Pa·sⁿ)",
  viscosity_min: "Lowest viscosity",
  viscosity_max: "Highest viscosity",
  viscosity_infinite: "Viscosity at high shear",
  time_constant: "Time constant",
  transition_exponent: "Transition exponent a",
  yield_stress: "Yield stress",
  valid_min: "Valid from",
  valid_max: "Valid to",
  well_depth_temperature: "Well depth / k_B",
};

/** `value` means something else in each law that starts from a fluid at rest. */
const REST_LAWS: ReadonlySet<string> = new Set(["carreau", "cross", "herschel_bulkley"]);

export function paramLabel(name: string, method: string): string {
  if (name === "value" && REST_LAWS.has(method)) return "Viscosity at rest";
  if (name === "consistency" && method === "casson") return "Plastic viscosity (Pa·s)";
  const words = PARAM_LABELS[name];
  if (words !== undefined) return words;
  const plain = name.replaceAll("_", " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

/** The two arrays a table method pairs, drawn as one table rather than two lists. */
export const TABLE_PARAMS: ReadonlySet<string> = new Set(["table_temperatures", "table_values"]);

export function isTable(method: MaterialMethod): boolean {
  return method.params.some((p) => p.name === "table_values");
}

/** What a plot of the method can run along, the one it depends on first. */
export function sweepsOf(method: MaterialMethod | undefined): Sweep[] {
  if (method === undefined) return ["temperature"];
  if (method.independent === "strain_rate") return ["strain_rate"];
  return method.pressure_dependent ? ["temperature", "pressure"] : ["temperature"];
}

const NUMBER = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

/** One cell as a number: a decimal comma is read as a point when the cells are not split by commas. */
function cell(text: string, commaSplits: boolean): number | null {
  const plain = commaSplits ? text.trim() : text.trim().replace(/^([-+]?\d+),(\d+([eE][-+]?\d+)?)$/, "$1.$2");
  return NUMBER.test(plain) ? Number(plain) : null;
}

/**
 * Cells copied from a spreadsheet, or lines of a text file, as rows of two numbers.
 *
 * A tab splits first (what a spreadsheet copies), then a semicolon, then a comma, then spaces. The first
 * line may be a heading; any other line that is not two numbers is counted in `skipped`, so the form can say
 * that something was left out rather than lose it.
 */
export function parseTable(text: string): { rows: [number, number][]; skipped: number } {
  const lines = text.split(/\r?\n/).filter((line) => line.trim() !== "");
  const separator = lines.some((l) => l.includes("\t")) ? /\t/ : lines.some((l) => l.includes(";")) ? /;/ : lines.some((l) => /,\s|\d,\d+[.,]/.test(l) || /^[^,\s]+,[^,\s]+$/.test(l.trim())) ? /,/ : /\s+/;
  const rows: [number, number][] = [];
  let skipped = 0;
  lines.forEach((line, index) => {
    const cells = line.trim().split(separator);
    const x = cell(cells[0] ?? "", separator.source === ",");
    const y = cell(cells[1] ?? "", separator.source === ",");
    if (x !== null && y !== null) rows.push([x, y]);
    else if (index > 0) skipped += 1;
  });
  return { rows, skipped };
}

/** A list of numbers the way people type or paste one; null when something in it is not a number. */
export function parseNumbers(text: string): number[] | null {
  const tokens = text.trim().split(/[\s,;]+/).filter((t) => t !== "");
  if (tokens.some((t) => !NUMBER.test(t))) return null;
  return tokens.map(Number);
}

/** What the form holds for one method until Apply sends it. */
export interface Draft {
  method: string;
  /** Scalar and list parameters as typed, by name. */
  texts: Record<string, string>;
  /** The unit each scalar's bare number is in, by name. */
  units: Record<string, string>;
  /** The table's cells as typed. */
  table: [string, string][];
  /** The units the table is typed in. */
  tableUnits: [string, string];
}

function splitDisplay(display: string): [string, string] {
  const match = /^(\S+)\s+(.+)$/.exec(display.trim());
  return match ? [match[1], match[2]] : [display.trim(), ""];
}

/** A stored number as the form shows it, every digit of it: a fit's coefficients must survive the form. */
export function numberText(value: number): string {
  return String(value);
}

function listOf(value: unknown): number[] {
  return Array.isArray(value) ? value.filter((v): v is number => typeof v === "number") : [];
}

/**
 * The form for `method` filled from what the property node holds. A parameter the node has never had a
 * value for (zero) is left empty, except on the method in use, where zero is the answer.
 */
export function draftOf(node: NodeSummary, method: MaterialMethod, unitOf: (dimension: string) => string, siOf: (dimension: string) => string): Draft {
  const current = node.params.method === method.id;
  const texts: Record<string, string> = {};
  const units: Record<string, string> = {};
  for (const param of [...method.params, ...RANGE]) {
    if (TABLE_PARAMS.has(param.name)) continue;
    const held = node.params[param.name];
    if (param.kind === "array") {
      texts[param.name] = current ? listOf(held).map(numberText).join(", ") : "";
      units[param.name] = param.dimension === null ? "" : siOf(param.dimension);
      continue;
    }
    const unit = param.dimension === null ? "" : unitOf(param.dimension);
    units[param.name] = unit;
    const range = param.name === "valid_min" || param.name === "valid_max";
    if (isQuantity(held)) {
      const [number, shown] = splitDisplay(node.displays?.[param.name] ?? "");
      // A range belongs to the method it was given for, so another method starts without one.
      const empty = (range && !current) || (held.value === 0 && held.expr == null && (range || !current));
      texts[param.name] = empty ? "" : (held.expr ?? number);
      if (shown !== "" && !empty) units[param.name] = shown;
    } else {
      texts[param.name] = typeof held === "number" && (current || held !== 0) ? numberText(held) : "";
    }
  }
  const x = listOf(node.params.table_temperatures);
  const y = listOf(node.params.table_values);
  const own = method.params.find((p) => p.name === "table_values");
  return {
    method: method.id,
    texts,
    units,
    table: current && isTable(method) ? x.map((t, i) => [numberText(t), numberText(y[i] ?? 0)]) : [],
    tableUnits: ["K", own?.dimension == null ? "" : siOf(own.dimension)],
  };
}

/** The validity range every method has, shown under its own parameters. */
export const RANGE: readonly MethodParam[] = [
  { name: "valid_min", kind: "quantity", dimension: "temperature", required: false, doc: "The lowest temperature the method is trusted at; empty for no limit." },
  { name: "valid_max", kind: "quantity", dimension: "temperature", required: false, doc: "The highest temperature the method is trusted at; empty for no limit." },
];

/** A bare number in the unit the field shows; anything else (a quantity, an expression) carries its own. */
function quantityOf(text: string, unit: string): string {
  return NUMBER.test(text) && unit !== "" ? `${text} [${unit}]` : text;
}

/**
 * The `material.set_method` parameters of a draft, or the one thing to put right first. An optional
 * parameter left empty is not sent; an emptied validity limit is sent as zero, which is "no limit".
 */
export function methodCall(draft: Draft, method: MaterialMethod): { params: Record<string, unknown> } | { error: string; param: string } {
  const params: Record<string, unknown> = {};
  const extra: Record<string, unknown> = {};
  for (const param of method.params) {
    if (TABLE_PARAMS.has(param.name)) continue;
    const text = (draft.texts[param.name] ?? "").trim();
    const label = paramLabel(param.name, method.id);
    if (text === "") {
      if (param.required) return { error: `Enter ${label.toLowerCase()}.`, param: param.name };
      continue;
    }
    if (param.kind === "array") {
      const numbers = parseNumbers(text);
      if (numbers === null) return { error: `${label}: numbers only, separated by commas.`, param: param.name };
      params[param.name] = numbers;
    } else if (param.kind === "quantity") {
      params[param.name] = quantityOf(text, draft.units[param.name] ?? "");
    } else {
      if (!NUMBER.test(text)) return { error: `${label} is a plain number.`, param: param.name };
      params[param.name] = Number(text);
    }
  }
  if (isTable(method)) {
    const rows = draft.table.filter(([x, y]) => x.trim() !== "" || y.trim() !== "");
    const numbers = rows.map(([x, y]) => [cell(x, false), cell(y, false)]);
    if (rows.length < 2 || numbers.some(([x, y]) => x === null || y === null)) return { error: "The table needs two or more rows of two numbers.", param: "table_values" };
    params.table_temperatures = numbers.map((row) => row[0]);
    params.table_values = numbers.map((row) => row[1]);
    extra.units = { table_temperatures: draft.tableUnits[0], table_values: draft.tableUnits[1] };
  }
  for (const { name } of RANGE) {
    const text = (draft.texts[name] ?? "").trim();
    extra[name] = text === "" ? 0 : quantityOf(text, draft.units[name] ?? "");
  }
  return { params: { property: method.property, method: method.id, params, ...extra } };
}

/** What the coefficients of a form mean, for the field's hint. */
export function coefficientHint(method: string): string {
  switch (method) {
    case "wlf":
      return "C1, C2";
    case "andrade":
    case "rational_polynomial":
      return "c0 to c4";
    case "janaf":
      return "7 low, then 7 high";
    case "nasa9_polynomial":
      return "9 for each range";
    case "piecewise_polynomial":
      return "c0, c1, … range by range";
    default:
      return "c0, c1, c2, … in kelvin";
  }
}
