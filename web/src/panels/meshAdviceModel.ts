import { kCells } from "./meshReadout";

/**
 * What `mesh.advise` and `mesh.quality`'s `next` say, as the Mesh pages show it (ADR-0071). The advice and its
 * reasons are the server's (`stokes/mesh/advice.py`, `review.py`); this only sets them in few words.
 *
 * Import rule: no React, no store, no DOM.
 */

/** A command the server suggests, ready to run. */
export interface SuggestedCall {
  command: string;
  params: Record<string, unknown>;
}

export interface MeshAdviceView {
  /** "Swept (StokesMesh) · about 40k cells" */
  line: string;
  /** The reasons, a sentence each. */
  because: string[];
  call: SuggestedCall;
}

export interface NextStep {
  problem: string;
  why: string;
  call: SuggestedCall | null;
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): string => (typeof v === "string" ? v : "");
const sentences = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

function readCall(raw: unknown): SuggestedCall | null {
  if (!isRecord(raw) || text(raw.command) === "") return null;
  return { command: text(raw.command), params: isRecord(raw.params) ? raw.params : {} };
}

/** `mesh.advise`'s reply, or null when it holds no call to apply. `label` names a mesher as the picker does. */
export function readAdvice(raw: unknown, label: (mesher: string) => string): MeshAdviceView | null {
  if (!isRecord(raw)) return null;
  const call = readCall(raw.do);
  if (call === null) return null;
  const cells = typeof raw.cells === "number" && raw.cells > 0 ? ` · about ${kCells(Number(raw.cells.toPrecision(2)))} cells` : "";
  return { line: `${label(text(raw.mesher))}${cells}`, because: [...sentences(raw.because), ...sentences(raw.missing)], call };
}

/** `mesh.quality`'s `next`: empty when the mesh needs nothing, and from an older server. */
export function readNext(raw: unknown): NextStep[] {
  if (!isRecord(raw) || !Array.isArray(raw.next)) return [];
  return raw.next.filter(isRecord).map((step) => ({ problem: text(step.problem), why: text(step.why), call: readCall(step.do) }));
}

/** Only a change of the mesh settings is one press; anything else is a page of its own. */
export function changesSettings(step: NextStep): boolean {
  return step.call?.command === "mesh.configure";
}
