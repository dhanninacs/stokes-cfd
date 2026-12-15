/**
 * The CSV of each plot: what is drawn, at full precision, with the units in the headings. Pure, so it is tested in
 * Node. A value that is not a number is an empty cell.
 */

export function csvCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  // A cell that starts like a formula is quoted text in a spreadsheet, not something it runs.
  const text = /^[=+\-@]/.test(value) ? `'${value}` : value;
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function csvRows(rows: readonly (readonly (string | number | null | undefined)[])[]): string {
  return `${rows.map((r) => r.map(csvCell).join(",")).join("\n")}\n`;
}

function named(name: string, units: string): string {
  return units === "" ? name : `${name}[${units}]`;
}

/** A field against a coordinate: one row a point, the surface named in it. */
export function scatterCsv(plot: { field: string; units: string; axis: string; x_units: string; series: readonly { surface: string; x: readonly number[]; y: readonly number[] }[] }): string {
  return csvRows([["surface", named(plot.axis, plot.x_units), named(plot.field, plot.units)], ...plot.series.flatMap((s) => s.x.map((x, i) => [s.surface, x, s.y[i]]))]);
}

/** A histogram: each bin's ends, its area and its share of the whole. */
export function histogramCsv(h: { field: string; units: string; edges: readonly number[]; area: readonly number[]; fraction: readonly number[] }): string {
  return csvRows([[named(`${h.field} from`, h.units), named(`${h.field} to`, h.units), "area[m2]", "fraction"], ...h.area.map((a, i) => [h.edges[i], h.edges[i + 1], a, h.fraction[i]])]);
}

/** A report's history. */
export function historyCsv(h: { label: string; units: string; x: readonly number[]; y: readonly number[] }, axis: string): string {
  return csvRows([[axis, named(h.label, h.units)], ...h.x.map((x, i) => [x, h.y[i]])]);
}

/** Every field's residuals against the iteration (or a transient run's time). */
export function residualCsv(series: { iterations: readonly number[]; fields: readonly { name: string; values: readonly (number | null)[] }[] }, axis: string): string {
  return csvRows([[axis, ...series.fields.map((f) => f.name)], ...series.iterations.map((x, i) => [x, ...series.fields.map((f) => f.values[i])])]);
}

/** A quality histogram: each bar's ends and its count. */
export function barsCsv(bars: readonly { from: number; to: number; count: number }[], unit: string): string {
  return csvRows([[named("from", unit), named("to", unit), "count"], ...bars.map((b) => [b.from, b.to, b.count])]);
}
