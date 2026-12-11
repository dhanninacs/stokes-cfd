/**
 * Fast mode's rules on the client (ADR-0047): reading `fast.status` and `fast.frame`, and the words
 * the panel shows. Kept apart from the components so they are tested without a DOM. The client
 * computes no physics (ADR-0013): every number here is the server's, only formatted (a kinematic
 * pressure times the density the server sent is a change of unit, as the results legend makes it).
 */

/** The scene source of the shown plane (`viewport/fastLayer.ts` draws it, `fitTargets.ts` knows it by name). */
export const FAST_SOURCE = "mesh:fast";

/** True while the status says a preview is starting or stepping. */
export function previewRuns(state: string | undefined): boolean {
  return state === "running" || state === "starting";
}

/** The values the shown plane can be coloured by (`/api/fast/field?field=`). */
export const FAST_FIELDS = [
  { id: "U", label: "Velocity", units: "m/s" },
  { id: "p", label: "Pressure", units: "Pa" },
  { id: "Ux", label: "Velocity x", units: "m/s" },
  { id: "Uy", label: "Velocity y", units: "m/s" },
  { id: "Uz", label: "Velocity z", units: "m/s" },
  { id: "T", label: "Temperature", units: "K" },
] as const;
/** A value the plane can be coloured by: one of `FAST_FIELDS`, or a reacting preview's mixture fraction (`Z`) or species (`H2O`, `OH`...). */
export type FastField = string;
export interface FastFieldDef {
  id: string;
  label: string;
  units: string;
}

/** The reacting preview (ADR-0047 addendum 11): a strained laminar flamelet (or equilibrium) by mixture fraction. */
export interface FastReacting {
  zSt: number;
  peak: number;
  species: string[];
  model: string;
  /** The strain the table's counter-flow flame was solved at, 1/s; 0 for an equilibrium table. */
  strain: number;
  leftOut: string[];
}

/** The values a preview offers: the temperature only when it solves one; a reacting preview adds the mixture fraction and its species. */
export function fieldsFor(thermal: boolean, reacting: FastReacting | null = null): readonly FastFieldDef[] {
  const base: FastFieldDef[] = thermal ? [...FAST_FIELDS] : FAST_FIELDS.filter((f) => f.id !== "T");
  if (reacting === null) return base;
  return [...base, { id: "Z", label: "Mixture fraction", units: "–" }, ...reacting.species.map((s) => ({ id: s, label: `${s} mass fraction`, units: "–" }))];
}

/** The status line of a reacting preview: what it is and how hot it burns. */
export function reactingLine(reacting: FastReacting | null): string {
  if (reacting === null) return "";
  const peak = Math.round(reacting.peak);
  if (reacting.strain > 0) return `Strained flamelet (${Math.round(reacting.strain)} 1/s), up to ${peak} K`;
  if (reacting.model.includes("extinguished")) return `Equilibrium flame (it would not burn at the case's strain), up to ${peak} K`;
  return `Equilibrium flame, up to ${peak} K`;
}

function readReacting(data: unknown): FastReacting | null {
  if (data === null || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  const strings = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  return {
    zSt: typeof d.z_st === "number" ? d.z_st : 0,
    peak: typeof d.peak_temperature === "number" ? d.peak_temperature : 0,
    species: strings(d.species),
    model: typeof d.model === "string" ? d.model : "",
    strain: typeof d.strain === "number" ? d.strain : 0,
    leftOut: strings(d.left_out),
  };
}

/** The closures of a turbulent preview (`fast.configure`'s `turbulence`). */
export const TURBULENCE = [
  { value: "auto", label: "Automatic (follows the solve's model)" },
  { value: "shear_improved", label: "Shear-improved (laminar-safe)" },
  { value: "smagorinsky", label: "Smagorinsky (smoothest)" },
  { value: "wale", label: "WALE (laminar-safe)" },
  { value: "vreman", label: "Vreman (laminar-safe)" },
  { value: "spalart_allmaras", label: "Spalart-Allmaras (RANS)" },
] as const;

/** The turbulent preview's wall model (`fast.start`'s and `fast.configure`'s `wall_model`): Spalding's wall function. */
export const WALL_MODELS = [
  { value: "auto", label: "Automatic (wall function, dropped if unstable)" },
  { value: "spalding", label: "Spalding wall function" },
  { value: "off", label: "Off (walls resolved)" },
] as const;

/** How a preview keeps its numbers (`fast.start`'s `storage`): 16 bits halve the memory of a fine lattice. */
export const STORAGES = [
  { value: "f32", label: "32-bit" },
  { value: "f16", label: "16-bit (half the memory)" },
] as const;

/** One adapter `fast.check` lists: a GPU, or the CPU through the system's software adapter. */
export interface FastAdapter {
  id: string;
  name: string;
  kind: string;
  software: boolean;
}

/** What `fast.check` answers: whether Fast mode runs here, on what, and which device to offer first. */
export interface FastCheck {
  ok: boolean;
  /** Why it cannot run at all, or "". */
  why: string;
  /** The GPU a run takes by default (`gpu`), or null when there is none. */
  gpu: FastAdapter | null;
  /** Why there is no usable GPU, when the CPU is offered instead; "" otherwise. */
  gpuWhy: string;
  devices: FastAdapter[];
  /** `gpu`, or `cpu` on a computer without a usable GPU. */
  preferred: string;
  /** Where Confirm can solve (ADR-0050): the GPU once a Python is set up in Settings > Compute. */
  confirm: { gpu: boolean; cpuMax: number; gpuMax: number };
}

function readAdapter(data: unknown): FastAdapter | null {
  if (data === null || typeof data !== "object") return null;
  const a = data as Record<string, unknown>;
  if (typeof a.name !== "string") return null;
  return { id: typeof a.id === "string" ? a.id : "", name: a.name.trim(), kind: typeof a.kind === "string" ? a.kind : "", software: a.software === true };
}

const messageOf = (e: unknown): string => (e !== null && typeof e === "object" && typeof (e as { message?: unknown }).message === "string" ? (e as { message: string }).message : "");

/** `fast.check`'s answer, read defensively. */
export function readCheck(data: unknown): FastCheck {
  const d = data !== null && typeof data === "object" ? (data as Record<string, unknown>) : {};
  const devices = Array.isArray(d.devices) ? d.devices.map(readAdapter).filter((a): a is FastAdapter => a !== null) : [];
  return {
    ok: d.available === true,
    why: messageOf(d.error),
    gpu: readAdapter(d.adapter),
    gpuWhy: messageOf(d.gpu_error),
    devices,
    preferred: d.default === "cpu" ? "cpu" : "gpu",
    confirm: readConfirmCheck(d.confirm),
  };
}

function readConfirmCheck(data: unknown): FastCheck["confirm"] {
  const d = data !== null && typeof data === "object" ? (data as Record<string, unknown>) : {};
  return { gpu: d.gpu === true, cpuMax: typeof d.cpu_max === "number" ? d.cpu_max : 0, gpuMax: typeof d.gpu_max === "number" ? d.gpu_max : 0 };
}

/** Confirm's backend choices (ADR-0050): Auto, the GPU (offered once set up), the CPU (small lattices). */
export function confirmBackends(check: FastCheck | null): { value: string; label: string; disabled: boolean; title: string }[] {
  const gpu = check?.confirm.gpu === true;
  const cpuMax = check?.confirm.cpuMax ?? 0;
  const gpuMax = check?.confirm.gpuMax ?? 0;
  const count = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : `${Math.round(n / 1e3)} k`);
  return [
    { value: "auto", label: gpu ? "Auto (GPU)" : "Auto (CPU)", disabled: false, title: "The GPU when it is set up, else the CPU" },
    {
      value: "gpu",
      label: gpu ? "GPU · cuDSS" : "GPU · set up in Settings",
      disabled: !gpu,
      title: gpu ? `Up to ${count(gpuMax)} unknowns` : "Name a Python with CuPy and nvmath-python in Settings > Compute",
    },
    { value: "cpu", label: "CPU · small lattices", disabled: false, title: `Up to ${count(cpuMax)} unknowns; slow above about 100 k` },
  ];
}

/**
 * The Hardware choices: the default GPU first (`gpu`), every other GPU by its id, then the CPU (`cpu`). Only what
 * the computer has; a computer without a usable GPU offers the CPU alone.
 */
export function hardwareChoices(check: FastCheck): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = [];
  if (check.gpu !== null) out.push({ value: "gpu", label: `GPU · ${check.gpu.name}` });
  for (const device of check.devices) {
    if (device.software) continue;
    if (check.gpu !== null && device.name === check.gpu.name) continue;
    out.push({ value: device.id, label: `${device.kind === "IntegratedGPU" ? "Integrated GPU" : "GPU"} · ${device.name}` });
  }
  if (check.devices.some((device) => device.software)) out.push({ value: "cpu", label: "CPU · slower, keep the fidelity low" });
  return out;
}

/** One fluid body's figures, as the Results stage's Streams table has them for a solved case. */
export interface FastStream {
  name: string;
  /** kg/s */
  massFlow: number;
  /** Pa, or null with no inlet or outlet. */
  dp: number | null;
  /** K, or null when the temperature is not solved. */
  tIn: number | null;
  tOut: number | null;
  /** W gained by the stream, or null. */
  heat: number | null;
}

/** Fidelity 1 to 5, with the cells across the fluid's smallest side each one means. */
export const FIDELITIES = [
  { value: 1, label: "1 · quickest · 24 cells across" },
  { value: 2, label: "2 · 32 cells across" },
  { value: 3, label: "3 · 48 cells across" },
  { value: 4, label: "4 · 64 cells across" },
  { value: 5, label: "5 · finest · 96 cells across" },
] as const;

/** `fast.configure`'s `axis` for the automatic plane. */
export const AUTOMATIC_PLANE = -1;

/** The shown plane's normal: automatic (the fluid box's shortest side) or one axis. */
export const PLANES = [
  { value: AUTOMATIC_PLANE, label: "Automatic" },
  { value: 0, label: "Normal to x" },
  { value: 1, label: "Normal to y" },
  { value: 2, label: "Normal to z" },
] as const;

export interface FastFrame {
  step: number;
  mlups: number;
  dp: number;
  dpPa: number;
  inletSpeed: number;
  /** Volume flow in through the inlets and out through the outlets, m³/s. */
  flowIn: number;
  flowOut: number;
  /** Outflow less inflow, as a share of the inflow. */
  imbalance: number;
  guard: number;
  /** The frame is not valid: the lattice went NaN or shows a sign of a runaway (`stokes.fast.health`). */
  unstable: boolean;
  /** Which sign: "not_finite", "density", "guard", "imbalance", or "". */
  instability: string;
  steady: boolean;
  restrictive: boolean;
  geometryVersion: number;
  axis: number;
  plane: number;
  vertices: number;
  /** One entry per fluid body. */
  streams: FastStream[];
  /** The sum of the streams' heats, W, or null without a temperature. */
  heatBalance: number | null;
  /** The lattice steps slowly because the flow is steady. */
  holding: boolean;
  /** The flow is steady and the temperature takes several steps to each of its. */
  catchingUp: boolean;
  /** The run is on the coarse lattice of a warm start. */
  warming: boolean;
  /** The fidelity of the lattice this one took its flow from, until it is steady; null from rest. */
  warmedFrom: number | null;
  /** The fidelity of the grid the frame was sampled on and its fluid cells; null from an older server, or before they are counted. */
  fidelity: number | null;
  fluidCells: number | null;
}

/** The lattice's box along one axis, for the plane's position: where it starts, its cell size and count. */
export interface FastSpan {
  origin: number;
  cell: number;
  count: number;
}

/** What `turbulence: auto` follows: the solve's model and the preview's, with the status line that names both. */
export interface FastFollowing {
  solveModel: string;
  /** The closure the preview takes from it, or null for the lattice's own choice. */
  closure: string | null;
  /** True when the preview's model is the solve's own. */
  same: boolean;
  /** True when the solve's model is one the preview does not model. */
  refused: boolean;
  note: string;
  /** False when a closure was chosen by hand, which wins. */
  active: boolean;
}

function readFollowing(raw: unknown): FastFollowing | null {
  if (raw === null || typeof raw !== "object") return null;
  const d = raw as Record<string, unknown>;
  return {
    solveModel: typeof d.solve_model === "string" ? d.solve_model : "",
    closure: typeof d.closure === "string" ? d.closure : null,
    same: d.same === true,
    refused: d.refused === true,
    note: typeof d.note === "string" ? d.note : "",
    active: d.active === true,
  };
}

export interface FastStatus {
  state: "off" | "starting" | "running" | "stopped" | "failed";
  /** The fidelity the grid has, which is the asked-for one or a higher one. */
  fidelity: number | null;
  /** The fidelity asked for. */
  requested: number | null;
  cells: number | null;
  fluidCells: number | null;
  /** The cell cap made the cells larger than the fidelity asks. */
  coarsened: boolean;
  les: boolean;
  cellReynolds: number | null;
  /** The fluid's density, kg/m³: what turns the plane's kinematic pressure into pascals. */
  density: number | null;
  /** True while the shown plane is the automatic one. */
  automaticPlane: boolean;
  /** The bodies previewed: the fluids, then the solids. */
  zones: { name: string; kind: string }[];
  /** The temperature is solved. */
  thermal: boolean;
  /** The reacting preview's flame, or null for a flow without one. */
  reacting: FastReacting | null;
  /** Boundaries whose values vary in time, which the steady preview holds at their time-mean. */
  timeMeans: string[];
  /** Each fluid's cells across its passages (its hydraulic diameter in cells). */
  resolution: { name: string; cellsAcross: number }[];
  /** The closure asked for (`auto` or one of them) and the one in use. */
  turbulence: string;
  closure: string;
  /** What the solve's turbulence model maps to when `turbulence` is `auto`; null before there is a case. */
  following: FastFollowing | null;
  /** Why the closure in use is not the one `following` names ("Spalart-Allmaras went unstable here; ..."); "" when it is. */
  closureNote: string;
  /** The wall model asked for (`auto`, `spalding` or `off`) and the one in force (`off` on a laminar preview). */
  wallModel: string;
  wall: string;
  /** How the populations are kept (`f32` or `f16`), and whether a fine lattice starts from a coarser one. */
  storage: string;
  warmStart: boolean;
  /** The hardware asked for (`gpu`, `cpu` or an adapter's id) and whether the adapter running it is the CPU. */
  device: string;
  software: boolean;
  /** A coarse lattice is running first; the asked-for one starts from its solution. */
  warming: boolean;
  /** The lattice's box per axis (x, y, z), or null before there is a grid. */
  spans: FastSpan[] | null;
  adapter: string;
  error: string;
  frame: FastFrame | null;
  /** Confirm (ADR-0050): the steady laminar solve on the preview's cells, and how it went. */
  confirm: FastConfirm;
}

/** One figure of one stream, as the preview and Confirm have it. */
export interface ConfirmRow {
  stream: string;
  figure: string;
  preview: number;
  confirm: number;
  /** The preview's difference from Confirm, as a share of Confirm's; null when Confirm's is 0. */
  difference: number | null;
}

export interface FastConfirm {
  state: "off" | "running" | "done" | "stopped" | "failed";
  /** `gpu` or `cpu`. */
  backend: string;
  /** The Picard step reached while running, and the last change of the largest velocity. */
  step: number;
  change: number | null;
  unknowns: number;
  /** When done: the steps taken, whether they converged, the seconds the solve took. */
  steps: number;
  converged: boolean;
  seconds: number | null;
  rows: ConfirmRow[];
  notes: string[];
  error: string;
}

const num = (v: unknown, fallback = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : fallback);

const orNull = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

function readStreams(data: unknown): FastStream[] {
  if (!Array.isArray(data)) return [];
  return data
    .filter((s): s is Record<string, unknown> => s !== null && typeof s === "object")
    .map((s) => ({ name: typeof s.name === "string" ? s.name : "", massFlow: num(s.mass_flow), dp: orNull(s.dp), tIn: orNull(s.t_in), tOut: orNull(s.t_out), heat: orNull(s.heat) }));
}

/** A `fast.frame` event or a status's `frame`, or null when it is not one. */
export function readFrame(data: unknown): FastFrame | null {
  if (data === null || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (typeof d.step !== "number") return null;
  return {
    step: num(d.step),
    mlups: num(d.mlups),
    dp: num(d.dp),
    dpPa: num(d.dp_pa),
    inletSpeed: num(d.inlet_speed),
    flowIn: num(d.flow_in),
    flowOut: num(d.flow_out),
    imbalance: num(d.imbalance),
    guard: num(d.guard),
    unstable: d.unstable === true,
    instability: typeof d.instability === "string" ? d.instability : "",
    steady: d.steady === true,
    restrictive: d.restrictive === true,
    geometryVersion: num(d.geometry_version),
    axis: num(d.axis, 2),
    plane: num(d.plane),
    vertices: num(d.vertices),
    streams: readStreams(d.streams),
    heatBalance: orNull(d.heat_balance),
    holding: d.holding === true,
    catchingUp: d.catching_up === true,
    warming: d.warming === true,
    warmedFrom: orNull(d.warmed_from),
    fidelity: num(d.fidelity, 0) || null,
    fluidCells: num(d.fluid_cells, 0) || null,
  };
}

const STATES = new Set(["off", "starting", "running", "stopped", "failed"]);

function readSpans(grid: Record<string, unknown> | null): FastSpan[] | null {
  if (grid === null || !Array.isArray(grid.origin) || grid.origin.length !== 3) return null;
  const cell = num(grid.dx);
  const counts = [num(grid.nx), num(grid.ny), num(grid.nz)];
  if (cell <= 0 || counts.some((n) => n <= 0)) return null;
  return counts.map((count, axis) => ({ origin: num((grid.origin as unknown[])[axis]), cell, count }));
}

const CONFIRM_STATES = new Set(["off", "running", "done", "stopped", "failed"]);

/** `fast.status`'s `confirm`, or a `fast.confirm` event's payload. */
export function readConfirm(data: unknown): FastConfirm {
  const d = data !== null && typeof data === "object" ? (data as Record<string, unknown>) : {};
  const error = d.error !== null && typeof d.error === "object" ? (d.error as Record<string, unknown>) : null;
  const rows = Array.isArray(d.comparison)
    ? d.comparison
        .filter((r): r is Record<string, unknown> => r !== null && typeof r === "object")
        .map((r) => ({ stream: String(r.stream ?? ""), figure: String(r.figure ?? ""), preview: num(r.preview), confirm: num(r.confirm), difference: orNull(r.difference) }))
    : [];
  return {
    state: typeof d.state === "string" && CONFIRM_STATES.has(d.state) ? (d.state as FastConfirm["state"]) : "off",
    backend: typeof d.backend === "string" ? d.backend : "",
    step: num(d.step),
    change: orNull(d.change),
    unknowns: num(d.unknowns),
    steps: num(d.steps),
    converged: d.converged === true,
    seconds: orNull(d.seconds),
    rows,
    notes: Array.isArray(d.notes) ? d.notes.filter((n): n is string => typeof n === "string") : [],
    error: error !== null && typeof error.message === "string" ? error.message : "",
  };
}

/** `fast.status`'s answer (or `fast.stopped`'s payload). */
export function readStatus(data: unknown): FastStatus {
  const d = data !== null && typeof data === "object" ? (data as Record<string, unknown>) : {};
  const grid = d.grid !== null && typeof d.grid === "object" ? (d.grid as Record<string, unknown>) : null;
  const adapter = d.adapter !== null && typeof d.adapter === "object" ? (d.adapter as Record<string, unknown>) : null;
  const error = d.error !== null && typeof d.error === "object" ? (d.error as Record<string, unknown>) : null;
  const state = typeof d.state === "string" && STATES.has(d.state) ? (d.state as FastStatus["state"]) : "off";
  return {
    state,
    fidelity: grid !== null ? num(grid.fidelity, 0) || null : null,
    requested: num(d.fidelity, 0) || null,
    cells: grid !== null ? num(grid.cells, 0) || null : null,
    fluidCells: grid !== null ? num(grid.fluid_cells, 0) || null : null,
    coarsened: grid !== null && grid.coarsened === true,
    les: d.les === true,
    cellReynolds: typeof d.cell_reynolds === "number" ? d.cell_reynolds : null,
    density: typeof d.density === "number" && d.density > 0 ? d.density : null,
    automaticPlane: d.automatic_plane !== false,
    zones: Array.isArray(d.zones) ? d.zones.filter((z): z is { name: string; kind: string } => z !== null && typeof z === "object" && typeof (z as { name?: unknown }).name === "string").map((z) => ({ name: z.name, kind: String(z.kind) })) : [],
    thermal: d.thermal === true,
    reacting: readReacting(d.reacting),
    timeMeans: Array.isArray(d.time_means) ? d.time_means.filter((n): n is string => typeof n === "string") : [],
    resolution: Array.isArray(d.resolution)
      ? d.resolution.filter((r): r is { name: string; cells_across: number } => r !== null && typeof r === "object" && typeof (r as { cells_across?: unknown }).cells_across === "number").map((r) => ({ name: String(r.name), cellsAcross: r.cells_across }))
      : [],
    turbulence: typeof d.turbulence === "string" ? d.turbulence : "auto",
    closure: typeof d.closure === "string" ? d.closure : "",
    following: readFollowing(d.following),
    closureNote: typeof d.closure_note === "string" ? d.closure_note : "",
    wallModel: typeof d.wall_model === "string" ? d.wall_model : "auto",
    wall: typeof d.wall === "string" ? d.wall : "off",
    storage: d.storage === "f16" ? "f16" : "f32",
    warmStart: d.warm_start !== false,
    device: typeof d.device === "string" ? d.device : "gpu",
    software: adapter !== null && adapter.software === true,
    warming: d.warming === true,
    spans: readSpans(grid),
    adapter: adapter !== null && typeof adapter.name === "string" ? adapter.name : "",
    error: error !== null && typeof error.message === "string" ? error.message : "",
    frame: readFrame(d.frame),
    confirm: readConfirm(d.confirm),
  };
}

/** The key the routes put in `X-Fast-Key`: a mesh held under another key is fetched again. */
export function frameKey(frame: FastFrame): string {
  return `${frame.geometryVersion}:${frame.axis}:${frame.plane}`;
}

function cellsText(cells: number): string {
  return cells >= 1e6 ? `${(cells / 1e6).toFixed(1)} M cells` : `${Math.round(cells / 1e3)} k cells`;
}

/** A number in three figures with the prefix that keeps it between 1 and 1000: `9.18 mPa`, `2.08 kPa`. */
function scaled(value: number, unit: string, steps: readonly (readonly [number, string])[]): string {
  const size = Math.abs(value);
  if (size === 0 || !Number.isFinite(size)) return `0 ${unit}`;
  const [factor, prefix] = steps.find(([f]) => size >= f) ?? steps[steps.length - 1];
  return `${Number((value / factor).toPrecision(3))} ${prefix}${unit}`;
}

export function pressureText(pa: number): string {
  const size = Math.abs(pa);
  if (size >= 1e5) return `${Number((pa / 1e5).toPrecision(3))} bar`;
  return scaled(pa, "Pa", [[1e3, "k"], [1, ""], [1e-3, "m"], [1e-6, "µ"]]);
}

/** A volume flow, m³/s, in the litre unit that reads best: `1.2 L/s`, `20 mL/s`, `3.4 µL/s`. */
export function flowText(q: number): string {
  return scaled(q * 1e3, "L/s", [[1, ""], [1e-3, "m"], [1e-6, "µ"], [1e-9, "n"]]);
}

function percentText(share: number): string {
  const percent = share * 100;
  const text = Math.abs(percent) < 0.05 ? "0.0" : percent.toFixed(1);
  return `${percent > 0 && text !== "0.0" ? "+" : ""}${text} %`;
}

/** The panel's lines while a preview runs: what it is, how fast, and what it says. */
export function statsLines(status: FastStatus): string[] {
  const frame = status.frame;
  const lines: string[] = [];
  // The fluid's cells, once the lattice has counted them: the grid's own count has the solid and the
  // padding cells too, and showing it meanwhile made one case read 130 k cells, then 97 k.
  // The header follows the frame: the status is asked for once a second, and for that second after a
  // new grid it is the old grid's (a frame of the new grid has no count until its cells are counted).
  const fidelity = frame?.fidelity ?? status.fidelity;
  const stale = frame !== null && frame.fidelity !== null && frame.fidelity !== status.fidelity;
  const cells = frame !== null && frame.fidelity !== null ? frame.fluidCells ?? (stale ? null : status.fluidCells) : status.fluidCells;
  const head = [fidelity !== null ? `Fidelity ${fidelity}` : "", cells !== null ? cellsText(cells) : "", status.les ? `turbulent preview (${status.closure === "spalart_allmaras" ? "Spalart-Allmaras" : "LES"}${status.wall === "spalding" ? ", wall function" : ""})` : "laminar", status.storage === "f16" ? "16-bit" : ""];
  lines.push(head.filter((s) => s !== "").join(" · "));
  if (frame === null || frame.step === 0) {
    lines.push("Building the lattice…");
    return lines;
  }
  lines.push(`${Math.round(frame.mlups).toLocaleString("en")} M cell updates/s · step ${frame.step.toLocaleString("en")}`);
  lines.push(`Pressure drop ${pressureText(frame.dpPa)}`);
  lines.push(`Flow in ${flowText(frame.flowIn)} · inlet ${Number(frame.inletSpeed.toPrecision(3))} m/s`);
  lines.push(`Flow out ${flowText(frame.flowOut)} (${percentText(frame.imbalance)})`);
  const warming = status.warming || frame.warming;
  lines.push(warming ? `Warm start · settling a coarse lattice first${status.requested !== null ? ` (then fidelity ${status.requested})` : ""}…` : frame.holding ? "Steady · holding (edit to resume)" : frame.steady ? "Steady" : frame.catchingUp ? "Flow steady · temperature settling…" : frame.warmedFrom !== null ? `Warm start from fidelity ${frame.warmedFrom} · settling…` : "Settling…");
  return lines;
}

/** The solve's model and what the preview runs, in one line ("the solve uses kOmegaSST; the preview runs Spalart-Allmaras"); "" when a closure was chosen by hand or there is nothing to say. */
export function followingLine(status: FastStatus): string {
  const f = status.following;
  if (f === null || !f.active || f.note === "") return "";
  // After a drop the server's note already says what the preview runs instead (`closureNote` is the same fact for the status).
  if (status.closureNote !== "") return f.note;
  return status.les || f.closure === null ? f.note : `${f.note} (the cells hold this flow laminar)`;
}

/** What a preview of several bodies is previewing, in a line: `hot, cold (fluids) · plate (solid)`; "" for one fluid. */
export function zonesLine(status: FastStatus): string {
  if (status.zones.length < 2) return "";
  const fluids = status.zones.filter((z) => z.kind !== "solid").map((z) => z.name);
  const solids = status.zones.filter((z) => z.kind === "solid").map((z) => z.name);
  const parts = [fluids.length > 0 ? `${fluids.join(", ")} (${fluids.length > 1 ? "fluids" : "fluid"})` : "", solids.length > 0 ? `${solids.join(", ")} (${solids.length > 1 ? "solids" : "solid"})` : ""];
  return parts.filter((p) => p !== "").join(" · ");
}

/** A mass flow, kg/s, as `3.81 g/s` or `1.2 kg/s`. */
export function massFlowText(kgPerSecond: number): string {
  return scaled(kgPerSecond * 1e3, "g/s", [[1e3, "k"], [1, ""], [1e-3, "m"], [1e-6, "µ"]]);
}

/** A heat rate, W, signed: what the stream gained. */
export function heatText(watts: number): string {
  const text = scaled(watts, "W", [[1e3, "k"], [1, ""], [1e-3, "m"]]);
  return watts > 0 ? `+${text}` : text;
}

const CONFIRM_FIGURES: Record<string, string> = { flow: "Flow", dp: "Δp", t_out: "T out", heat: "Q" };

function figureText(figure: string, value: number): string {
  if (figure === "flow") return flowText(value);
  if (figure === "dp") return pressureText(value);
  if (figure === "heat") return heatText(value);
  return `${value.toFixed(2)} K`;
}

/** The comparison table's rows: stream, figure, the preview's value, Confirm's, and the preview's difference. */
export function confirmRows(confirm: FastConfirm): string[][] {
  return confirm.rows.map((r) => [
    r.stream,
    CONFIRM_FIGURES[r.figure] ?? r.figure,
    figureText(r.figure, r.preview),
    figureText(r.figure, r.confirm),
    r.figure === "t_out" ? `${(r.preview - r.confirm >= 0 ? "+" : "")}${(r.preview - r.confirm).toFixed(2)} K` : r.difference !== null ? percentText(r.difference) : "–",
  ]);
}

/** One line on how Confirm is going or went; "" before it ran. */
export function confirmLine(confirm: FastConfirm): string {
  const where = confirm.backend === "gpu" ? "GPU" : "CPU";
  const unknowns = confirm.unknowns >= 1e6 ? `${(confirm.unknowns / 1e6).toFixed(1)} M` : `${Math.round(confirm.unknowns / 1e3)} k`;
  if (confirm.state === "running") {
    const change = confirm.change !== null ? `, change ${confirm.change.toExponential(1)}` : "";
    return confirm.step > 0 ? `Confirming on the ${where}: step ${confirm.step}${change}` : `Confirming on the ${where} (${unknowns} unknowns)…`;
  }
  if (confirm.state === "done") {
    const time = confirm.seconds !== null ? ` in ${confirm.seconds < 10 ? confirm.seconds.toFixed(1) : Math.round(confirm.seconds)} s` : "";
    return `${confirm.converged ? "Confirmed" : "Not converged"} on the ${where}${time}: ${confirm.steps} steps, ${unknowns} unknowns`;
  }
  if (confirm.state === "stopped") return "Confirm stopped";
  return "";
}

/** The streams table's rows: name, flow, pressure drop, temperatures in to out, heat. */
export function streamRows(frame: FastFrame | null): string[][] {
  if (frame === null) return [];
  return frame.streams.map((s) => [
    s.name,
    massFlowText(s.massFlow),
    s.dp !== null ? pressureText(s.dp) : "–",
    s.tIn !== null && s.tOut !== null ? `${s.tIn.toFixed(1)} → ${s.tOut.toFixed(1)} K` : "–",
    s.heat !== null ? heatText(s.heat) : "–",
  ]);
}

/** What the grid is that the user did not ask for, in a few words each (the reason is the tooltip's). */
export function gridNotes(status: FastStatus): { text: string; tip: string }[] {
  const notes: { text: string; tip: string }[] = [];
  if (status.fidelity !== null && status.requested !== null && status.fidelity > status.requested) {
    notes.push({
      text: `Fidelity raised to ${status.fidelity}`,
      tip: `The flow is too fast for the cells of fidelity ${status.requested}, so the preview runs on finer ones. Lower the inlet speed to use the fidelity you chose.`,
    });
  }
  if (status.timeMeans.length > 0) {
    // ADR-0022 addendum 2026-11-24: the preview is steady, so a value that varies in time is held at its mean.
    notes.push({
      text: "Time-varying values at their mean",
      tip: `The preview is steady: ${status.timeMeans.join(", ")} ${status.timeMeans.length === 1 ? "varies" : "vary"} in time and ${status.timeMeans.length === 1 ? "is" : "are"} held at the time-mean. A transient run follows the profile.`,
    });
  }
  if (status.coarsened) {
    notes.push({
      text: "Coarser cells than asked",
      tip: "The grid is at the most cells the preview takes (8 million, or what the GPU's memory allows), so its cells are larger than this fidelity asks for.",
    });
  }
  return notes;
}

/** Cells across a fluid's passages below which the panel says its figures are not to be relied on
 * (`stokes.fast.zones.RESOLVED_CELLS`). */
export const RESOLVED_CELLS = 10;

/** What to say when a fluid's passages are only a few cells across, or "": the picture is a guide, the numbers are not. */
export function resolutionWarning(status: FastStatus): string {
  const coarse = status.resolution.filter((r) => r.cellsAcross > 0 && r.cellsAcross < RESOLVED_CELLS);
  if (coarse.length === 0) return "";
  const worst = coarse.reduce((a, b) => (a.cellsAcross <= b.cellsAcross ? a : b));
  const who = status.resolution.length > 1 ? `${worst.name}'s passages` : "The passages";
  return `Under-resolved: ${who} are about ${Math.max(1, Math.round(worst.cellsAcross))} cells across. Read the picture, not the numbers; raise the fidelity.`;
}

/** The most the outflow may differ from the inflow, once steady, before the panel says so. */
export const IMBALANCE_LIMIT = 0.05;

/** What each sign of a runaway says, after "Unstable". */
const INSTABILITY: Record<string, string> = {
  not_finite: " (the lattice went NaN)",
  density: " (the pressure left the lattice's range)",
  guard: " (the stability guard is holding much of the flow)",
  imbalance: " (the flow out and the flow in drifted apart)",
};

/** What the user should know about the last frame, or "". */
export function frameWarning(frame: FastFrame | null): string {
  if (frame === null) return "";
  if (frame.unstable) return `Unstable${INSTABILITY[frame.instability] ?? ""}: these numbers are not valid. The preview restarts slower, then stops; raise the fidelity or lower the inlet speed.`;
  if (frame.guard > 0) return "The stability guard is holding parts of the flow: the numbers are not reliable. Raise the fidelity.";
  if (frame.steady && Math.abs(frame.imbalance) > IMBALANCE_LIMIT) return "The flow out differs from the flow in: the cells are too coarse for an opening. Raise the fidelity.";
  if (frame.restrictive) return "A restrictive core: the lattice runs slower to stay accurate.";
  return "";
}

/** The colours' range as the server's values gave it, for the legend. */
export interface FastRange {
  field: FastField;
  min: number;
  max: number;
}

/** The legend's title and its two ends, in the unit shown (pascals for the pressure, with the density). */
export function legendOf(range: FastRange, density: number | null): { title: string; low: string; high: string } {
  const def: FastFieldDef = FAST_FIELDS.find((f) => f.id === range.field) ?? (range.field === "Z" ? { id: "Z", label: "Mixture fraction", units: "–" } : { id: range.field, label: `${range.field} mass fraction`, units: "–" });
  const tick = (v: number) => (v === 0 ? "0" : Math.abs(v) >= 1e4 || Math.abs(v) < 1e-3 ? v.toExponential(2) : String(Number(v.toPrecision(3))));
  if (range.field === "p") {
    // The server's pressure is kinematic (m²/s²); without a density it is shown as it is.
    if (density === null) return { title: "Pressure, m²/s²", low: tick(range.min), high: tick(range.max) };
    return { title: "Pressure, Pa", low: tick(range.min * density), high: tick(range.max * density) };
  }
  // A temperature to a tenth of a kelvin: three figures would round 342.6 K to 343.
  if (range.field === "T") return { title: "Temperature, K", low: range.min.toFixed(1), high: range.max.toFixed(1) };
  if (def.units === "–") return { title: def.label, low: tick(range.min), high: tick(range.max) };
  return { title: `${def.label}, ${def.units}`, low: tick(range.min), high: tick(range.max) };
}

/** Where the plane sits along its axis as a share (0 to 1) of the lattice's box, from the frame's cell index. */
export function planeShare(frame: FastFrame | null, spans: FastSpan[] | null): number {
  const span = frame !== null && spans !== null ? spans[frame.axis] : undefined;
  if (frame === null || span === undefined || span.count <= 1) return 0.5;
  return Math.min(1, Math.max(0, (frame.plane + 0.5) / span.count));
}

/** The offset (m) `fast.configure` takes for a share of the lattice's box along `axis`. */
export function planeOffset(share: number, axis: number, spans: FastSpan[] | null): number | null {
  const span = spans !== null ? spans[axis] : undefined;
  if (span === undefined) return null;
  return span.origin + Math.min(1, Math.max(0, share)) * span.count * span.cell;
}
