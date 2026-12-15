/**
 * `run.diagnose` as the Run card and panel show it: why a run went wrong, and the changes that help. The judging and
 * the numbers are the server's (`stokes/run/diagnose.py`); this reads them.
 *
 * Import rule: no React, no store, no DOM.
 */
import type { RunSummary } from "./runApi";

export interface RunFix {
  id: string;
  label: string;
  detail: string;
  /** The `values` of one `solve.configure`, or null for something to look at (the mesh). */
  configure: Record<string, unknown> | null;
}

export interface Diagnosis {
  run: string;
  cause: "diverged" | "iteration_limit" | "failed" | "none";
  diverged: boolean;
  message: string;
  evidence: string[];
  fixes: RunFix[];
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): string => (typeof v === "string" ? v : "");

/** The server is still reading the run's history back from its host: nothing can be judged yet. */
export function stillLoading(raw: unknown): boolean {
  return isRecord(raw) && raw.loading === true;
}

/** The reply, or null for a payload that is not one or a run with nothing to explain. */
export function readDiagnosis(raw: unknown): Diagnosis | null {
  if (!isRecord(raw)) return null;
  const cause = raw.cause;
  if (cause !== "diverged" && cause !== "iteration_limit" && cause !== "failed") return null;
  const fixes: RunFix[] = [];
  for (const f of Array.isArray(raw.fixes) ? raw.fixes : []) {
    if (!isRecord(f) || text(f.id) === "" || text(f.label) === "") continue;
    fixes.push({ id: text(f.id), label: text(f.label), detail: text(f.detail), configure: isRecord(f.configure) ? f.configure : null });
  }
  return {
    run: text(raw.run),
    cause,
    diverged: raw.diverged === true,
    message: text(raw.message),
    evidence: (Array.isArray(raw.evidence) ? raw.evidence : []).filter((e): e is string => typeof e === "string"),
    fixes,
  };
}

/**
 * Whether a run's end is worth asking about: it failed or stopped short, or it is one that can hide a divergence (a
 * transient run reaches its end time on numbers that are none, and a stopped one was perhaps stopped for it). The
 * server answers "none" for those that are well, and nothing is drawn.
 */
export function needsDiagnosis(run: Pick<RunSummary, "state" | "transient" | "kind"> | null): boolean {
  if (run === null || run.kind === "mesh") return false;
  return run.state === "failed" || run.state === "done_unconverged" || (run.state === "done" && run.transient === true);
}

/** The few words over the fixes. */
export const CAUSE_WORDS: Record<Diagnosis["cause"], string> = {
  diverged: "The solution diverged",
  iteration_limit: "Stopped at the iteration limit",
  failed: "The solver stopped with an error",
  none: "",
};
