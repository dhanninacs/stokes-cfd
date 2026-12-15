/**
 * The export under way, from the server's `export.*` events: what the progress line shows and cancels.
 * Its own small store, like the upload's: nothing here is project state.
 */
import { create } from "zustand";
import { useStore } from "../state/store";
import { formatBytes } from "./uploadModel";

export interface ExportJob {
  id: string;
  label: string;
  stage: string;
  fraction: number;
  /** When it last spoke, in ms. */
  at: number;
}

export type ExportEvent =
  | { kind: "progress"; job: ExportJob }
  | { kind: "done"; id: string; label: string; path: string; bytes: number; notes: string[] }
  | { kind: "failed"; id: string; label: string; code: string; message: string }
  | { kind: "cancelled"; id: string; label: string };

const STAGES: Record<string, string> = {
  pack: "packing on the host",
  vtk: "writing fields",
  fetch: "copying",
  unpack: "writing files",
  tables: "writing tables",
  zip: "zipping",
};

/** "Export: OpenFOAM case, copying 62 %". */
export function exportText(job: ExportJob): string {
  const stage = STAGES[job.stage];
  return `Export: ${job.label}${stage ? `, ${stage}` : ""} ${Math.round(job.fraction * 100)} %`;
}

/** An `export.*` event, typed; null for any other event or a payload that is not one of ours. */
export function readExportEvent(event: string, data: Record<string, unknown>, now: number): ExportEvent | null {
  const id = data.export;
  if (!event.startsWith("export.") || typeof id !== "string" || id === "") return null;
  const label = typeof data.label === "string" ? data.label : "files";
  const text = (value: unknown): string => (typeof value === "string" ? value : "");
  switch (event) {
    case "export.progress": {
      const raw = data.fraction;
      const fraction = typeof raw === "number" && Number.isFinite(raw) ? Math.min(1, Math.max(0, raw)) : 0;
      return { kind: "progress", job: { id, label, stage: text(data.stage), fraction, at: now } };
    }
    case "export.done":
      return { kind: "done", id, label, path: text(data.path), bytes: typeof data.bytes === "number" ? data.bytes : 0, notes: Array.isArray(data.notes) ? data.notes.filter((n): n is string => typeof n === "string") : [] };
    case "export.failed":
      return { kind: "failed", id, label, code: text(data.code), message: text(data.message) || "the export failed" };
    case "export.cancelled":
      return { kind: "cancelled", id, label };
    default:
      return null;
  }
}

export const useExportJob = create<{ job: ExportJob | null }>(() => ({ job: null }));

/** The export a command has just started, before its first event. */
export function noteExportStarted(reply: unknown): void {
  const r = (typeof reply === "object" && reply !== null ? reply : {}) as Record<string, unknown>;
  // A small export can be over before its own command's answer is read: only a running one is shown.
  if (typeof r.export !== "string" || r.state !== "running" || ended.has(r.export)) return;
  useExportJob.setState({ job: { id: r.export, label: String(r.label ?? "files"), stage: "", fraction: 0, at: Date.now() } });
}

/** The exports this window has heard the end of; ids are never used again. */
const ended = new Set<string>();

/** Applies one event: moves the line, and says the end in a toast. */
export function applyExportEvent(event: ExportEvent): void {
  if (event.kind === "progress") {
    useExportJob.setState({ job: event.job });
    return;
  }
  ended.add(event.id);
  useExportJob.setState({ job: null });
  const { pushToast, log } = useStore.getState();
  if (event.kind === "done") {
    pushToast("ok", `Exported ${event.path} (${formatBytes(event.bytes)})`);
    for (const note of event.notes) log("info", `export: ${note}`);
  } else if (event.kind === "failed") pushToast("error", event.message, undefined, event.code);
  else pushToast("info", `${event.label} export cancelled.`);
}

export function cancelExport(id: string): void {
  // `execute` has already said a failure.
  void useStore
    .getState()
    .execute("export.cancel", { export: id })
    .catch(() => undefined);
}
