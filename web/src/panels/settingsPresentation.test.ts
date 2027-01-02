import { AUTOMATIC_SIZE_FIELDS, BODIES_FIELDS, FILL_FIELDS, FINER_LAYER_FIELDS, FINISH_FIELDS, SURFACE_FIELDS, SWEEP_FIELDS } from "./meshControls";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  BASIC_MESH,
  BASIC_SOLVER,
  INITIAL_TURBULENCE_SECTION,
  MESH_SETTINGS_SECTIONS,
  MESH_TASK_FIELDS,
  SOLVER_SETTINGS_SECTIONS,
  findingsTouch,
  groupSettingsFields,
  meshSettingIncluded,
  searchSettingsGroups,
  solverOptionLabel,
  solverSettingIncluded,
  type SolverContext,
} from "./settingsPresentation";

/** The parameter names a node type's schema has, read from the server's own definition (the source of truth). */
function schemaNames(file: string, from: string, to?: string): string[] {
  const text = readFileSync(new URL(`../../../${file}`, import.meta.url), "utf8");
  const start = text.indexOf(from);
  const body = text.slice(start, to === undefined ? undefined : text.indexOf(to, start + from.length));
  return [...body.matchAll(/ParamSpec\(\s*"(\w+)"/g)].map((m) => m[1]);
}
/** Solver parameters the schema marks hidden (`x-hidden`): the shape optimiser sets them, the property grid never shows them. */
const HIDDEN_SOLVER = ["adjoint_objective", "adjoint_outlets", "stop_rule"];
const SOLVER_NAMES = schemaNames("stokes/engines/model.py", '"Solver settings"', "def settings_summary").filter((name) => !HIDDEN_SOLVER.includes(name ?? ""));
const MESH_NAMES = schemaNames("stokes/mesh/model.py", '"mesh_settings",', '"mesh_result"');
/** The solver fields as the schema offers them once the transient and turbulence fields exist (the grouping rules do not read the server). */
const ALL_SOLVER_FIELDS = [
  "engine", "host", "turbulence", "energy", "density_model", "molar_mass", "transient", "delta_t", "end_time", "initial_velocity",
  "initial_intensity", "initial_length_scale", "initial_viscosity_ratio", "gravity", "operating_pressure", "iterations",
  "write_interval", "residual_target", "cores", "slice_origin", "slice_normal",
];
const STEADY: SolverContext = { energy: false, turbulence: "laminar", transient: false };

const fieldsOf = (sections: typeof SOLVER_SETTINGS_SECTIONS) => sections.flatMap((section) => section.fields);

describe("settings presentation taxonomy", () => {
  it("finds collapsed settings by label, section, and multiple search terms", () => {
    const properties = { cores: { type: "integer" as const, title: "Processes" }, write_interval: { type: "integer" as const, title: "Write every" } };
    const groups = groupSettingsFields(properties, SOLVER_SETTINGS_SECTIONS);
    expect(searchSettingsGroups(groups, properties, " execution processes ").map((g) => g.fields)).toEqual([["cores"]]);
    expect(searchSettingsGroups(groups, properties, "write interval").map((g) => g.fields)).toEqual([["write_interval"]]);
    expect(searchSettingsGroups(groups, properties, "not found")).toEqual([]);
    expect(searchSettingsGroups(groups, properties, " ")).toEqual(groups);
  });

  it("keeps rejected fields reachable even when the search does not match", () => {
    const properties = { cores: { type: "integer" as const }, write_interval: { type: "integer" as const } };
    const groups = groupSettingsFields(properties, SOLVER_SETTINGS_SECTIONS);
    expect(searchSettingsGroups(groups, properties, "output", { cores: "Invalid process count" }).flatMap((g) => g.fields)).toEqual(["write_interval", "cores"]);
  });

  it("places every solver setting in its intended group", () => {
    expect(SOLVER_SETTINGS_SECTIONS.map((section) => [section.title, section.fields])).toEqual([
      ["Model", ["engine", "turbulence", "energy", "density_model", "molar_mass", "radiation", "absorption_coefficient", "wall_emissivity", "radiation_azimuthal", "radiation_polar", "radiation_interval", "transient"]],
      ["Species and combustion", ["mechanism", "mechanism_file", "reactions", "combustion_model", "chemistry_solver", "inert_specie", "composition_basis", "initial_composition"]],
      ["Starting fields", ["initial_fields", "start_velocity_x", "start_velocity_y", "start_velocity_z", "start_pressure", "initial_temperature"]],
      ["Transient", ["delta_t", "end_time", "adjustable_time_step", "max_courant", "max_surface_courant", "write_time", "time_average", "average_start"]],
      ["Initial turbulence", ["initial_velocity", "initial_intensity", "initial_length_scale", "initial_viscosity_ratio"]],
      ["Reference conditions", ["gravity", "operating_pressure"]],
      ["Run limits", ["iterations", "residual_target"]],
      ["Relaxation", ["relax_pressure", "relax_velocity", "relax_turbulence", "relax_energy", "relax_radiation"]],
      ["Output", ["write_interval"]],
      ["Execution", ["host", "cores", "pressure_solver", "bring_back"]],
      ["Result slice", ["slice_origin", "slice_normal"]],
    ]);
    expect(fieldsOf(SOLVER_SETTINGS_SECTIONS)).toHaveLength(new Set(fieldsOf(SOLVER_SETTINGS_SECTIONS)).size);
    expect(solverSettingIncluded("extension_field", STEADY)).toBe(true);
  });

  it("asks for starting values only when the run starts from them", () => {
    for (const name of ["start_velocity_x", "start_pressure"]) {
      expect(solverSettingIncluded(name, STEADY)).toBe(false);
      expect(solverSettingIncluded(name, { ...STEADY, start: "inlets" })).toBe(false);
      expect(solverSettingIncluded(name, { ...STEADY, start: "values" })).toBe(true);
    }
    expect(solverSettingIncluded("initial_fields", STEADY)).toBe(true);
    expect(solverSettingIncluded("initial_temperature", { ...STEADY, start: "values" })).toBe(false);
    expect(solverSettingIncluded("initial_temperature", { ...STEADY, start: "values", energy: true })).toBe(true);
  });

  it("puts every solver schema field in a section, none left for Other settings", () => {
    expect(SOLVER_NAMES.length).toBeGreaterThanOrEqual(10);
    for (const name of SOLVER_NAMES) expect(fieldsOf(SOLVER_SETTINGS_SECTIONS)).toContain(name);
  });

  it("every Basic name exists in the schema", () => {
    for (const name of BASIC_SOLVER) expect(SOLVER_NAMES).toContain(name);
    for (const name of BASIC_MESH) expect(MESH_NAMES).toContain(name);
    for (const names of Object.values(MESH_TASK_FIELDS)) for (const name of names) expect(MESH_NAMES).toContain(name);
    expect(INITIAL_TURBULENCE_SECTION).toBe("solver-initial");
  });

  it("shows the relaxation factors a steady run of the chosen engine reads", () => {
    const segregated: SolverContext = { ...STEADY, engine: "of14.incompressibleFluid" };
    expect(solverSettingIncluded("relax_velocity", segregated)).toBe(true);
    expect(solverSettingIncluded("relax_pressure", segregated)).toBe(true);
    // Turbulence and energy only when their equations are solved.
    expect(solverSettingIncluded("relax_turbulence", segregated)).toBe(false);
    expect(solverSettingIncluded("relax_turbulence", { ...segregated, turbulence: "kOmegaSST" })).toBe(true);
    expect(solverSettingIncluded("relax_energy", segregated)).toBe(false);
    expect(solverSettingIncluded("relax_energy", { ...segregated, energy: true })).toBe(true);
    // The coupled engine relaxes neither pressure nor velocity, but does read the energy factor.
    const coupled: SolverContext = { ...STEADY, energy: true, engine: "coupled.simple" };
    expect(solverSettingIncluded("relax_velocity", coupled)).toBe(false);
    expect(solverSettingIncluded("relax_pressure", coupled)).toBe(false);
    expect(solverSettingIncluded("relax_energy", coupled)).toBe(true);
    expect(solverOptionLabel("pressure_solver", "gpu")).toBe("GPU (AmgX)");
    expect(solverOptionLabel("pressure_solver", "gpu_amg")).toBe("GPU (gpuAMG)");
    expect(solverOptionLabel("turbulence", "laminar")).toBe("laminar");
    // The pressure solver is foamRun's: shown for the segregated engines, not the coupled ones.
    expect(solverSettingIncluded("pressure_solver", segregated)).toBe(true);
    expect(solverSettingIncluded("pressure_solver", { ...STEADY, engine: "coupled.gpu" })).toBe(false);
    // A transient run writes no relaxation at all.
    for (const name of ["relax_pressure", "relax_velocity", "relax_turbulence", "relax_energy"]) {
      expect(solverSettingIncluded(name, { ...segregated, energy: true, turbulence: "kEpsilon", transient: true })).toBe(false);
    }
  });

  it("shows time step and end time only for a transient run", () => {
    for (const name of ["delta_t", "end_time"]) {
      expect(solverSettingIncluded(name, STEADY)).toBe(false);
      expect(solverSettingIncluded(name, { ...STEADY, transient: true })).toBe(true);
    }
    expect(solverSettingIncluded("transient", STEADY)).toBe(true);
  });

  it("shows the initial-turbulence fields only with a turbulence model", () => {
    for (const name of ["initial_velocity", "initial_intensity", "initial_length_scale", "initial_viscosity_ratio"]) {
      expect(solverSettingIncluded(name, STEADY)).toBe(false);
      expect(solverSettingIncluded(name, { ...STEADY, turbulence: "kOmegaSST" })).toBe(true);
    }
  });

  it("shows the density model, molar mass, gravity and operating pressure only with the energy equation", () => {
    for (const name of ["density_model", "molar_mass", "gravity", "operating_pressure"]) {
      expect(solverSettingIncluded(name, STEADY)).toBe(false);
      expect(solverSettingIncluded(name, { ...STEADY, energy: true })).toBe(true);
    }
  });

  it("a steady laminar run sees no transient, turbulence-start or gas field in any section", () => {
    const properties = Object.fromEntries(ALL_SOLVER_FIELDS.map((name) => [name, { type: "number" as const }]));
    const shown = groupSettingsFields(properties, SOLVER_SETTINGS_SECTIONS, (name) => solverSettingIncluded(name, STEADY)).flatMap((g) => g.fields);
    for (const name of ["delta_t", "end_time", "initial_velocity", "initial_intensity", "initial_length_scale", "initial_viscosity_ratio", "density_model", "molar_mass"]) {
      expect(shown).not.toContain(name);
    }
    expect(shown).toEqual(expect.arrayContaining(["engine", "turbulence", "energy", "transient", "iterations"]));
  });

  it("drops the empty Transient and Initial turbulence sections with their fields", () => {
    const properties = Object.fromEntries(ALL_SOLVER_FIELDS.map((name) => [name, { type: "number" as const }]));
    const steady = groupSettingsFields(properties, SOLVER_SETTINGS_SECTIONS, (name) => solverSettingIncluded(name, STEADY)).map((g) => g.id);
    expect(steady).not.toContain("solver-transient");
    expect(steady).not.toContain(INITIAL_TURBULENCE_SECTION);
    const turbulent = groupSettingsFields(properties, SOLVER_SETTINGS_SECTIONS, (name) => solverSettingIncluded(name, { ...STEADY, turbulence: "kEpsilon", transient: true })).map((g) => g.id);
    expect(turbulent).toEqual(expect.arrayContaining(["solver-transient", INITIAL_TURBULENCE_SECTION]));
  });

  it("a finding that names the settings node opens Advanced", () => {
    expect(findingsTouch([{ nodes: ["other"] }, { nodes: ["settings-1"] }], "settings-1")).toBe(true);
    expect(findingsTouch([{ nodes: ["other"] }], "settings-1")).toBe(false);
    expect(findingsTouch([], "settings-1")).toBe(false);
  });

  it("places every mesh setting in its intended group", () => {
    const fields = fieldsOf(MESH_SETTINGS_SECTIONS);
    expect(fields).toEqual([
      "mesher", "domain", "domain_part", "box", "margin", "two_d", "plane", "thickness", "wedge_angle",
      "separate_bodies", "shared_faces", "volume_fill", "filler", "fill_growth", "outer_box", "sweep_layers", "sweep_ratio", "sweep_thin", "along_size",
      "base_size", "surface_size", "max_cells",
      "curvature_angle", "curvature_source", "gap_cells", "part_gap_cells", "triangle_cells", "smallest_size", "largest_gap", "sticky_gap", "size_rows", "keep_thin_passages", "open_touching",
      "mark_edges", "shortest_edge", "surface_step", "surface_step_size", "wrap_gap", "wrap_centre", "wrap_size", "clean_holes", "clean_pieces", "fit_passes", "fit_step", "fit_move", "fit_smoothing", "feature_angle",
      "layers", "layer_mode", "expansion_ratio", "final_ratio", "first_layer_height", "min_thickness_ratio", "layer_feature_angle",
      "total_layer_thickness", "layer_aspect_ratio", "outer_layers", "outer_ratio", "layer_fit", "max_layer_step", "layer_exit_angle", "layer_smoothing", "smoothing_skewness", "smoothing_angle", "layer_evenness", "layer_gap_share",
      "stop_after", "improve_mesh", "join_bad_cells", "strict_features", "cell_finish", "core_rows",
      "mesh_check", "max_non_ortho", "max_skewness", "accept_unassigned", "host", "cores", "speed",
    ]);
    expect(fields).toHaveLength(new Set(fields).size);
    // Every mesh setting the user can edit is in a section (the mesh node's other params are not settings).
    // The finer ones (ADR-0070) are checked against the core in `meshControls.test.ts`.
    const finer = [...AUTOMATIC_SIZE_FIELDS, ...SURFACE_FIELDS, ...FINER_LAYER_FIELDS, ...SWEEP_FIELDS, ...FILL_FIELDS, ...BODIES_FIELDS, ...FINISH_FIELDS];
    for (const name of fields.filter((f) => !finer.includes(f))) expect(MESH_NAMES).toContain(name);
  });

  it("filters mesh controls by mesher, domain, and layer mode while retaining extensions", () => {
    const snappyBox = { mesher: "snappy", domain: "box", layerMode: "first_height" } as const;
    expect(meshSettingIncluded("box", snappyBox)).toBe(true);
    expect(meshSettingIncluded("domain_part", snappyBox)).toBe(false);
    expect(meshSettingIncluded("margin", snappyBox)).toBe(true);
    expect(meshSettingIncluded("surface_size", snappyBox)).toBe(true);
    expect(meshSettingIncluded("final_ratio", snappyBox)).toBe(false);
    expect(meshSettingIncluded("first_layer_height", snappyBox)).toBe(true);
    expect(meshSettingIncluded("speed", snappyBox)).toBe(true);
    expect(meshSettingIncluded("extension_field", snappyBox)).toBe(true);

    const blockPart = { mesher: "blockmesh", domain: "part", layerMode: "final_ratio" } as const;
    expect(meshSettingIncluded("domain_part", blockPart)).toBe(true);
    expect(meshSettingIncluded("box", blockPart)).toBe(false);
    expect(meshSettingIncluded("margin", blockPart)).toBe(true);
    expect(meshSettingIncluded("layers", blockPart)).toBe(false);
    expect(meshSettingIncluded("speed", blockPart)).toBe(false);
  });
});
