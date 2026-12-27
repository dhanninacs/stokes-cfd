/** The Assistant panel's pure logic (ADR-0056): what the server's `assistant.*` replies and events
 * mean for the drop-down, the buttons and the chat. No React here, so it is tested on its own. */

export interface LocalModel {
  id: string;
  label: string;
  summary: string;
  size: number;
  vram: number;
  params: string;
  licence: string;
  installed: boolean;
  fits: boolean;
  recommended: boolean;
}

export interface ModelsReply {
  models: LocalModel[];
  suggested: string;
  gpu_memory_gib: number | null;
  runtime: { id: string | null; size: number; installed: boolean; note: string | null };
  folder: string;
  disk_free: number;
  state: string;
  endpoint: { label: string; model: string; base_url: string; local: boolean } | null;
}

export interface Download {
  model: string;
  stage: "runtime" | "model";
  done: number;
  total: number;
}

export type ChatLine =
  | { kind: "user"; text: string }
  | { kind: "assistant"; text: string }
  | { kind: "tool"; id: string; tool: string; summary: string; ok: boolean | null; detail: string }
  | { kind: "note"; text: string };

/** Bytes as the drop-down shows them: "5.7 GB". */
export function sizeText(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  return `${bytes} B`;
}

/** One drop-down option's text: the label, its size, and whether it is here or fits the GPU. */
export function optionText(m: LocalModel, gpu: number | null): string {
  const where = m.installed ? "downloaded" : sizeText(m.size);
  const fit = gpu === null ? "" : m.fits ? "" : ` · needs ~${m.vram} GB GPU`;
  // A label may carry its own brackets ("Qwen 3.5 4B (compact)"): a second pair read "(compact) (3.0 GB)".
  return `${m.label} · ${where}${fit}`;
}

export function progressText(d: Download | null): string {
  if (d === null) return "";
  const what = d.stage === "runtime" ? "runtime (llama.cpp, once)" : "model";
  const pct = d.total > 0 ? Math.floor((100 * d.done) / d.total) : 0;
  return `Downloading the ${what}: ${pct}% of ${sizeText(d.total)}`;
}

/** What one tool call did, in words: `stokes_run` shows the command, the others their query. */
export function toolSummary(tool: string, args: Record<string, unknown>): string {
  if (tool === "stokes_run") return String(args.command ?? "?");
  if (tool === "stokes_search") return `search "${String(args.query ?? "")}"`;
  if (tool === "stokes_describe") return `describe ${String(args.command ?? "")}`;
  if (tool === "stokes_events") return "events";
  return tool;
}

/** A tool line's tooltip: its arguments, and what the harness fixed in them before running. */
function repairedDetail(data: Record<string, unknown>): string {
  const args = JSON.stringify(data.arguments ?? {});
  const fixed = Array.isArray(data.repaired) ? (data.repaired as unknown[]).map(String) : [];
  return fixed.length > 0 ? `${args} (fixed: ${fixed.join("; ")})` : args;
}

/** A correction the harness sent the model, in a few words for the chat. */
export function correctionText(text: string): string {
  if (text.startsWith("Before you answer")) return "Checked: asked it to fix or report a failed step";
  if (text.startsWith("Stop calling tools")) return "Checked: it was repeating itself, asked for the answer";
  return "Checked: asked it for an answer in words";
}

/** Fold one server event into the chat; returns the same array when the event is not the chat's. */
export function applyEvent(lines: ChatLine[], event: string, data: Record<string, unknown>): ChatLine[] {
  switch (event) {
    case "assistant.asked":
      return [...lines, { kind: "user", text: String(data.question ?? "") }];
    case "assistant.tool_call":
      return [
        ...lines,
        {
          kind: "tool",
          id: String(data.id ?? ""),
          tool: String(data.tool ?? ""),
          summary: toolSummary(String(data.tool ?? ""), (data.arguments ?? {}) as Record<string, unknown>),
          ok: null,
          detail: repairedDetail(data),
        },
      ];
    case "assistant.correction":
      return [...lines, { kind: "note", text: correctionText(String(data.text ?? "")) }];
    case "assistant.tool_result": {
      const id = String(data.id ?? "");
      return lines.map((l) =>
        l.kind === "tool" && l.id === id && l.ok === null ? { ...l, ok: !data.error, detail: String(data.text ?? l.detail) } : l,
      );
    }
    case "assistant.message":
      return String(data.text ?? "").trim() ? [...lines, { kind: "assistant", text: String(data.text) }] : lines;
    case "assistant.done": {
      if (!data.stopped && data.tokens_per_second == null) return lines;
      const why = data.reason === "max_steps" ? "Stopped after the step limit." : data.stopped ? "Stopped." : "";
      const speed = data.tokens_per_second != null ? `${String(data.tokens_per_second)} tokens/s, ` : "";
      const tail = data.stopped ? why : `${speed}${String(data.tool_calls ?? 0)} tool calls, ${String(data.seconds ?? "?")} s`;
      return [...lines, { kind: "note", text: tail }];
    }
    case "assistant.ask_failed":
    case "assistant.start_failed":
    case "assistant.download_failed": {
      const e = (data.error ?? {}) as { message?: string };
      return [...lines, { kind: "note", text: e.message ?? "It did not work." }];
    }
    default:
      return lines;
  }
}

/** The button the panel offers for the chosen model. */
export function primaryAction(
  m: LocalModel | undefined,
  state: string,
  runtimeHere: boolean,
  runningModel: string | null,
): "download" | "start" | "stop" | "busy" | "none" {
  if (state === "download" || state === "start" || state === "ask") return "busy";
  if (m === undefined) return "none";
  if (runningModel === m.id) return "stop";
  if (!m.installed || !runtimeHere) return "download";
  return "start";
}
