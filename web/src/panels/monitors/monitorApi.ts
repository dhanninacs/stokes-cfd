/**
 * The user's monitors (ADR-0023 addendum 2026-12-15) as the interface reads and writes them: the shapes of
 * `monitor.list` and of a run's readings, the form's draft and the command parameters it becomes, the one-press
 * monitors of the Guided card, and the numbers as text, as a table and as CSV.
 *
 * Pure: no React, no store. Every check that decides something is the server's (`monitor.create` refuses with a
 * sentence); this file only lays out what it says. Lengths are shown in millimetres and sent as quantities
 * (`"5 [mm]"`), so a value a person types always carries its unit.
 */
import { formatMonitor } from "../monitorsModel";
import type { MonitorReading } from "./readings";

// ---------------------------------------------------------------------------------------------- the model's monitors
export type MonitorKind = "point" | "surface" | "volume" | "force";
export interface NamedRef {
  id: string;
  name: string;
}
export interface UserMonitor {
  id: string;
  name: string;
  kind: MonitorKind;
  field: string;
  operation: string;
  boundaries: NamedRef[];
  against: NamedRef[];
  region: NamedRef | null;
  /** Metres. */
  position: number[];
  quantity: string;
  part: string;
  direction: number[];
  centre: number[];
  referenceVelocity: number;
  referenceArea: number;
  referenceLength: number;
  referenceDensity: number;
  stop: boolean;
  tolerance: number;
  window: number;
  /** What must change before it can be measured, or "". */
  problem: string;
}
export interface MonitorList {
  monitors: UserMonitor[];
  fields: { name: string; unit: string }[];
  stopRule: "any" | "watched" | "all";
  /** False for an engine whose monitors are read on the final fields only. */
  duringRun: boolean;
  canStop: boolean;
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
function list(v: unknown): unknown[] {
  return Array.isArray(v) ? v : [];
}
function refs(v: unknown): NamedRef[] {
  return list(v).map((r) => ({ id: text(record(r).id), name: text(record(r).name) }));
}
function three(v: unknown, otherwise: number[]): number[] {
  const n = list(v).map(num);
  return n.length === 3 && n.every((x) => x !== null) ? (n as number[]) : otherwise;
}

const KINDS: readonly string[] = ["point", "surface", "volume", "force"];

export function readMonitorList(raw: unknown): MonitorList {
  const r = record(raw);
  return {
    monitors: list(r.monitors)
      .map(record)
      .filter((m) => text(m.id) !== "" && KINDS.includes(text(m.kind)))
      .map((m) => ({
        id: text(m.id),
        name: text(m.name),
        kind: text(m.kind) as MonitorKind,
        field: text(m.field),
        operation: text(m.operation),
        boundaries: refs(m.boundaries),
        against: refs(m.against),
        region: text(record(m.region).id) !== "" ? { id: text(record(m.region).id), name: text(record(m.region).name) } : null,
        position: three(m.position, [0, 0, 0]),
        quantity: text(m.quantity),
        part: text(m.part),
        direction: three(m.direction, [1, 0, 0]),
        centre: three(m.centre, [0, 0, 0]),
        referenceVelocity: num(m.reference_velocity) ?? 0,
        referenceArea: num(m.reference_area) ?? 0,
        referenceLength: num(m.reference_length) ?? 0,
        referenceDensity: num(m.reference_density) ?? 0,
        stop: m.stop === true,
        tolerance: num(m.tolerance) ?? 1e-3,
        window: num(m.window) ?? 50,
        problem: text(m.problem),
      })),
    fields: list(r.fields).map((f) => ({ name: text(record(f).name), unit: text(record(f).unit) })),
    stopRule: r.stop_rule === "all" || r.stop_rule === "watched" ? r.stop_rule : "any",
    duringRun: r.during_run !== false,
    canStop: r.can_stop === true,
  };
}

// ---------------------------------------------------------------------------------------------- words
export const KIND_WORDS: Record<MonitorKind, string> = { point: "Point", surface: "Surface", volume: "Volume", force: "Force" };
export const SURFACE_WORDS: Record<string, string> = {
  area_average: "Average",
  mass_average: "Flow-weighted average",
  min: "Minimum",
  max: "Maximum",
  integral: "Integral",
  flow_rate: "Flow rate",
  difference: "Difference",
};
export const VOLUME_WORDS: Record<string, string> = { average: "Average", min: "Minimum", max: "Maximum" };
export const QUANTITY_WORDS: Record<string, string> = { force: "Force", moment: "Moment", force_coefficient: "Force coefficient", moment_coefficient: "Moment coefficient" };
export const PART_WORDS: Record<string, string> = { total: "Total", pressure: "Pressure", viscous: "Viscous" };

/** A field's name in the picker, with its unit: "Speed (m/s)", "k (m²/s²)". */
export function fieldText(name: string, unit: string): string {
  const word = { p: "Pressure", U_mag: "Speed", T: "Temperature", U_x: "Velocity x", U_y: "Velocity y", U_z: "Velocity z" }[name] ?? name;
  return unit === "" ? word : `${word} (${unitText(unit)})`;
}

/** OpenFOAM's compact unit with raised powers: `m3/s` is `m³/s`. */
export function unitText(unit: string): string {
  return unit.replace(/(?<=[A-Za-z])2/g, "²").replace(/(?<=[A-Za-z])3/g, "³");
}

/** A monitor's line in a list: "Pressure drop · inlet to outlet", "Force · walls". */
export function monitorWords(m: Pick<UserMonitor, "kind" | "field" | "operation" | "boundaries" | "against" | "quantity" | "part" | "region">): string {
  const where = (r: readonly NamedRef[]) => (r.length > 2 ? `${r[0]!.name} and ${r.length - 1} more` : r.map((b) => b.name || "deleted").join(", "));
  const field = fieldText(m.field, "");
  if (m.kind === "point") return `${field} at a point`;
  if (m.kind === "force") {
    const word = QUANTITY_WORDS[m.quantity] ?? "Force";
    return `${m.part === "total" ? word : `${PART_WORDS[m.part] ?? ""} ${word.toLowerCase()}`} · ${where(m.boundaries)}`;
  }
  if (m.kind === "volume") return `${VOLUME_WORDS[m.operation] ?? ""} ${field.toLowerCase()} · ${m.region?.name ?? "fluid"}`;
  if (m.operation === "flow_rate") return `Flow rate · ${where(m.boundaries)}`;
  if (m.operation === "difference") return `${m.field === "p" ? "Pressure drop" : `${field} difference`} · ${where(m.boundaries)} to ${where(m.against)}`;
  return `${SURFACE_WORDS[m.operation] ?? ""} ${field.toLowerCase()} · ${where(m.boundaries)}`;
}

// ---------------------------------------------------------------------------------------------- the form
/** The editor's own state: text as typed, so a half-typed number is never a value. */
export interface MonitorDraft {
  kind: MonitorKind;
  name: string;
  field: string;
  operation: string;
  boundaries: string[];
  against: string[];
  region: string;
  position: [string, string, string];
  quantity: string;
  part: string;
  direction: [string, string, string];
  centre: [string, string, string];
  velocity: string;
  area: string;
  length: string;
  density: string;
  stop: boolean;
  tolerance: string;
  window: string;
}

export function emptyDraft(kind: MonitorKind): MonitorDraft {
  return {
    kind,
    name: "",
    field: "p",
    operation: kind === "volume" ? "average" : "area_average",
    boundaries: [],
    against: [],
    region: "",
    position: ["", "", ""],
    quantity: "force",
    part: "total",
    direction: ["1", "0", "0"],
    centre: ["0", "0", "0"],
    velocity: "",
    area: "",
    length: "",
    density: "",
    stop: false,
    tolerance: "1e-3",
    window: "50",
  };
}

function tidy(n: number): string {
  return String(Number(n.toPrecision(8)));
}
const mm = (metres: number): string => tidy(metres * 1000);
const given = (n: number, scale = 1): string => (n > 0 ? tidy(n * scale) : "");
function triple(values: readonly number[], show: (n: number) => string): [string, string, string] {
  return [show(values[0] ?? 0), show(values[1] ?? 0), show(values[2] ?? 0)];
}

export function draftOf(m: UserMonitor): MonitorDraft {
  return {
    kind: m.kind,
    name: m.name,
    field: m.field,
    operation: m.operation,
    boundaries: m.boundaries.map((b) => b.id),
    against: m.against.map((b) => b.id),
    region: m.region?.id ?? "",
    position: triple(m.position, mm),
    quantity: m.quantity,
    part: m.part,
    direction: triple(m.direction, tidy),
    centre: triple(m.centre, mm),
    velocity: given(m.referenceVelocity),
    area: given(m.referenceArea, 1e6),
    length: given(m.referenceLength, 1000),
    density: given(m.referenceDensity),
    stop: m.stop,
    tolerance: m.tolerance.toExponential().replace(/\.?0+e/, "e").replace("e+", "e"),
    window: String(m.window),
  };
}

/** A typed value as a quantity: a bare number takes `unit`, text that already has a unit goes as it is. */
export function quantity(typed: string, unit: string): string | null {
  const t = typed.trim();
  if (t === "") return null;
  return Number.isFinite(Number(t)) ? `${t} [${unit}]` : t;
}

/**
 * The parameters of `monitor.create` (or `monitor.set`) for a draft: only what its kind uses. A box left empty or a
 * number that does not read is answered as an error here, because there is nothing to send.
 */
export function draftParams(d: MonitorDraft): { params: Record<string, unknown> } | { error: string } {
  const out: Record<string, unknown> = { kind: d.kind };
  if (d.name.trim() !== "") out.name = d.name.trim();
  const needsField = d.kind !== "force" && !(d.kind === "surface" && d.operation === "flow_rate");
  if (needsField) out.field = d.field;
  if (d.kind === "surface" || d.kind === "volume") out.operation = d.operation;
  if (d.kind === "surface" || d.kind === "force") out.boundaries = d.boundaries;
  if (d.kind === "surface" && d.operation === "difference") out.against = d.against;
  if (d.kind === "volume") out.region = d.region === "" ? null : d.region;
  if (d.kind === "point") {
    const at = d.position.map((t) => quantity(t, "mm"));
    if (at.some((v) => v === null)) return { error: "Give the point's x, y and z, or pick it in the view." };
    out.position = at;
  }
  if (d.kind === "force") {
    const axis = d.direction.map((t) => (t.trim() === "" ? NaN : Number(t)));
    if (axis.some((v) => !Number.isFinite(v))) return { error: "The direction is three numbers, such as 1, 0, 0." };
    Object.assign(out, { quantity: d.quantity, part: d.part, direction: axis });
    if (d.quantity.startsWith("moment")) {
      const centre = d.centre.map((t) => quantity(t, "mm"));
      if (centre.some((v) => v === null)) return { error: "Give the moment centre's x, y and z." };
      out.centre = centre;
    }
    if (d.quantity.endsWith("_coefficient")) {
      out.reference_velocity = quantity(d.velocity, "m/s") ?? 0;
      out.reference_area = quantity(d.area, "mm^2") ?? 0;
      out.reference_length = quantity(d.length, "mm") ?? 0;
      out.reference_density = quantity(d.density, "kg/m^3") ?? 0;
    }
  }
  out.stop = d.stop;
  const window = Number(d.window);
  if (!Number.isInteger(window)) return { error: "The window is a whole number of iterations." };
  out.window = window;
  const tolerance = Number(d.tolerance);
  if (d.tolerance.trim() === "" || !Number.isFinite(tolerance)) return { error: "The tolerance is a number, such as 1e-3." };
  out.tolerance = tolerance;
  return { params: out };
}

// ---------------------------------------------------------------------------------------------- one press (Guided)
export interface BoundaryRef extends NamedRef {
  kind: string;
  /** The region's path: one monitor never spans two. */
  region: string;
}
export interface QuickMonitor {
  key: string;
  label: string;
  /** Why it cannot be added to this set-up, or null. */
  why: string | null;
  params: Record<string, unknown>;
}

const isInlet = (b: BoundaryRef) => b.kind.endsWith("_inlet");
const isOutlet = (b: BoundaryRef) => b.kind === "pressure_outlet";

/** The monitors most runs want, each one press: for every region with openings, its drop, temperature and flow, and the force on its walls. */
export function quickMonitors(boundaries: readonly BoundaryRef[], energy: boolean): QuickMonitor[] {
  const regions = [...new Set(boundaries.map((b) => b.region))];
  const many = regions.length > 1;
  const out: QuickMonitor[] = [];
  for (const region of regions.length > 0 ? regions : [""]) {
    const own = boundaries.filter((b) => b.region === region);
    const ids = (pick: (b: BoundaryRef) => boolean) => own.filter(pick).map((b) => b.id);
    const inlets = ids(isInlet);
    const outlets = ids(isOutlet);
    const walls = ids((b) => b.kind === "wall");
    const tail = many ? ` · ${region.split("/").pop() ?? ""}` : "";
    const open = inlets.length > 0 && outlets.length > 0 ? null : "It needs an inlet and an outlet";
    out.push(
      { key: `drop${region}`, label: `Pressure drop${tail}`, why: open, params: { kind: "surface", operation: "difference", field: "p", boundaries: inlets, against: outlets } },
      {
        key: `temperature${region}`,
        label: `Outlet temperature${tail}`,
        why: !energy ? "It needs the energy equation" : outlets.length > 0 ? null : "It needs an outlet",
        params: { kind: "surface", operation: "mass_average", field: "T", boundaries: outlets },
      },
      { key: `flow${region}`, label: `Outlet flow${tail}`, why: outlets.length > 0 ? null : "It needs an outlet", params: { kind: "surface", operation: "flow_rate", boundaries: outlets } },
      { key: `force${region}`, label: `Force on walls${tail}`, why: walls.length > 0 ? null : "It needs a wall", params: { kind: "force", boundaries: walls, direction: [1, 0, 0] } },
    );
  }
  return out;
}

// ---------------------------------------------------------------------------------------------- what a run measured
export { readReadings, type MonitorReading } from "./readings";

export interface MonitorSeries {
  label: string;
  unit: string;
  x: number[];
  y: number[];
}

/** `run.monitor`'s answer for a user's monitor; null for a payload that is not one. */
export function readSeries(raw: unknown): MonitorSeries | null {
  const r = record(raw);
  const values = record(r.values);
  const x = list(values.Time).map(num);
  const y = list(values.value).map(num);
  if (x.length !== y.length || x.some((v) => v === null) || y.some((v) => v === null)) return null;
  return { label: text(r.label), unit: text(r.unit), x: x as number[], y: y as number[] };
}

/** "0.01067 Pa", or "-" for a monitor that has no value. */
/** " ±0.7 %": how far a number still swings about its average, from a tenth of a per cent on; else "". */
export function swingText(r: { average: number | null; spread: number | null }): string {
  const half = r.average === null || r.average === 0 ? 0 : (50 * (r.spread ?? 0)) / Math.abs(r.average);
  return half < 0.1 ? "" : ` ±${half < 10 ? half.toFixed(1) : Math.round(half)} %`;
}

export function valueText(value: number | null, unit: string): string {
  const shown = formatMonitor(value);
  return value === null || unit === "" ? shown : `${shown} ${unitText(unit)}`;
}

export function readingsText(readings: readonly MonitorReading[]): string {
  const head = ["monitor", "value", "average", "over", "unit"].join("\t");
  return [head, ...readings.map((r) => [r.name, formatMonitor(r.value), formatMonitor(r.average), r.averaged, r.unit].join("\t"))].join("\n") + "\n";
}

const exact = (v: number | null): string => (v === null ? "" : String(v));

/** The readings as CSV, full precision; the label is quoted because a person wrote the names in it. */
export function readingsCsv(readings: readonly MonitorReading[]): string {
  const head = "monitor,measures,value,average,averaged_over,unit";
  return [head, ...readings.map((r) => [r.name, `"${r.label.replace(/"/g, '""')}"`, exact(r.value), exact(r.average), r.averaged, r.unit].join(","))].join("\n") + "\n";
}

// ---------------------------------------------------------------------------------------------- the forces on walls
export interface WallForce {
  name: string;
  pressure: number[];
  viscous: number[];
  total: number[];
}
export interface ForcesAnswer {
  reading: boolean;
  walls: WallForce[];
  total: WallForce | null;
}

function wall(raw: unknown): WallForce {
  const r = record(raw);
  return { name: text(r.name), pressure: three(r.pressure, [0, 0, 0]), viscous: three(r.viscous, [0, 0, 0]), total: three(r.total, [0, 0, 0]) };
}

export function readForces(raw: unknown): ForcesAnswer {
  const r = record(raw);
  return { reading: r.state === "reading", walls: list(r.walls).map(wall), total: r.total === undefined ? null : wall(r.total) };
}

/** The forces as CSV: one row per wall and part, N. */
export function forcesCsv(f: ForcesAnswer): string {
  const rows = [...f.walls, ...(f.total !== null ? [f.total] : [])];
  const lines = rows.flatMap((w) => (["pressure", "viscous", "total"] as const).map((part) => [w.name, part, ...w[part]].join(",")));
  return ["wall,part,Fx_N,Fy_N,Fz_N", ...lines].join("\n") + "\n";
}
