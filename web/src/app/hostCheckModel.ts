/**
 * `host.check` and `host.usage` on the wire: the readers and the words, nothing
 * computed (ADR-0013). Import rule: no React, no store.
 */

export interface HostMissing {
  id: string;
  what: string;
  fix: string;
}

export interface HostCheck {
  host: string;
  ready: boolean;
  gpuReady: boolean;
  /** The GPU and coupled engines the host has the programs for. */
  engines: string[];
  gpus: string[];
  missing: HostMissing[];
  /** The fingerprint still to be confirmed, when the host is not trusted yet. */
  confirm: string;
}

export interface HostUsage {
  jobs: number;
  wallHours: number;
  gpuHours: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []);

export function readHostCheck(payload: unknown): HostCheck | null {
  if (!isRecord(payload)) return null;
  const missing: HostMissing[] = [];
  for (const m of Array.isArray(payload.missing) ? payload.missing : []) {
    if (isRecord(m) && text(m.what) !== "") missing.push({ id: text(m.id), what: text(m.what), fix: text(m.fix) });
  }
  const gpus = (Array.isArray(payload.gpus) ? payload.gpus : []).flatMap((g) => (isRecord(g) && text(g.name) !== "" ? [text(g.name)] : []));
  return {
    host: text(payload.host),
    ready: payload.ready === true,
    gpuReady: payload.gpu_ready === true,
    engines: strings(payload.engines),
    gpus,
    missing,
    confirm: text(payload.confirm),
  };
}

/** One line for a checked host: what it can do, in the words a person scans for. */
export function hostCheckLine(check: HostCheck): string {
  if (!check.ready) return check.missing.length > 0 ? `Not ready: ${check.missing[0].what}` : "Not ready";
  const gpu = check.gpuReady ? `GPU ready${check.gpus.length > 0 ? ` (${check.gpus[0].replace(/^NVIDIA /, "")})` : ""}` : "no GPU engines";
  return `Ready for OpenFOAM · ${gpu}`;
}

export function readUsage(payload: unknown): HostUsage | null {
  if (!isRecord(payload)) return null;
  return { jobs: num(payload.jobs_counted), wallHours: num(payload.wall_hours), gpuHours: num(payload.gpu_hours) };
}

/** "12 jobs · 3.4 h · GPU 2.1 h", or "No jobs recorded". */
export function usageLine(usage: HostUsage): string {
  if (usage.jobs === 0) return "No jobs recorded";
  const hours = (h: number): string => (h < 0.1 ? `${Math.round(h * 60)} min` : `${h.toFixed(1)} h`);
  return `${usage.jobs} job${usage.jobs === 1 ? "" : "s"} · ${hours(usage.wallHours)}${usage.gpuHours > 0 ? ` · GPU ${hours(usage.gpuHours)}` : ""}`;
}
