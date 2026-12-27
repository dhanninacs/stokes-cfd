/**
 * Two fluids with a free surface, as the pages show them (ADR-0059): `fluids.status` read into words and the lines
 * that outline what is filled at the start, which of the region's parameters apply, and the readings of a finished
 * run (`run.phase_volume`, `results.liquid_level`). Pure: every number is the server's.
 */
import { outlineOf } from "./refineModel";

export const FREE_SURFACE_ENGINE = "of14.incompressibleVoF";
/** The same case on one GPU with gpuVoFFoam (ADR-0062 M4; `stokes/compile/two_phase.py` `GPU_ENGINE`). */
export const GPU_FREE_SURFACE_ENGINE = "gpu.vof";
/** Whether an engine id solves two fluids with a free surface (`stokes/compile/two_phase.py` `ENGINES`). */
export function isFreeSurfaceEngine(engine: unknown): boolean {
  return engine === FREE_SURFACE_ENGINE || engine === GPU_FREE_SURFACE_ENGINE;
}
/** The heavier fluid's share of a cell; its 0.5 surface is the free surface. */
export const PHASE_FIELD = "alpha.heavy";
export const SURFACE_VALUE = 0.5;

/** The region's parameters for two fluids, in the order a page lists them. */
export const TWO_FLUID_FIELDS: readonly string[] = [
  "second_material",
  "surface_tension",
  "contact_angle",
  "fill",
  "fill_with",
  "fill_level",
  "fill_centre",
  "fill_size",
  "fill_radius",
  "fill_axis",
  "fill_length",
  "fill_body",
];
/** The boundary parameters that only mean something with two fluids. */
export const TWO_FLUID_PARAMS: ReadonlySet<string> = new Set(["phase_fraction", "backflow_phase_fraction", "contact_angle"]);

/** What each filled shape reads (`stokes.run.two_phase.fill_of`). */
const FILL_FIELDS: Readonly<Record<string, readonly string[]>> = {
  level: ["fill_level"],
  box: ["fill_centre", "fill_size"],
  sphere: ["fill_centre", "fill_radius"],
  cylinder: ["fill_centre", "fill_radius", "fill_axis", "fill_length"],
  body: ["fill_body"],
  none: [],
};

export const FILL_WORDS: Readonly<Record<string, string>> = { level: "To a level", box: "Box", sphere: "Sphere", cylinder: "Cylinder", body: "Body", none: "Nothing else" };

/** The fields a fill of this shape needs on screen. */
export function fillFields(fill: string): readonly string[] {
  return FILL_FIELDS[fill] ?? [];
}

/** Whether a region's parameter applies: the two-fluid ones with that engine only, a shape's with that shape only. */
export function regionFieldApplies(name: string, params: Record<string, unknown>, twoFluids: boolean): boolean {
  if (!TWO_FLUID_FIELDS.includes(name)) return true;
  if (!twoFluids) return false;
  const shape = Object.values(FILL_FIELDS).some((fields) => fields.includes(name));
  return !shape || fillFields(String(params.fill ?? "level")).includes(name);
}

/** The region's parameters a first run needs; the angle and which fluid is inside wait under More. */
export function regionBasics(params: Record<string, unknown>): string[] {
  return ["second_material", "surface_tension", "fill", ...fillFields(String(params.fill ?? "level"))];
}

/** An option of the two fill lists in words. */
export function fillOptionLabel(name: string, value: string): string {
  if (name === "fill") return FILL_WORDS[value] ?? value;
  if (name === "fill_with") return value === "lighter" ? "The lighter fluid" : "The heavier fluid";
  return value;
}

export interface FluidFacts {
  name: string;
  density: number;
}

export interface FreeSurfaceStatus {
  on: boolean;
  region: string;
  heavier: FluidFacts | null;
  lighter: FluidFacts | null;
  /** What would stop the run, or "". */
  problem: string;
  /** The filled shape's outline, six numbers per segment (metres). */
  outline: readonly number[];
}

export const NO_STATUS: FreeSurfaceStatus = { on: false, region: "", heavier: null, lighter: null, problem: "", outline: [] };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function fluid(value: unknown): FluidFacts | null {
  return isRecord(value) && typeof value.name === "string" && typeof value.density === "number" ? { name: value.name.replaceAll("_", " "), density: value.density } : null;
}

/** The outline of a fill: a level as the edge of the surface with its two diagonals, a shape as its edges. */
export function fillOutline(fill: unknown): number[] {
  if (!isRecord(fill)) return [];
  if (fill.shape !== "level") return outlineOf(fill);
  const points = Array.isArray(fill.polygon) ? fill.polygon.filter((p): p is number[] => Array.isArray(p) && p.length === 3 && p.every((v) => typeof v === "number")) : [];
  const out = points.flatMap((p, i) => [...p, ...points[(i + 1) % points.length]!]);
  if (points.length === 4) out.push(...points[0]!, ...points[2]!, ...points[1]!, ...points[3]!);
  return out;
}

/** `fluids.status` (or the answer of `fluids.free_surface`), or the "off" status for anything else. */
export function readStatus(reply: unknown): FreeSurfaceStatus {
  if (!isRecord(reply) || reply.on !== true) return NO_STATUS;
  return {
    on: true,
    region: isRecord(reply.region) && typeof reply.region.id === "string" ? reply.region.id : "",
    heavier: fluid(reply.heavier),
    lighter: fluid(reply.lighter),
    problem: typeof reply.problem === "string" ? reply.problem : "",
    outline: fillOutline(reply.fill),
  };
}

/** Which fluid is which, in a few words. */
export function pairLine(status: FreeSurfaceStatus): string {
  return status.heavier !== null && status.lighter !== null ? `${status.heavier.name} under ${status.lighter.name}` : "";
}

/** The sentence behind it. */
export function pairTip(status: FreeSurfaceStatus): string {
  const { heavier, lighter } = status;
  if (heavier === null || lighter === null) return "";
  const said = (f: FluidFacts) => `${f.name} (${Number(f.density.toPrecision(4))} kg/m³)`;
  return `${said(heavier)} is the heavier fluid and ${said(lighter)} the lighter one, from their densities. The outline in the view is what is filled at the start.`;
}

/** `run.phase_volume` as the line a card shows, with its sentence; null until the run has written a step. */
export function volumeLine(reply: unknown): { text: string; tip: string; bad: boolean } | null {
  if (!isRecord(reply) || reply.state !== "ready" || typeof reply.text !== "string" || typeof reply.percent !== "number") return null;
  const bad = Math.abs(reply.percent) >= 1;
  return {
    text: reply.text.charAt(0).toUpperCase() + reply.text.slice(1),
    tip: bad
      ? "The run gained or lost fluid that no opening explains: use a smaller Max Courant at the surface, or smaller cells"
      : "The heavier fluid's volume since the start, less what came in and went out through the openings. It should stay far below 1 %",
    bad,
  };
}

/** A length as a person reads a level: millimetres below a metre. */
function lengthText(metres: number): string {
  return Math.abs(metres) < 1 ? `${Number((metres * 1000).toPrecision(4))} mm` : `${Number(metres.toPrecision(4))} m`;
}

/** `results.liquid_level` as the line under the control. */
export function levelLine(reply: unknown): { text: string; tip: string } {
  if (!isRecord(reply) || typeof reply.depth !== "number") return { text: "No reading", tip: "The server's answer about the level was not understood" };
  const name = typeof reply.fluid === "string" ? reply.fluid.replaceAll("_", " ") : "The fluid";
  if (reply.at === "dry") return { text: `No ${name} there`, tip: `None of ${name} is there at the time shown` };
  if (reply.at === "full" || typeof reply.level !== "number") return { text: "Full to the top", tip: `${name} reaches the top there` };
  const several = Array.isArray(reply.levels) && reply.levels.length > 1 ? ` The surface is crossed ${reply.levels.length} times; this is the highest.` : "";
  return {
    text: `${lengthText(reply.depth)} deep`,
    tip: `The surface is ${lengthText(reply.depth)} above the lowest point there, at a height of ${lengthText(reply.level)} against gravity.${several}`,
  };
}
