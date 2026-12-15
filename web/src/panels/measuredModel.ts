/**
 * Measured data for a plot, as pure functions: the readers of the `results.reference_*` answers, the set-up of the
 * import form and what it sends. The server reads the table, converts it and finds the difference; this only arranges.
 *
 * Import rule: no React, no store, no DOM. This loads in Node.
 */
import type { PointSet } from "./overlayChart";

export type MeasuredPlot = "line" | "wall" | "wall_plus" | "xy" | "history";

/** The plots, in the import form's words. */
export const PLOT_WORDS: Record<MeasuredPlot, string> = { line: "Along a line", wall: "From a wall", wall_plus: "y+ and u+", xy: "Against a coordinate", history: "History" };

/** What a plot shows that measured data can belong to. */
export interface MeasuredTarget {
  plot: MeasuredPlot;
  /** The field or report. */
  field: string;
  /** An `xy` plot's coordinate, else "". */
  axis: string;
  /** The plot's y units. */
  units: string;
}

export interface MeasuredSet extends PointSet {
  plot: string;
  field: string;
  source: string;
  yUnits: string;
  /** It measures what the plot shows; one that does not is listed and not drawn. */
  fits: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function numbers(value: unknown): value is number[] {
  return Array.isArray(value) && value.every((v) => typeof v === "number");
}

/** `results.reference_list`'s answer; an entry that is not a set is left out. */
export function readSets(reply: unknown): MeasuredSet[] {
  if (!isRecord(reply) || !Array.isArray(reply.references)) return [];
  return reply.references.flatMap((r: unknown) => {
    if (!isRecord(r) || text(r.id) === "" || !numbers(r.x) || !numbers(r.y) || r.x.length !== r.y.length) return [];
    return [{ id: text(r.id), name: text(r.name), plot: text(r.plot), field: text(r.field), source: text(r.source), yUnits: text(r.y_units), x: r.x, y: r.y, fits: r.fits !== false }];
  });
}

/** A table as `results.reference_preview` reads it. */
export interface TablePreview {
  columns: { name: string; units: string }[];
  rows: number;
  first: string[][];
}

export function readPreview(reply: unknown): TablePreview | null {
  if (!isRecord(reply) || !Array.isArray(reply.columns) || typeof reply.rows !== "number") return null;
  const columns = reply.columns.filter(isRecord).map((c) => ({ name: text(c.name), units: text(c.units) }));
  const first = Array.isArray(reply.first) ? reply.first.filter(Array.isArray).map((row: unknown[]) => row.map(text)) : [];
  return columns.length < 2 ? null : { columns, rows: reply.rows, first };
}

/** The form's choices once a table has been read. */
export interface ImportForm {
  name: string;
  plot: MeasuredPlot;
  field: string;
  axis: string;
  /** Column numbers, from 1. */
  x: number;
  y: number;
  xUnits: string;
  yUnits: string;
}

/** What the form opens with: the first two columns with the units their headings state, else the plot's own. */
export function formOf(preview: TablePreview, target: MeasuredTarget, name: string): ImportForm {
  const x = preview.columns[0]!;
  const y = preview.columns[1]!;
  return { name, plot: target.plot, field: target.field, axis: target.axis, x: 1, y: 2, xUnits: x.units || defaultXUnits(target.plot), yUnits: y.units || target.units };
}

/** The x unit a plot's table is most often in. A history is in seconds or iterations, which only the user knows. */
export function defaultXUnits(plot: MeasuredPlot): string {
  return plot === "line" || plot === "wall" || plot === "xy" ? "mm" : "";
}

/** Another column chosen: its heading's unit comes with it when it states one. */
export function withColumn(form: ImportForm, which: "x" | "y", column: number, preview: TablePreview): ImportForm {
  const units = preview.columns[column - 1]?.units ?? "";
  if (which === "x") return { ...form, x: column, xUnits: units || form.xUnits };
  return { ...form, y: column, yUnits: units || form.yUnits };
}

/** `results.reference_add`'s parameters. An empty unit is sent: it says "a plain number", which a missing one does not. */
export function addParams(form: ImportForm, table: { text: string } | { data: string; source: string }): Record<string, unknown> {
  return {
    name: form.name.trim(),
    plot: form.plot,
    field: form.field,
    ...(form.plot === "xy" ? { axis: form.axis } : {}),
    ...table,
    x_column: form.x,
    y_column: form.y,
    x_units: form.xUnits.trim(),
    y_units: form.yUnits.trim(),
  };
}

/** A file's name without its ending: what the points are called until the user says otherwise. */
export function nameOfFile(file: string): string {
  return file.replace(/\.[^.]*$/, "").slice(0, 80) || "Measured";
}

/** A file's bytes in base64, in pieces small enough for a call's argument list. */
export function base64Of(bytes: Uint8Array): string {
  let out = "";
  for (let i = 0; i < bytes.length; i += 0x8000) out += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(out);
}

/** The most a table may weigh (`MAX_FILE_BYTES` of the server), so a wrong file is refused before it is read. */
export const MAX_TABLE_BYTES = 512 * 1024;
