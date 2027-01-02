/**
 * Whether a converged steady flow holds when it is pushed, as the Results show it: `run.stability`'s reply read, and
 * which runs are worth asking about. The judging is the server's (`stokes/api/commands/run_stability.py`).
 */
import type { RunSummary } from "./runApi";

export type StabilityState = "unchecked" | "running" | "holds" | "left" | "unclear" | "failed";

export interface Stability {
  /** The run judged, and the check made of it ("" for none). */
  run: string;
  check: string;
  state: StabilityState;
  message: string;
  /** Whether the check can be started now. */
  checkable: boolean;
}

const STATES: readonly StabilityState[] = ["unchecked", "running", "holds", "left", "unclear", "failed"];

/** What the verdict says in the card; the server's sentence is its tooltip. */
export const STABILITY_WORDS: Record<StabilityState, string> = {
  unchecked: "",
  running: "Checking whether the flow is stable…",
  holds: "Stable: it came back after a push",
  left: "Not stable: the flow went elsewhere",
  unclear: "Not clear whether the flow is stable",
  failed: "The stability check gave no answer",
};

/** Only a finished steady run of the model has a steady flow to push. */
export function worthAsking(run: RunSummary | null): run is RunSummary {
  return run !== null && run.state === "done" && run.transient !== true && run.kind !== "mesh";
}

export function readStability(raw: unknown): Stability | null {
  if (typeof raw !== "object" || raw === null) return null;
  const r = raw as Record<string, unknown>;
  const state = STATES.find((s) => s === r.state);
  if (state === undefined || typeof r.run !== "string") return null;
  return {
    run: r.run,
    check: typeof r.check === "string" ? r.check : "",
    state,
    message: typeof r.message === "string" ? r.message : "",
    checkable: typeof r.next === "object" && r.next !== null,
  };
}
