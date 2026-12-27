/**
 * Studies whose points run the case (`engine: run`): what `study.inputs` and `study.measures` answer, read into
 * what the dialogs list, the words of a point's steps, and a pasted table read into `study.add_points` rows.
 * Pure: no React, no store, no DOM.
 */
import { prettyDisplay } from "../../util/units";
import type { NodeSummary } from "../../api/types";
import { implicitShows, isModellingOperation } from "../../state/implicitFields";
import { quantityOf } from "./quantityOf";

export const RUN_ENGINE = "run";

export interface StudyInput {
  /** What `study.add_variable` takes as `parameter`. */
  parameter: string;
  label: string;
  group: string;
  dimension: string;
  /** The unit a typed number is read in, as the server spells it. */
  displayUnit: string;
  /** Its value now, with its unit. */
  display: string;
  /** What it was typed as ("D / 2"), or "". */
  expression?: string;
}

export interface StudyMeasure {
  /** What `study.add_response` takes as `expression`. */
  expression: string;
  label: string;
  dimension: string;
}

/** The groups in the order the server sorts them, with the heading each gets. */
export const INPUT_GROUPS: readonly (readonly [string, string])[] = [
  ["parameter", "Parameters"],
  ["flow", "Flow conditions"],
  ["material", "Materials"],
  ["shape", "Shape"],
  ["mesh", "Mesh"],
  ["solver", "Solver"],
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

export function readInputs(reply: unknown): StudyInput[] {
  if (!isRecord(reply)) return [];
  return list(reply.inputs).flatMap((i) =>
    isRecord(i) && text(i.parameter) !== ""
      ? [{ parameter: text(i.parameter), label: text(i.label), group: text(i.group), dimension: text(i.dimension), displayUnit: text(i.display_unit), display: prettyDisplay(text(i.display)), expression: text(i.expression) }]
      : [],
  );
}

export function readMeasures(reply: unknown): StudyMeasure[] {
  if (!isRecord(reply)) return [];
  return list(reply.measures).flatMap((m) => (isRecord(m) && text(m.expression) !== "" ? [{ expression: text(m.expression), label: text(m.label), dimension: text(m.dimension) }] : []));
}

/** "pressure drop" as a heading: "Pressure drop". */
export function headed(label: string): string {
  return label === "" ? "" : label[0]!.toUpperCase() + label.slice(1);
}

/** A point's step (`study.step`) in a word or two; "" for one this build does not know. */
export const STEP_WORDS: Readonly<Record<string, string>> = {
  wait: "waiting its turn",
  shape: "rebuilding the shape",
  mesh: "meshing",
  solve: "solving",
  results: "reading results",
};

/** What a cancelled, failed or finished run of a study says, from `study.updated`. */
export function endedText(data: Record<string, unknown>): { kind: "ok" | "error" | "info"; text: string } {
  const count = (key: string) => (typeof data[key] === "number" ? (data[key] as number) : 0);
  const reason = text(data.error);
  if (reason !== "") return { kind: "error", text: reason };
  const done = `${count("done")} done${count("failed") > 0 ? ` · ${count("failed")} failed` : ""}`;
  if (data.cancelled === true) return { kind: "info", text: `Study stopped · ${done} · ${count("pending")} left` };
  if (count("evaluated") === 0) return { kind: "info", text: "Nothing to run: every point is done." };
  return { kind: count("failed") > 0 ? "error" : "ok", text: `Study finished · ${done}` };
}

export interface PasteColumn {
  name: string;
  displayUnit: string;
}

/**
 * A pasted table as `study.add_points` rows. Columns are split on tabs when there are any, else on commas or
 * semicolons, else on spaces, and are the variables in order; a first line that names variables says the order
 * itself, and may name only some of them. A bare number is in the variable's display unit.
 */
export function parsePasted(pasted: string, columns: readonly PasteColumn[]): Record<string, string>[] {
  const lines = pasted.split(/\r?\n/).filter((line) => line.trim() !== "");
  if (lines.length === 0) throw new Error("Paste at least one row.");
  const split = (line: string): string[] => {
    if (line.includes("\t")) return line.split("\t").map((cell) => cell.trim());
    if (/[,;]/.test(line)) return line.split(/[,;]/).map((cell) => cell.trim());
    // "5 [ft/s]" is one value: a unit in brackets is not a column of its own.
    return line.trim().split(/\s+(?!\[)/).map((cell) => cell.trim());
  };
  const first = split(lines[0]!).map((cell) => cell.replace(/\s*\[.*\]$/, ""));
  const named = first.some((cell) => columns.some((c) => c.name === cell));
  let order = [...columns];
  if (named) {
    order = first.map((cell) => {
      const found = columns.find((c) => c.name === cell);
      if (found === undefined) throw new Error(`The study has no variable ${cell}.`);
      return found;
    });
    lines.shift();
    if (lines.length === 0) throw new Error("Paste at least one row under the names.");
  }
  return lines.map((line, i) => {
    const cells = split(line);
    if (cells.length !== order.length) throw new Error(`Row ${i + 1} has ${cells.length} values; the table has ${order.length} columns.`);
    const row: Record<string, string> = {};
    cells.forEach((cell, at) => {
      if (cell !== "") row[order[at]!.name] = quantityOf(cell, order[at]!.displayUnit);
    });
    return row;
  });
}

/**
 * What the values box suggests: half, the same and twice the value now ("0.025, 0.05, 0.1" for 0.05 m/s), so the
 * example is in the input's own range; "1, 2, 3" when the value is zero or not a number.
 */
export function tryPlaceholder(display: string): string {
  const now = Number.parseFloat(display);
  if (!Number.isFinite(now) || now === 0) return "1, 2, 3";
  const short = (x: number) => String(Number(x.toPrecision(3)));
  return [now / 2, now, now * 2].map(short).join(", ");
}

/** 3 to 7 typed values of one quantity, as quantity text; throws with what to change. */
export function tryValues(typed: string, unit: string): string[] {
  const items = typed.trim() === "" ? [] : typed.trim().split(/[\s,;]+/).filter(Boolean);
  if (items.some((item) => !Number.isFinite(Number(item)))) throw new Error("Values are numbers, separated by commas.");
  if (new Set(items.map(Number)).size !== items.length) throw new Error("Give each value once.");
  if (items.length < 3 || items.length > 7) throw new Error("Give 3 to 7 values.");
  return items.map((item) => quantityOf(item, unit));
}

function nodeAt(tree: NodeSummary | null, path: string): NodeSummary | null {
  let node = tree;
  for (const name of path.split("/").filter(Boolean)) {
    node = node?.children?.find((child) => child.name === name) ?? null;
    if (node === null) return null;
  }
  return node;
}

/**
 * The inputs a shape actually reads: a sketch drawn by hand reads none of the named profiles' sizes, a pull no revolve
 * angle. The rule is the form's own (`implicitShows`), so the list offers what the shape's form shows.
 */
export function shownInputs(inputs: readonly StudyInput[], tree: NodeSummary | null): StudyInput[] {
  return inputs.filter((input) => {
    if (input.group !== "shape") return true;
    const at = input.parameter.lastIndexOf(".");
    const node = at > 0 ? nodeAt(tree, input.parameter.slice(0, at)) : null;
    if (node === null || !isModellingOperation(node.type)) return true;
    return implicitShows(node.type, node.params as Record<string, unknown>, input.parameter.slice(at + 1));
  });
}
