/**
 * What a run measured of the user's monitors, as its record (`user_monitors`) and `run.monitors` say it.
 *
 * Imports nothing, so `runApi.ts` (which every model imports) can read it without a cycle.
 */
export interface MonitorReading {
  name: string;
  label: string;
  unit: string;
  stop: boolean;
  afterRun: boolean;
  value: number | null;
  average: number | null;
  averaged: number;
  spread: number | null;
}

/** `user_monitors` of a run record, or the user's entries of `run.monitors`. */
export function readReadings(raw: unknown): MonitorReading[] {
  return (Array.isArray(raw) ? raw : [])
    .map(record)
    .filter((m) => text(m.name) !== "" && typeof m.label === "string")
    .map((m) => ({
      name: text(m.name).replace(/^monitor:/, ""),
      label: text(m.label),
      unit: text(m.unit),
      stop: m.stop === true,
      afterRun: m.after_run === true,
      value: num(m.value),
      average: num(m.average),
      averaged: num(m.averaged) ?? 0,
      spread: num(m.spread),
    }));
}

function record(raw: unknown): Record<string, unknown> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
}
function text(v: unknown): string {
  return typeof v === "string" ? v : "";
}
function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}
