/**
 * Where a solve starts (ADR-0022 addendum 2026-12-15): the choices of the one "Start from" list, the settings'
 * starting fields first and then the finished runs.
 *
 * A setting is the project's (`solve.configure`, undoable). A run is this press's only: it goes with the next
 * `run.start` as `start_from` and the list then falls back to the setting.
 *
 * Import rule: no React, no store, no DOM.
 */
import type { RunSummary } from "./runApi";

/** The settings' choices, in the order the list shows them. */
export const START_CHOICES: readonly { value: string; label: string; tip: string }[] = [
  { value: "rest", label: "At rest", tip: "No flow and zero gauge pressure everywhere." },
  { value: "inlets", label: "From the inlets", tip: "The inlets' mean velocity and temperature and the outlets' pressure, everywhere." },
  { value: "potential", label: "Potential flow", tip: "The frictionless flow through the openings, solved first." },
  { value: "values", label: "Values…", tip: "A velocity, a pressure and a temperature you give." },
];

/** The one engine that can read `potentialFoam`'s flow. */
const POTENTIAL_ENGINE = "of14.incompressibleFluid";

/** Why a starting field cannot be chosen with this engine, or "". */
export function startRefusal(value: string, engine: string): string {
  if (value === "potential" && engine !== "" && engine !== POTENTIAL_ENGINE) return "Only the OpenFOAM incompressible solver starts from it.";
  return "";
}

/** The runs a new one can start from: finished solves, newest first. */
export function startRuns(runs: readonly RunSummary[]): RunSummary[] {
  return runs.filter((run) => (run.state === "done" || run.state === "done_unconverged") && (run.kind ?? "simulation") === "simulation");
}

/** A run in the list: its name and how far it got. */
export function startRunLabel(run: RunSummary): string {
  const reached = run.transient === true ? `${Number((run.simTime ?? 0).toPrecision(3))} s` : `${run.iterations} iterations`;
  return `${run.name !== "" ? run.name : run.id} · ${reached}`;
}

/** The list's value for a run, told apart from a setting's. */
export const RUN_PREFIX = "run:";

/** What the list shows: the chosen run while it is still a finished one, else the setting. */
export function startValue(setting: unknown, startFrom: string, runs: readonly RunSummary[]): string {
  if (startFrom !== "" && startRuns(runs).some((run) => run.id === startFrom)) return `${RUN_PREFIX}${startFrom}`;
  return typeof setting === "string" && setting !== "" ? setting : "rest";
}

/** The fields "Values…" asks for; the temperature only while one is solved. */
export function startFields(energy: boolean): string[] {
  return ["start_velocity_x", "start_velocity_y", "start_velocity_z", "start_pressure", ...(energy ? ["initial_temperature"] : [])];
}
