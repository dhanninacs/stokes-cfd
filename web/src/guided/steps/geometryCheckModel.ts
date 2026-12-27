/**
 * `geometry.check` on the wire: what a mesher needs of each body, read into the few lines the Geometry card
 * shows. The words are the server's. Import rule: no React, no store.
 */
export interface CheckFinding {
  severity: "info" | "warning" | "error";
  message: string;
  suggestion: string;
}

export interface BodyCheck {
  name: string;
  findings: CheckFinding[];
  /** Why the body could not be checked, "" when it was. */
  skipped: string;
}

export interface GeometryCheck {
  bodies: BodyCheck[];
  worst: "ok" | "warning" | "error";
  /** The check of the CAD faces is still running for some body: ask again. */
  running: boolean;
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const text = (v: unknown): string => (typeof v === "string" ? v : "");

function findingsOf(value: unknown): CheckFinding[] {
  return (Array.isArray(value) ? value : []).filter(isRecord).map((f) => ({
    severity: f.severity === "error" || f.severity === "warning" ? f.severity : "info",
    message: text(f.message),
    suggestion: text(f.suggestion),
  }));
}

export function readGeometryCheck(payload: unknown): GeometryCheck | null {
  if (!isRecord(payload) || !Array.isArray(payload.parts)) return null;
  const bodies = payload.parts.filter(isRecord).map((p): BodyCheck => {
    const brep = isRecord(p.brep) ? findingsOf(p.brep.findings) : [];
    return { name: text(p.name), findings: [...findingsOf(p.findings), ...brep], skipped: p.checked === false ? text(p.reason) || "not checked" : "" };
  });
  const all = bodies.flatMap((b) => b.findings);
  const running = payload.parts.some((p) => isRecord(p) && isRecord(p.brep) && p.brep.reason === "running");
  return { bodies, running, worst: all.some((f) => f.severity === "error") ? "error" : all.some((f) => f.severity === "warning") ? "warning" : "ok" };
}

/** The one line under the button: what was found, or that the bodies can be meshed. */
export function checkLine(check: GeometryCheck): string {
  const skipped = check.bodies.filter((b) => b.skipped !== "").length;
  const done = check.bodies.length - skipped;
  if (done === 0) return "Nothing to check yet";
  const troubled = check.bodies.filter((b) => b.findings.some((f) => f.severity !== "info")).length;
  if (check.running && check.worst === "ok") return "Surfaces are fine. Checking the CAD faces…";
  const rest = skipped > 0 ? `, ${skipped} not checked` : "";
  if (troubled === 0) return `${done === 1 ? "The body is" : `All ${done} bodies are`} closed and clean${rest}`;
  return `${troubled} of ${done} ${done === 1 ? "body needs" : "bodies need"} a look${rest}`;
}
