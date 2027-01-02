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
  { value: "automatic", label: "Automatic", tip: "The quickest safe start for the case: potential flow through given openings, a few iterations of a thicker fluid for natural convection in a closed space, else at rest." },
  { value: "rest", label: "At rest", tip: "No flow and zero gauge pressure everywhere." },
  { value: "inlets", label: "From the inlets", tip: "The inlets' mean velocity and temperature and the outlets' pressure, everywhere. It can blow up in a duct that turns." },
  { value: "potential", label: "Potential flow", tip: "The frictionless flow through the openings, solved first." },
  { value: "coarse", label: "A quick coarse run", tip: "Cells twice as large are meshed and solved first, and this run starts from their flow. It can save time on a large steady run whose flow turns or separates; a straight duct is quicker from Automatic." },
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
  return typeof setting === "string" && setting !== "" ? setting : "automatic";
}

/** The fields "Values…" asks for; the temperature only while one is solved. */
export function startFields(energy: boolean): string[] {
  return ["start_velocity_x", "start_velocity_y", "start_velocity_z", "start_pressure", ...(energy ? ["initial_temperature"] : [])];
}

/** What comes home from another computer once a run has ended (`bring_back`); a run on this one ignores it. */
export const BRING_CHOICES: readonly { value: string; label: string }[] = [
  { value: "results", label: "The results" },
  { value: "latest", label: "The case, last time" },
  { value: "all", label: "The case, every time" },
];

export const BRING_TIP =
  "For a run on another computer. Results are always fetched. The whole OpenFOAM case stays there unless you choose it here; it then goes into the project's brought-back folder. A cloud machine is destroyed with what was not fetched.";
