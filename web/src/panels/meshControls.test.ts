import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { AUTOMATIC_SIZE_FIELDS, BODIES_FIELDS, FILL_FIELDS, FINER_LAYER_FIELDS, FINISH_FIELDS, SURFACE_FIELDS, SWEEP_FIELDS, everyBodySetting, finerMeshContext, finerSettingIncluded, meshOptionLabel, offeredChoices } from "./meshControls";

const SOURCE = readFileSync("../stokes/mesh/controls.py", "utf8");
const ALL = [...AUTOMATIC_SIZE_FIELDS, ...SURFACE_FIELDS, ...FINER_LAYER_FIELDS, ...SWEEP_FIELDS, ...FILL_FIELDS, ...BODIES_FIELDS, ...FINISH_FIELDS];
const shows = (name: string, params: Record<string, unknown>) =>
  finerSettingIncluded(name, { mesher: String(params.mesher), layerMode: String(params.layer_mode ?? "final_ratio"), ...finerMeshContext(params) });

import { noTwoD } from "./TwoDControls";

describe("the finer mesh settings", () => {
  it("are the ones the core has", () => {
    const names = [...SOURCE.matchAll(/^ {8}(?:length|number|count|switch|choice|place)\(\s*"([a-z_]+)"/gm)].map((m) => m[1]);
    expect(new Set(names)).toEqual(new Set(ALL));
    expect(ALL).toHaveLength(new Set(ALL).size);
  });

  it("show their limits only when a rule is on", () => {
    expect(shows("smallest_size", { mesher: "cfmesh" })).toBe(false);
    expect(shows("smallest_size", { mesher: "cfmesh", gap_cells: 4 })).toBe(true);
    expect(shows("curvature_source", { mesher: "cfmesh", gap_cells: 4 })).toBe(false);
    expect(shows("curvature_source", { mesher: "cfmesh", curvature_angle: 15 })).toBe(true);
    expect(shows("outer_ratio", { mesher: "cfmesh", outer_layers: 0 })).toBe(false);
    expect(shows("outer_ratio", { mesher: "cfmesh", outer_layers: 2 })).toBe(true);
    expect(shows("wrap_gap", { mesher: "cfmesh", surface_step: "remesh" })).toBe(false);
    expect(shows("wrap_gap", { mesher: "cfmesh", surface_step: "wrap" })).toBe(true);
    expect([shows("clean_holes", { mesher: "cfmesh", surface_step: "clean" }), shows("clean_holes", { mesher: "cfmesh", surface_step: "wrap" })]).toEqual([true, false]);
    expect([shows("wrap_size", { mesher: "cfmesh", surface_step: "wrap" }), shows("wrap_size", { mesher: "cfmesh" })]).toEqual([true, false]);
    expect([shows("join_bad_cells", { mesher: "cfmesh", improve_mesh: true }), shows("join_bad_cells", { mesher: "cfmesh" })]).toEqual([true, false]);
    expect(["poly_hexcore", "tetrahedra"].map((volume_fill) => shows("outer_box", { mesher: "filled", volume_fill }))).toEqual([true, false]);
    expect([shows("filler", { mesher: "filled" }), shows("filler", { mesher: "cfmesh" })]).toEqual([true, false]);
    expect(shows("core_rows", { mesher: "cfmesh", cell_finish: "hex_core" })).toBe(true);
    expect(shows("smoothing_skewness", { mesher: "cfmesh" })).toBe(false);
    expect(shows("smoothing_skewness", { mesher: "cfmesh", layer_smoothing: "limits" })).toBe(true);
  });

  it("show only for a mesher that reads them", () => {
    for (const name of ["curvature_angle", "surface_step", "layer_fit", "mark_edges"]) {
      expect(shows(name, { mesher: "cfmesh" })).toBe(true);
      expect(shows(name, { mesher: "snappy" })).toBe(false);
    }
    expect(shows("mark_edges", { mesher: "polyhex" })).toBe(false);
    expect(shows("shortest_edge", { mesher: "cfmesh" })).toBe(false);
    expect(shows("shortest_edge", { mesher: "cfmesh", mark_edges: true })).toBe(true);
    expect(shows("sweep_layers", { mesher: "swept" })).toBe(true);
    expect(shows("sweep_layers", { mesher: "cfmesh" })).toBe(false);
    expect(shows("surface_step", { mesher: "swept" })).toBe(false);
    expect(shows("fit_passes", { mesher: "cfmesh" })).toBe(true);
    expect(["cfmesh_tet", "structured", "swept", "snappy", "blockmesh"].map((m) => noTwoD(m) === "")).toEqual([false, false, true, true, true]);
    expect(shows("fit_passes", { mesher: "snappy" })).toBe(false);
    expect(shows("sweep_layers", { mesher: "swept", two_d: "planar" })).toBe(false);
    expect(shows("separate_bodies", { mesher: "swept", two_d: "planar" })).toBe(true);
    expect(shows("separate_bodies", { mesher: "cfmesh", two_d: "planar" })).toBe(false);
    expect(shows("along_size", { mesher: "swept" })).toBe(false);
    for (const [name, yes] of [["along_size", true], ["curvature_angle", false], ["layer_fit", false], ["improve_mesh", true]] as const) expect(shows(name, { mesher: "structured" })).toBe(yes);
    expect(shows("improve_mesh", { mesher: "blockmesh" })).toBe(true);
    expect(shows("cell_finish", { mesher: "snappy", two_d: "planar" })).toBe(false);
    expect(shows("total_layer_thickness", { mesher: "snappy", layer_mode: "total" })).toBe(true);
    expect(shows("total_layer_thickness", { mesher: "gmsh", layer_mode: "total" })).toBe(false);
  });

  it("of the fill from a surface mesh are only the ones it reads", () => {
    for (const name of ["volume_fill", "fill_growth", "curvature_angle", "surface_step", "stop_after", "core_rows"]) expect(shows(name, { mesher: "filled" })).toBe(true);
    expect(shows("shared_faces", { mesher: "filled" })).toBe(true);
    for (const name of ["gap_cells", "mark_edges", "fit_passes", "layer_fit", "improve_mesh", "cell_finish", "separate_bodies", "strict_features", "smallest_size"]) expect(shows(name, { mesher: "filled" })).toBe(false);
    expect(shows("smallest_size", { mesher: "filled", curvature_angle: 15 })).toBe(true);
    expect(shows("core_rows", { mesher: "filled", volume_fill: "polyhedra" })).toBe(false);
    expect(shows("total_layer_thickness", { mesher: "filled", layer_mode: "total" })).toBe(true);
    expect(shows("volume_fill", { mesher: "cfmesh" })).toBe(false);
    expect(noTwoD("filled")).not.toBe("");
    const all = { stop_after: { enum: ["finished", "sizes", "surface", "layers"] }, surface_step: { enum: ["none", "remesh", "wrap"] }, host: {} };
    expect(offeredChoices(all, "cfmesh", {})).toBe(all);
    expect(offeredChoices(all, "filled", { surface_step: "remesh" })).toEqual({ stop_after: { enum: ["finished", "surface"] }, surface_step: { enum: ["none", "remesh", "wrap"] }, host: {} });
  });

  it("read as words", () => {
    for (const [name, constant] of [["volume_fill", "VOLUME_FILLS"], ["cell_finish", "CELL_FINISHES"], ["surface_step", "SURFACE_STEPS"], ["layer_fit", "LAYER_FITS"], ["layer_smoothing", "LAYER_SMOOTHING"], ["thin_places", "THIN_PLACES"], ["curvature_source", "CURVATURE_SOURCES"], ["sharp_edges", "SHARP_EDGES"]]) {
      const body = SOURCE.split(`${constant}: tuple[str, ...] = (`)[1].split(")")[0];
      for (const [, value] of body.matchAll(/"([a-z_]+)"/g)) expect(meshOptionLabel(name, value)).not.toBe(value);
    }
    expect(meshOptionLabel("domain", "part")).toBe("part");
  });
});

describe("the setting that takes every body", () => {
  it("is each mesher's own, and null where there is none to set", () => {
    expect(everyBodySetting("swept", { two_d: "planar" })).toBe("separate_bodies");
    expect(everyBodySetting("cfmesh", {})).toBe("separate_bodies");
    expect(everyBodySetting("cfmesh", { shared_faces: true })).toBe("shared_faces");
    expect(everyBodySetting("filled", {})).toBe("shared_faces");
    for (const mesher of ["snappy", "blockmesh", "structured", "gmsh"]) expect(everyBodySetting(mesher, {})).toBeNull();
    expect(everyBodySetting("cfmesh", { two_d: "planar" })).toBeNull();
    expect(everyBodySetting("cfmesh", { domain: "box" })).toBeNull();
  });
});
