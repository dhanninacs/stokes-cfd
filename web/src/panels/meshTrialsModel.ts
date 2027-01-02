/**
 * Several meshes of one case side by side, as the page shows them: which ones can be asked for (`mesh.try`) and
 * `mesh.trials`' reply read into rows. Pure. Which is best, and why, is the server's.
 */
import type { MesherInfo } from "./meshPanelModel";

/** One thing to try: its key is the variant's name in `mesh.try`. */
export interface Choice {
  key: string;
  label: string;
  /** What the variant changes, as `mesh.try` takes it. */
  change: { scale?: number; mesher?: string };
}

export interface TrialRow {
  name: string;
  /** Short enough for the table; `detail` is the program behind it, where there is one. */
  label: string;
  detail: string;
  state: string;
  step: string;
  cells: number;
  /** Null where it was not measured. */
  angle: number | null;
  skewness: number | null;
  ok: boolean;
  /** What is wrong with it, a line each: the goals missed and what the quality check found. */
  missed: string[];
  error: string;
  best: boolean;
}

export interface Trials {
  id: string;
  running: boolean;
  error: string;
  rows: TrialRow[];
  verdict: string;
}

const AS_SET = "as_set";
/** Twice and half as many cells: the cell size by the cube root. */
const SIZES: readonly Choice[] = [
  { key: "half_the_cells", label: "Half as many cells", change: { scale: 1.26 } },
  { key: "twice_the_cells", label: "Twice as many cells", change: { scale: 0.794 } },
];

/** Not made here, so there is nothing to compare. */
const IMPORTED = "file";

/** What can be tried beside the mesh as it is set: two cell counts, and every other mesh type this computer can make of a part. */
export function trialChoices(meshers: readonly MesherInfo[], current: string): Choice[] {
  const others = meshers.filter((m) => m.built && m.id !== IMPORTED && m.id !== current && m.domains.includes("part") && (m.hostWhy ?? "") === "");
  return [...SIZES, ...others.map((m) => ({ key: m.id.replace(/[^A-Za-z0-9_-]/g, "_"), label: m.label, change: { mesher: m.id } }))];
}

/** `mesh.try`'s variants for the choices ticked. */
export function trialVariants(choices: readonly Choice[], picked: ReadonlySet<string>): Record<string, unknown>[] {
  return choices.filter((c) => picked.has(c.key)).map((c) => ({ name: c.key, ...c.change }));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** The reply, or null when nothing was tried yet. Variants an agent named keep their own names. */
export function readTrials(reply: unknown, choices: readonly Choice[]): Trials | null {
  if (!isRecord(reply) || text(reply.id) === "" || !Array.isArray(reply.variants)) return null;
  const label = (name: string) => (name === AS_SET ? "As it is set" : (choices.find((c) => c.key === name)?.label ?? name.replaceAll("_", " ")));
  const rows = reply.variants.filter(isRecord).map((row) => {
    const quality = isRecord(row.quality) ? row.quality : {};
    const [, short, detail] = /^(.*?)(?: \((.*)\))?$/.exec(label(text(row.name))) ?? ["", "", ""];
    return {
      name: text(row.name),
      label: short,
      detail: detail ?? "",
      state: text(row.state),
      step: text(row.step),
      cells: num(row.cells) ?? 0,
      angle: num(quality.max_non_ortho),
      skewness: num(quality.max_skewness),
      ok: row.mesh_ok === true,
      missed: (Array.isArray(row.missed) ? row.missed : []).map(text).filter((m) => m !== ""),
      error: text(row.error),
      best: text(reply.best) !== "" && reply.best === row.name,
    };
  });
  const state = text(reply.state);
  return { id: text(reply.id), running: state === "running" || state === "queued", error: text(reply.error), rows, verdict: rows.reduce((said, row) => said.replaceAll(new RegExp(`\\b${row.name}\\b`, "g"), `“${row.label}”`), text(reply.verdict)) };
}

/** Where a row is, or how it came out. */
export function trialWord(row: TrialRow): string {
  if (row.state === "running") return row.step === "check" ? "checking" : "meshing";
  if (row.state === "queued") return "waiting";
  if (row.state !== "done") return row.state;
  return row.ok ? "passes" : "fails its check";
}

/** Only a finished mesh that passes its check, and is not the one set already, can be taken. */
export const canUse = (row: TrialRow): boolean => row.state === "done" && row.ok && row.name !== AS_SET;
