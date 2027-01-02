import type { PropertySchema } from "../api/types";
import { FREE_SURFACE_ENGINE, isFreeSurfaceEngine } from "./freeSurfaceModel";
import { followsShape, isImportedMesh } from "./mesherKinds";
import { AUTOMATIC_SIZE_FIELDS, BODIES_FIELDS, FILL_FIELDS, FINER_LAYER_FIELDS, FINISH_FIELDS, SURFACE_FIELDS, SWEEP_FIELDS, finerSettingIncluded, type FinerMeshContext } from "./meshControls";
import { RADIATION_FIELDS, radiationIncluded, radiationOn } from "./radiationModel";

export interface SettingsSectionSpec {
  id: string;
  title: string;
  description?: string;
  fields: readonly string[];
  defaultOpen?: boolean;
}

export interface GroupedSettingsField {
  id: string;
  title: string;
  description?: string;
  defaultOpen: boolean;
  fields: string[];
}

/** Search includes collapsed controls; validation errors stay reachable even with a filter. */
export function searchSettingsGroups(
  groups: readonly GroupedSettingsField[],
  properties: Record<string, PropertySchema>,
  query: string,
  errors?: Readonly<Record<string, string>>,
): GroupedSettingsField[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return [...groups];
  return groups.flatMap((group) => {
    const fields = group.fields.filter((name) => {
      const schema = properties[name];
      const text = `${group.title} ${group.description ?? ""} ${name.replaceAll("_", " ")} ${schema?.title ?? ""} ${schema?.description ?? ""}`.toLowerCase();
      return Boolean(errors?.[name]) || terms.every((term) => text.includes(term));
    });
    return fields.length ? [{ ...group, fields }] : [];
  });
}

/** Assigns visible schema fields once, in section order, then leaves leftovers in Other settings. */
export function groupSettingsFields(
  properties: Record<string, PropertySchema>,
  sections: readonly SettingsSectionSpec[],
  include?: (name: string) => boolean,
): GroupedSettingsField[] {
  const eligible = new Set(
    Object.entries(properties)
      .filter(([, schema]) => schema["x-hidden"] !== true)
      .filter(([name]) => include?.(name) ?? true)
      .map(([name]) => name),
  );
  const assigned = new Set<string>();
  const groups = sections.map((section) => {
    const fields: string[] = [];
    for (const name of section.fields) {
      if (eligible.has(name) && !assigned.has(name)) {
        assigned.add(name);
        fields.push(name);
      }
    }
    return { id: section.id, title: section.title, ...(section.description === undefined ? {} : { description: section.description }), defaultOpen: section.defaultOpen ?? true, fields };
  });
  const populated = groups.filter((group) => group.fields.length > 0);
  const other = Object.keys(properties).filter((name) => eligible.has(name) && !assigned.has(name));
  if (other.length) populated.push({ id: "other-settings", title: "Other settings", defaultOpen: false, fields: other });
  return populated;
}

/**
 * The Basic names of the two settings pages (`setup/basicSets.ts` builds on these). Mesh: `base_size` is drawn
 * as Coarse / Medium / Fine and `layers` as the Boundary layers switch; the exact fields stay in Advanced.
 * Solver: the flow model (`turbulence`), `iterations` and the residual target are the real fields (the Run card writes the last two).
 */
export const BASIC_MESH: readonly string[] = ["base_size", "layers", "speed"];
// The engine and the pressure solver are Basic (ADR-0051): where a case is solved, CPU or GPU, is a first-run
// choice, and the Guided Run card offers both.
export const BASIC_SOLVER: readonly string[] = ["engine", "turbulence", "iterations", "residual_target", "pressure_solver"];

/** The section the Solve tree's Initialisation row opens (it exists only for a turbulent run). */
export const INITIAL_TURBULENCE_SECTION = "solver-initial";

/**
 * The settings fields a Mesh task page draws itself. While that page is shown with the Mesh panel, Advanced
 * leaves them out, so a field is on screen once (the Sizing page and the Mesh page both showed the base size).
 */
export const MESH_TASK_FIELDS: Readonly<Record<string, readonly string[]>> = {
  sizing: ["base_size", "surface_size"],
  surface: ["feature_angle"],
  layers: ["layers", "layer_mode", "expansion_ratio", "final_ratio", "first_layer_height", "min_thickness_ratio"],
};

/** The section that is the Solve page's landing: with it the page shows Run, the residuals and the Basic settings. */
export const SOLVER_LANDING_SECTION = "solver-model";

/** A `solve.check` finding that names the settings node: the settings page opens Advanced so the cause is in sight. */
export function findingsTouch(findings: readonly { nodes: readonly string[] }[], settingsId: string): boolean {
  return findings.some((f) => f.nodes.includes(settingsId));
}

/** The user's under-relaxation factors (ADR-0045); each is empty for the engine's own value. */
/** Readable words for solver settings whose stored values are short codes (the Pressure solver, ADR-0051). */
const SOLVER_OPTION_LABELS: Record<string, Record<string, string>> = {
  pressure_solver: { cpu: "CPU (GAMG)", gpu: "GPU (AmgX)", gpu_amg: "GPU (gpuAMG)" },
  mechanism: { gri30: "GRI-Mech 3.0 (methane/natural gas, 53 species)", h2o2: "Hydrogen/oxygen (10 species)", file: "Cantera YAML file" },
  combustion_model: { laminar: "Laminar (finite rate)", EDC: "Eddy dissipation concept (turbulent)" },
  chemistry_solver: { cpu: "CPU (OpenFOAM's seulex)", gpu: "GPU, experimental (1 core)" },
  composition_basis: { mass: "Mass fractions", mole: "Mole fractions" },
  radiation: { none: "None", P1: "P1 diffusion (absorbing gas)", fvDOM: "Discrete ordinates (any gas)" },
  bring_back: { results: "The results", latest: "The case, last time", all: "The case, every time" },
  initial_fields: { automatic: "Automatic", rest: "At rest", inlets: "From the inlets", values: "Values", potential: "Potential flow", coarse: "A quick coarse run" },
};

/** The species and combustion engine (ADR-0052): its settings show only when it is chosen. */
export const SPECIES_ENGINE = "of14.multicomponentFluid";
/** Its inert case on one GPU with gpuSpeciesFoam (ADR-0062 M4b; `stokes/engines/catalogue.py` `GPU_SPECIES_ENGINE`). */
export const GPU_SPECIES_ENGINE = "gpu.species";
/** Whether an engine id transports species (`stokes/engines/catalogue.py` `solves_species`). */
export function isSpeciesEngine(engine: unknown): boolean {
  return engine === SPECIES_ENGINE || engine === GPU_SPECIES_ENGINE;
}

/** The species engine's own settings, in the order its section lists them. */
export const SPECIES_FIELDS: readonly string[] = [
  "mechanism",
  "mechanism_file",
  "reactions",
  "combustion_model",
  "chemistry_solver",
  "inert_specie",
  "composition_basis",
  "initial_composition",
  "initial_temperature",
];

/**
 * The species settings a run cannot do without, Basic while the species engine is chosen: which
 * mechanism (and its file), what fills the domain at the start and how hot, and the combustion model.
 * The rest (reactions, inert specie, basis) stay under Advanced.
 */
export const SPECIES_BASIC: readonly string[] = ["mechanism", "mechanism_file", "combustion_model", "initial_composition", "initial_temperature"];

/** The word a solver setting's option shows: its label, or the stored value. */
export function solverOptionLabel(name: string, value: string): string {
  return SOLVER_OPTION_LABELS[name]?.[value] ?? value;
}

/** The section the species settings live in. */
export const SPECIES_SECTION = "solver-species";

export const RELAXATION_FIELDS: readonly string[] = ["relax_pressure", "relax_velocity", "relax_turbulence", "relax_energy"];

export const SOLVER_SETTINGS_SECTIONS: readonly SettingsSectionSpec[] = [
  { id: "solver-model", title: "Model", description: "Choose the solver and how to model the flow and heat transfer.", fields: ["engine", "turbulence", "energy", "density_model", "molar_mass", "radiation", ...RADIATION_FIELDS, "transient"] },
  {
    id: SPECIES_SECTION,
    title: "Species and combustion",
    description: "The reaction mechanism, the combustion model and what fills the domain at the start. Compositions are 'SPECIES: fraction' pairs, e.g. 'O2: 0.21, N2: 0.79'; they are normalised, and the inert species takes what is left in every cell.",
    fields: SPECIES_FIELDS.filter((name) => name !== "initial_temperature"),
  },
  {
    id: "solver-start",
    title: "Starting fields",
    description: "What the solve starts from. A steady run reaches the same answer from any of them; a closer one may help a hard case settle. To start from a finished run, use Start from beside Run.",
    fields: ["initial_fields", "start_velocity_x", "start_velocity_y", "start_velocity_z", "start_pressure", "initial_temperature"],
    defaultOpen: false,
  },
  {
    id: "solver-transient",
    title: "Transient",
    description: "Physical time. An adaptive step keeps the Courant number under the limit; averages are written as UMean, pMean, ...",
    fields: ["delta_t", "end_time", "adjustable_time_step", "max_courant", "max_surface_courant", "write_time", "time_average", "average_start"],
  },
  { id: INITIAL_TURBULENCE_SECTION, title: "Initial turbulence", fields: ["initial_velocity", "initial_intensity", "initial_length_scale", "initial_viscosity_ratio"] },
  { id: "solver-reference", title: "Reference conditions", description: "Set gravity and the operating pressure used by the flow model.", fields: ["gravity", "operating_pressure"], defaultOpen: false },
  { id: "solver-limits", title: "Run limits", description: "Set the iteration limit and residual target. Reaching the limit does not mean the solution has converged.", fields: ["iterations", "residual_target"] },
  {
    id: "solver-relaxation",
    title: "Relaxation",
    description: "Under-relaxation for a steady run, greater than 0 and at most 1. Leave a field empty for the solver's own value. Lower values are more stable but converge more slowly.",
    fields: [...RELAXATION_FIELDS, "relax_radiation"],
    defaultOpen: false,
  },
  { id: "solver-output", title: "Output", description: "Choose how often results are saved.", fields: ["write_interval"], defaultOpen: false },
  { id: "solver-execution", title: "Execution", description: "1 runs serially; larger counts use MPI. gpuSimpleFoam, the coupled GPU engine and the GPU chemistry solver run on 1; the GPU pressure solvers on any count with FoamWin win.17. The coupled engines run several fluid and solid regions with FoamWin win.19.", fields: ["host", "cores", "pressure_solver", "bring_back"], defaultOpen: false },
  { id: "solver-result", title: "Result slice", description: "Position a cutting plane for inspecting the solution.", fields: ["slice_origin", "slice_normal"], defaultOpen: false },
];

export interface MeshSettingsContext extends FinerMeshContext {
  domain: string;
}

export const MESH_SETTINGS_SECTIONS: readonly SettingsSectionSpec[] = [
  { id: "mesh-mesher", title: "Mesher", description: "Choose the tool that divides your geometry into cells.", fields: ["mesher"] },
  { id: "mesh-domain", title: "Domain", description: "Select the volume in which the flow will be calculated.", fields: ["domain", "domain_part", "box", "margin"] },
  {
    id: "mesh-2d",
    title: "2D",
    description: "Mesh one cell thick for a 2D run: planar (empty front and back) or axisymmetric (a wedge).",
    fields: ["two_d", "plane", "thickness", "wedge_angle"],
    defaultOpen: false,
  },
  { id: "mesh-bodies", title: "Bodies", description: "Whether a flow and its solids each get their own mesh.", fields: BODIES_FIELDS },
  { id: "mesh-fill", title: "Fill", description: "What fills the space inside the surface mesh, and how fast its cells grow.", fields: FILL_FIELDS },
  { id: "mesh-sweep", title: "Sweep", description: "How the outline is carried from one end of the body to the other.", fields: SWEEP_FIELDS },
  { id: "mesh-sizing", title: "Sizing", description: "Smaller cells capture more detail but need more memory and time.", fields: ["base_size", "surface_size", "max_cells"] },
  {
    id: "mesh-automatic",
    title: "Automatic sizes",
    description: "Smaller cells where the shape needs them: on tight curves and in narrow gaps. Each rule is off at 0.",
    fields: AUTOMATIC_SIZE_FIELDS,
    defaultOpen: false,
  },
  {
    id: "mesh-surface",
    title: "Surface preparation",
    description: "Before meshing: keep sharp edges, even out the triangles, or wrap a leaky part and close its gaps.",
    fields: SURFACE_FIELDS,
    defaultOpen: false,
  },
  { id: "mesh-edges", title: "Sharp edges", description: "Control which corners and edges receive extra detail.", fields: ["feature_angle"], defaultOpen: false },
  {
    id: "mesh-layers",
    title: "Boundary layers",
    description: "Add thin cells next to walls to resolve near-wall flow.",
    fields: ["layers", "layer_mode", "expansion_ratio", "final_ratio", "first_layer_height", "min_thickness_ratio", "layer_feature_angle", ...FINER_LAYER_FIELDS],
    defaultOpen: false,
  },
  {
    id: "mesh-finish",
    title: "Finishing",
    description: "After meshing: improve cells outside the quality limits, or change what kind of cells the mesh is made of.",
    fields: FINISH_FIELDS,
    defaultOpen: false,
  },
  { id: "mesh-quality", title: "Quality", description: "Advanced cell-quality limits and boundary assignment checks.", fields: ["mesh_check", "max_non_ortho", "max_skewness", "accept_unassigned"], defaultOpen: false },
  { id: "mesh-execution", title: "Execution", fields: ["host", "cores", "speed"], defaultOpen: false },
];

/** What the solver settings say that decides which of their own fields apply (`readSetupContext` gives the same three). */
export interface SolverContext {
  energy: boolean;
  turbulence: string;
  transient: boolean;
  /** The engine id, when known: the coupled engine relaxes neither pressure nor velocity. */
  engine?: string;
  /** The species engine's mechanism source (ADR-0052): the file field shows for `file` only. */
  mechanism?: string;
  /** What the solve starts from: its values show for `values` only. */
  start?: string;
  /** The radiation model, when one is set: its own values show with it. */
  radiation?: string;
}

/**
 * Which relaxation factors a run reads: none in a transient run (PIMPLE writes no relaxation); energy with the
 * energy equation on; turbulence with a turbulence model; pressure and velocity for the segregated engines only,
 * since the coupled engine solves them together without relaxation.
 */
function relaxationIncluded(name: string, context: SolverContext): boolean {
  if (context.transient) return false;
  if (name === "relax_energy") return context.energy;
  if (name === "relax_turbulence") return context.turbulence !== "laminar";
  return context.engine !== "coupled.simple" && context.engine !== "coupled.gpu";
}

const TRANSIENT_FIELDS: readonly string[] = ["delta_t", "end_time", "adjustable_time_step", "max_courant", "write_time", "time_average", "average_start"];
const INITIAL_TURBULENCE_FIELDS: readonly string[] = ["initial_velocity", "initial_intensity", "initial_length_scale", "initial_viscosity_ratio"];
/** The starting values (the temperature has a rule of its own: the species engine always starts from it). */
const START_VALUES: readonly string[] = ["start_velocity_x", "start_velocity_y", "start_velocity_z", "start_pressure"];
const ENERGY_FIELDS: readonly string[] = ["density_model", "molar_mass", "gravity", "operating_pressure"];

/**
 * Whether a solver setting applies to this run. Time step and end time need a transient run, the four
 * initial-turbulence fields a turbulence model, the density model, molar mass, gravity and operating pressure the energy equation. A name
 * the rule does not know (a schema extension) stays visible. It hides only: a stored value is never cleared.
 */
export function solverSettingIncluded(name: string, context: SolverContext): boolean {
  const species = isSpeciesEngine(context.engine);
  // Two fluids with a free surface: always transient and laminar, no temperature, and gravity needed. The OpenFOAM
  // engine solves its pressure on the CPU; gpuVoFFoam's (ADR-0062 M4) chooses between AmgX and gpuAMG.
  if (isFreeSurfaceEngine(context.engine)) {
    if (name === "gravity") return true;
    if (["energy", "transient", "turbulence"].includes(name)) return false;
    if (name === "pressure_solver") return context.engine !== FREE_SURFACE_ENGINE;
  }
  if (name === "max_surface_courant") return isFreeSurfaceEngine(context.engine) && context.transient;
  if (name === "mechanism_file") return species && context.mechanism === "file";
  if (START_VALUES.includes(name)) return context.start === "values";
  if (name === "initial_temperature") return species || (context.energy && context.start === "values");
  if (SPECIES_FIELDS.includes(name)) return species;
  // The species engine is an ideal-gas mixture with the energy equation always on: nothing to choose.
  if (species && (name === "energy" || name === "density_model" || name === "molar_mass")) return false;
  if (name === "radiation" || RADIATION_FIELDS.includes(name)) return radiationIncluded(name, context);
  if (name === "relax_radiation") return radiationOn(context.radiation);
  if (RELAXATION_FIELDS.includes(name)) return relaxationIncluded(name, context);
  // foamRun engines only (ADR-0051): the coupled engines choose their own linear solver.
  if (name === "pressure_solver") return context.engine !== "coupled.simple" && context.engine !== "coupled.gpu";
  if (TRANSIENT_FIELDS.includes(name)) return context.transient;
  if (INITIAL_TURBULENCE_FIELDS.includes(name)) return context.turbulence !== "laminar";
  if (ENERGY_FIELDS.includes(name)) return context.energy;
  return true;
}

/** What decides how cells are made: nothing an imported mesh asks. */
const MADE_WITH = ["base_size", "max_cells", "cores", "domain", "two_d", "margin", "box"];

export function meshSettingIncluded(name: string, context: MeshSettingsContext): boolean {
  const finer = finerSettingIncluded(name, context);
  if (finer !== undefined) return finer;
  if (isImportedMesh(context.mesher) && MADE_WITH.includes(name)) return false;
  if (name === "box") return context.domain === "box";
  if (name === "domain_part") return context.domain !== "box";
  // cfMesh meshes a part's own volume (ADR-0032), so it has no margin; blockMesh and a snappy box do.
  if (name === "margin") return context.mesher === "blockmesh" || (context.mesher === "snappy" && context.domain === "box");
  if (["surface_size", "layers", "layer_mode", "expansion_ratio"].includes(name)) return followsShape(context.mesher);
  // The feature angle reaches snappy's dictionaries, the poly-hexcore dual's argument and Gmsh's surface
  // classification (ADR-0043); the other cfMesh fills ignore it.
  if (name === "feature_angle") return context.mesher === "snappy" || context.mesher === "polyhex" || context.mesher === "gmsh" || context.mesher === "filled";
  // The speed profile is snappy's: it changes snappy's refinement gap and snap/layer loops.
  if (name === "speed") return context.mesher === "snappy";
  // snappy-only layer controls: cfMesh sizes its layers from the local cell and has no equivalent.
  if (["min_thickness_ratio", "layer_feature_angle"].includes(name)) return context.mesher === "snappy";
  // Gmsh sizes its last layer from the wall cell size, as snappy's relative sizes do.
  if (name === "final_ratio") return ["snappy", "gmsh", "filled"].includes(context.mesher) && context.layerMode === "final_ratio";
  if (name === "first_layer_height") return followsShape(context.mesher) && ["first_height", "first_and_total"].includes(context.layerMode);
  return true;
}

