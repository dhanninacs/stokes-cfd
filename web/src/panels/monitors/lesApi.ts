/** What `results.les_check` answers: whether a run's mesh is fine enough for a large-eddy simulation, without a renderer. */

export interface LesAnswer {
  reading: boolean;
  says: string;
  /** The step that refines the mesh there, when there is something to gain. */
  next: { command: string; params: Record<string, unknown> } | null;
}

const isRecord = (raw: unknown): raw is Record<string, unknown> => typeof raw === "object" && raw !== null && !Array.isArray(raw);

export function readLes(raw: unknown): LesAnswer {
  const r = isRecord(raw) ? raw : {};
  const first: unknown = Array.isArray(r.next) ? r.next[0] : undefined;
  const step = isRecord(first) && first.command === "mesh.adapt" && isRecord(first.params) ? { command: "mesh.adapt", params: first.params } : null;
  return { reading: r.state === "reading", says: typeof r.says === "string" ? r.says : "", next: step };
}

/** The variables a run has one of when the check can be made (`stokes_agent.eddies`). */
export const LES_VARIABLES: readonly string[] = ["eddyCells", "resolvedShare"];
