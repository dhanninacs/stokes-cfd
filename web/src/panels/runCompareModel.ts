/**
 * Two runs side by side (`run.compare`, `run.residuals`, `run.monitor`) as the table and the curves the panel draws:
 * which runs can be compared, the rows with their change, and the two histories on one axis. The numbers and the
 * changes are the server's; this formats and lines them up.
 *
 * Import rule: no React, no store, no DOM.
 */
import { fromBlocks, type ResidualSeries } from "../state/residualSeries";
import { prettyUnit } from "../util/units";
import { formatMonitor } from "./monitorsModel";
import { isMeshRun, readResidualReply, type RunSummary } from "./runApi";
import { formatRunSeconds } from "./runPanelModel";

/** The finished solves, newest first: what the two menus offer. */
export function comparableRuns(runs: readonly RunSummary[]): RunSummary[] {
  return runs.filter((r) => (r.state === "done" || r.state === "done_unconverged") && !isMeshRun(r));
}

/** A run as a menu names it: "duct 2 · converged · 64 it". */
export function runOption(run: RunSummary): string {
  const end = run.state === "done" ? (run.transient === true ? "finished" : "converged") : run.stopped === true ? "stopped" : "not converged";
  return `${run.name !== "" ? run.name : run.id} · ${end} · ${run.iterations} ${run.transient === true ? "steps" : "it"}${run.stale ? " · out of date" : ""}`;
}

/** The pair to open on: the run on screen (else the newest) as B, and the one before it as A, the reference. */
export function defaultPair(runs: readonly RunSummary[], shown: string | null): [string, string] | null {
  if (runs.length < 2) return null;
  const at = Math.max(0, runs.findIndex((r) => r.id === shown));
  const other = runs[at + 1] ?? runs[at - 1];
  return [other.id, runs[at].id];
}

export interface CompareRow {
  key: string;
  label: string;
  unit: string;
  values: string[];
  /** "+12 %", "-3.1 K", or "" when there is nothing to say. */
  change: string;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const text = (v: unknown): string => (typeof v === "string" ? v : "");

function changeText(change: number | null, units: string): string {
  if (change === null) return "";
  if (units === "K") return `${change > 0 ? "+" : ""}${Number(change.toPrecision(3))} K`;
  const percent = change * 100;
  if (Math.abs(percent) < 0.05) return "same";
  return `${percent > 0 ? "+" : ""}${Number(percent.toPrecision(3))} %`;
}

/** `run.compare`'s rows for two runs, in the server's order; empty for a payload that is not one. */
export function readCompare(raw: unknown): CompareRow[] {
  const rows = (raw as { rows?: unknown } | null)?.rows;
  if (!Array.isArray(rows)) return [];
  const out: CompareRow[] = [];
  for (const r of rows as Record<string, unknown>[]) {
    if (typeof r !== "object" || r === null || text(r.label) === "" || !Array.isArray(r.values)) continue;
    const units = text(r.units);
    const stream = text(r.stream);
    const values = r.values.map(num).map((v) => (v === null ? "-" : r.key === "seconds" ? formatRunSeconds(v) || "-" : formatMonitor(v)));
    const change = Array.isArray(r.change) ? num(r.change[1]) : null;
    out.push({ key: `${stream}:${text(r.key)}:${units}`, label: stream === "" ? text(r.label) : `${stream}: ${text(r.label).toLowerCase()}`, unit: r.key === "seconds" ? "" : prettyUnit(units), values, change: changeText(change, units) });
  }
  return out;
}

/** A `run.residuals` reply as a series. */
export function seriesOf(raw: unknown): ResidualSeries {
  return fromBlocks(readResidualReply(raw));
}

/** The fields both runs report, pressure first: what a residual overlay can be of. */
export function sharedFields(a: ResidualSeries, b: ResidualSeries): string[] {
  const other = new Set(b.fields.map((f) => f.name));
  const rank = (n: string) => (n === "p" || n === "p_rgh" ? 0 : 1);
  return a.fields.map((f) => f.name).filter((n) => other.has(n)).sort((x, y) => rank(x) - rank(y));
}

/**
 * One field of two runs as a series the residual chart draws: two lines named after the runs, on one iteration
 * axis. A run that ended sooner has no number past its end, which is a line that stops.
 */
export function overlay(a: ResidualSeries, b: ResidualSeries, field: string, names: readonly [string, string]): ResidualSeries {
  const columns = [a, b].map((s) => {
    const values = s.fields.find((f) => f.name === field)?.values ?? [];
    return new Map(s.iterations.map((it, i) => [it, values[i] ?? Number.NaN]));
  });
  const iterations = [...new Set([...a.iterations, ...b.iterations])].sort((x, y) => x - y);
  const label = names[0] === names[1] ? [`${names[0]} (A)`, `${names[1]} (B)`] : names;
  return { iterations, fields: columns.map((c, i) => ({ name: label[i], values: iterations.map((it) => c.get(it) ?? Number.NaN) })) };
}

/** The monitor tables both runs have, by name, with the sign an inlet's flow is drawn with. */
export function sharedMonitors(a: unknown, b: unknown): { name: string; opening: string; sign: 1 | -1 }[] {
  const list = (raw: unknown): { name: string; opening: string; sign: 1 | -1 }[] => {
    const found = (raw as { monitors?: unknown } | null)?.monitors;
    if (!Array.isArray(found)) return [];
    return (found as Record<string, unknown>[]).filter((m) => text(m?.name) !== "").map((m) => ({ name: text(m.name), opening: text(m.opening), sign: m.sign === -1 ? -1 : 1 }));
  };
  const other = new Set(list(b).map((m) => m.name));
  return list(a).filter((m) => other.has(m.name));
}
