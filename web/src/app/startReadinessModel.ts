/** `setup.readiness` as the start screen's one line. Import rule: no React, no store. */
export interface Readiness {
  ready: boolean;
  text: string;
  /** The rest, for the tooltip: the meshers and the GPU, or how to get what is missing. */
  detail: string;
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** What the server calls the pieces, as a person would. */
const PIECES: Record<string, string> = { openfoam: "OpenFOAM", cad: "CAD import", extract: "results reading", implicit_mesher: "shape building" };

export function readinessLine(payload: unknown): Readiness | null {
  if (!isRecord(payload) || typeof payload.ready !== "boolean") return null;
  const missing = (Array.isArray(payload.install) ? payload.install : []).filter(isRecord);
  const names = missing.map((m) => PIECES[String(m.item ?? m.id ?? "")] ?? String(m.item ?? m.id ?? "")).filter((n) => n !== "");
  const how = missing.map((m) => (typeof m.how === "string" ? m.how : "")).filter((h) => h !== "");
  if (!payload.ready) return { ready: false, text: names.length > 0 ? `Not ready: no ${names[0]}` : "Not ready to solve", detail: how.join("\n") || "Open Settings to see what is missing" };
  const computer = isRecord(payload.computer) ? payload.computer : {};
  const gpus = Array.isArray(computer.gpus) ? computer.gpus.length : 0;
  const meshers = Array.isArray(payload.meshers) ? payload.meshers.length : 0;
  const facts = [`OpenFOAM found`, `${meshers} mesher${meshers === 1 ? "" : "s"}`, gpus > 0 ? `${gpus} NVIDIA GPU${gpus === 1 ? "" : "s"}` : "no NVIDIA GPU"];
  return { ready: true, text: "Ready to mesh and solve", detail: names.length > 0 ? `${facts.join(", ")}. Without ${names.join(" and ")}.` : `${facts.join(", ")}.` };
}
