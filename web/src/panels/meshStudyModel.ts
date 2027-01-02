/**
 * The mesh independence study as the page shows it: `mesh.study_*`'s replies and the `mesh_study.*` events read
 * into what is drawn. Pure. The comparison, the error estimate and its sentence are the server's; this only lays
 * them out.
 */
export type StudyState = "running" | "done" | "failed" | "cancelled" | "interrupted";

export interface StudyLevel {
  name: string;
  state: string;
  step: string;
  baseSize: number;
  /** The mesh's cells, or the expected count until it is made. */
  cells: number;
  made: boolean;
}

export interface Study {
  id: string;
  state: StudyState;
  error: string;
  ratio: number;
  levels: StudyLevel[];
}

export interface StudyOutput {
  key: string;
  label: string;
  units: string;
  cells: number[];
  values: number[];
  extrapolated: number | null;
  sentence: string;
}

export interface StudyResult {
  available: { key: string; label: string }[];
  outputs: StudyOutput[];
  cautions: string[];
}

const STATES: readonly string[] = ["running", "done", "failed", "cancelled", "interrupted"];
/** What the server answers when nothing was made yet, or the project was never saved: no error to show. */
export const NOTHING_YET: readonly string[] = ["mesh.study_not_found", "mesh.study_unsaved"];

export const RESUMABLE: readonly StudyState[] = ["failed", "cancelled", "interrupted"];
const STEP_WORDS: Record<string, string> = { mesh: "meshing", solve: "solving", results: "reading results" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** One study's record, or null for anything that is not one. */
export function readStudy(reply: unknown): Study | null {
  if (!isRecord(reply) || text(reply.id) === "" || !STATES.includes(text(reply.state))) return null;
  return {
    id: text(reply.id),
    state: text(reply.state) as StudyState,
    error: text(reply.error),
    ratio: num(reply.ratio) ?? 0,
    levels: list(reply.levels).flatMap((level) => {
      if (!isRecord(level)) return [];
      const cells = num(level.cells) ?? 0;
      return [
        {
          name: text(level.name),
          state: text(level.state),
          step: text(level.step),
          baseSize: num(level.base_size) ?? 0,
          cells: cells > 0 ? cells : (num(level.expected_cells) ?? 0),
          made: cells > 0,
        },
      ];
    }),
  };
}

/** The newest study of `mesh.study_list`'s reply, or null when the project has none. */
export function newestStudy(reply: unknown): Study | null {
  return isRecord(reply) ? readStudy(list(reply.studies).at(-1)) : null;
}

export function readStudyResult(reply: unknown): StudyResult | null {
  if (!isRecord(reply)) return null;
  return {
    available: list(reply.available).flatMap((a) => (isRecord(a) && text(a.key) !== "" ? [{ key: text(a.key), label: text(a.label) }] : [])),
    outputs: list(reply.outputs).flatMap((o) => {
      if (!isRecord(o)) return [];
      const cells = list(o.cells).map(num);
      const values = list(o.values).map(num);
      if (cells.length !== 3 || values.length !== 3 || cells.includes(null) || values.includes(null)) return [];
      return [{ key: text(o.key), label: text(o.label), units: text(o.units), cells: cells as number[], values: values as number[], extrapolated: num(o.extrapolated), sentence: text(o.sentence) }];
    }),
    cautions: list(reply.cautions).map(text).filter((c) => c !== ""),
  };
}

/** What a level is doing, in a word or two. */
export function levelWord(level: StudyLevel): string {
  if (level.state === "running") return STEP_WORDS[level.step] ?? "running";
  return level.state === "queued" ? "waiting" : level.state;
}

/** The share of the study's nine steps that are behind it, for the bar. */
export function studyFraction(study: Study): number {
  const steps = Object.keys(STEP_WORDS);
  const done = study.levels.reduce((sum, l) => sum + (l.state === "done" ? steps.length : l.state === "running" ? Math.max(0, steps.indexOf(l.step)) : 0), 0);
  return study.levels.length === 0 ? 0 : done / (study.levels.length * steps.length);
}

export interface StudyChart {
  points: { x: number; y: number }[];
  path: string;
  /** The height of the value the three tend to, or null when there is none. */
  limitY: number | null;
}

/** The values against the cell count, on a logarithmic count axis, in a plot of this size. */
export function studyChart(output: StudyOutput, width: number, height: number, pad: number): StudyChart {
  const logs = output.cells.map((n) => Math.log(Math.max(1, n)));
  const shown = output.extrapolated === null ? output.values : [...output.values, output.extrapolated];
  const [x0, x1] = [Math.min(...logs), Math.max(...logs)];
  const [y0, y1] = [Math.min(...shown), Math.max(...shown)];
  const x = (v: number) => pad + ((v - x0) / (x1 - x0 || 1)) * (width - 2 * pad);
  // Three equal values are a line across the middle, not along the bottom edge.
  const y = (v: number) => (y1 === y0 ? height / 2 : height - pad - ((v - y0) / (y1 - y0)) * (height - 2 * pad));
  const points = output.values.map((v, i) => ({ x: x(logs[i]!), y: y(v) }));
  return {
    points,
    path: points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" "),
    limitY: output.extrapolated === null ? null : y(output.extrapolated),
  };
}

/** Four significant digits, so a change of a tenth of a percent shows. */
export function studyValue(value: number): string {
  return String(Number(value.toPrecision(4)));
}
