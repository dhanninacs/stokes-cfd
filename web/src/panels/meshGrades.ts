/**
 * How good the current mesh is, in words: `mesh.quality`'s `grades`, read and set beside the quality rows the
 * Mesh panel already draws. The bars, the words and the advice are the server's (`stokes/mesh/grade.py`); this
 * only places them.
 *
 * Import rule: no React, no store, no DOM.
 */
import { readNext, type NextStep } from "./meshAdviceModel";
import type { QualityRow } from "./meshPanelModel";

export type Grade = "good" | "acceptable" | "poor" | "unknown";

export interface MetricGrade {
  key: string;
  label: string;
  value: number | null;
  average: number | null;
  unit: string;
  good: number;
  limit: number;
  grade: Grade;
  /** What to do about a poor one, in a few words and as a sentence; "" for any other. */
  fix: string;
  advice: string;
}

export interface MeshGrades {
  result: string;
  overall: Grade;
  metrics: MetricGrade[];
  /** What to do about cells of negative volume; "" when there are none. */
  fix: string;
  advice: string;
  /** What to change before solving, each with its reason; empty when the mesh needs nothing. */
  next: NextStep[];
}

export const GRADE_WORDS: Record<Grade, string> = { good: "good", acceptable: "acceptable", poor: "poor", unknown: "not measured" };

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const text = (v: unknown): string => (typeof v === "string" ? v : "");
const gradeOf = (v: unknown): Grade => (v === "good" || v === "acceptable" || v === "poor" ? v : "unknown");

/** `mesh.quality`'s reply, or null when it has no grades (no mesh, an older server). */
export function readGrades(raw: unknown): MeshGrades | null {
  if (!isRecord(raw) || !isRecord(raw.grades) || !Array.isArray(raw.grades.metrics)) return null;
  const metrics: MetricGrade[] = [];
  for (const m of raw.grades.metrics) {
    if (!isRecord(m) || text(m.key) === "") continue;
    metrics.push({
      key: text(m.key),
      label: text(m.label),
      value: num(m.value),
      average: num(m.average),
      unit: text(m.unit),
      good: num(m.good) ?? 0,
      limit: num(m.limit) ?? 0,
      grade: gradeOf(m.grade),
      fix: text(m.fix),
      advice: text(m.advice),
    });
  }
  return { result: text(raw.result), overall: gradeOf(raw.grades.overall), metrics, fix: text(raw.grades.fix), advice: text(raw.grades.advice), next: readNext(raw) };
}

const ROW_OF: Record<string, QualityRow["key"]> = { non_ortho: "maxNonOrtho", skewness: "maxSkewness", aspect_ratio: "maxAspectRatio" };

/** Three significant figures, without trailing zeros: "54.2", "0.26", "1200". */
function short(value: number): string {
  return String(Number(value.toPrecision(3)));
}

/** A metric's numbers: "54.2°, average 8.1°"; the average only where the mesher reports one. */
export function metricText(m: MetricGrade): string {
  if (m.value === null) return "not measured";
  const unit = m.unit === "deg" ? "°" : m.unit;
  return `${short(m.value)}${unit}${m.average === null ? "" : `, average ${short(m.average)}${unit}`}`;
}

/** The sentence behind a word: where its two bars are, and what to do when it is poor. */
export function gradeTip(m: MetricGrade): string {
  const unit = m.unit === "deg" ? "°" : m.unit;
  const bars = `Good up to ${short(m.good)}${unit}, acceptable up to ${short(m.limit)}${unit}.`;
  return m.advice === "" ? bars : `${bars} ${m.advice}`;
}

/** The quality rows with the server's word for each graded metric in place of "within limit", and the average beside the maximum. */
export function withGrades(rows: readonly QualityRow[], grades: MeshGrades | null): (QualityRow & { tip?: string })[] {
  if (grades === null) return [...rows];
  return rows.map((row) => {
    const m = grades.metrics.find((g) => ROW_OF[g.key] === row.key);
    if (m === undefined || m.grade === "unknown") return { ...row };
    // Short enough that the word beside them is not cut off in the panel; the bars are in the tooltip.
    const unit = m.unit === "deg" ? "°" : m.unit;
    const average = m.average === null ? "" : ` (avg ${short(m.average)})`;
    const value = m.value === null ? row.valueText : `${short(m.value)}${unit}${average}`;
    return { ...row, valueText: value, limitText: `≤ ${short(m.limit)}${unit}`, verdict: m.grade === "poor" ? "warn" : "pass", verdictText: GRADE_WORDS[m.grade], tip: gradeTip(m) };
  });
}

/** What to do about the mesh: one line per poor metric, the worst news first. Empty for a mesh that needs nothing. */
export function adviceOf(grades: MeshGrades | null): { text: string; advice: string }[] {
  if (grades === null) return [];
  const cells = grades.advice === "" ? [] : [{ text: `Negative volumes: ${grades.fix}`, advice: grades.advice }];
  return [...cells, ...grades.metrics.filter((m) => m.advice !== "").map((m) => ({ text: `${m.label}: ${m.fix}`, advice: m.advice }))];
}
