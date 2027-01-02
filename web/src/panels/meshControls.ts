import { followsShape, isCfMesh, startsFromSurface } from "./mesherKinds";

/**
 * The finer mesh settings (ADR-0070), mirrored from `stokes/mesh/controls.py`: which section each is
 * in, when it shows, and the words its choices read as. Every one is off by default.
 */

/** What the mesh settings hold that decides which of the finer ones apply. */
export interface FinerMeshContext {
  mesher: string;
  layerMode: string;
  /** Whether any automatic size rule is on: its limits mean nothing without one. */
  sizeRuleOn?: boolean;
  curvatureRuleOn?: boolean;
  surfaceStep?: string;
  marksEdges?: boolean;
  outerLayers?: number;
  cellFinish?: string;
  smoothing?: string;
  volumeFill?: string;
  twoD?: boolean;
  /** Whether bad cells are repaired after meshing. */
  repairs?: boolean;
}

const SIZE_RULES: readonly string[] = ["curvature_angle", "gap_cells", "part_gap_cells", "triangle_cells"];
const SIZE_LIMITS: readonly string[] = ["smallest_size", "largest_gap", "sticky_gap", "size_rows"];

export const AUTOMATIC_SIZE_FIELDS: readonly string[] = ["curvature_angle", "curvature_source", ...SIZE_RULES.slice(1), ...SIZE_LIMITS, "keep_thin_passages", "open_touching"];
export const SURFACE_FIELDS: readonly string[] = ["mark_edges", "shortest_edge", "surface_step", "surface_step_size", "wrap_gap", "wrap_centre", "wrap_size", "clean_holes", "clean_pieces", "fit_passes", "fit_step", "fit_move", "fit_smoothing"];
export const FINER_LAYER_FIELDS: readonly string[] = [
  "total_layer_thickness",
  "layer_aspect_ratio",
  "outer_layers",
  "outer_ratio",
  "layer_fit",
  "max_layer_step",
  "layer_exit_angle",
  "layer_smoothing",
  "smoothing_skewness",
  "smoothing_angle",
  "layer_evenness",
  "layer_gap_share",
];
const SMOOTHING_LIMITS: readonly string[] = ["smoothing_skewness", "smoothing_angle", "layer_evenness", "layer_gap_share"];
export const SWEEP_FIELDS: readonly string[] = ["sweep_layers", "sweep_ratio", "sweep_thin", "along_size"];
/** What the space inside a surface mesh is filled with (ADR-0072). */
export const FILL_FIELDS: readonly string[] = ["volume_fill", "filler", "fill_growth", "outer_box"];
/** What the fill from a surface mesh has of the finer settings; the edges it keeps and the repairs are its own. */
const FILLED_FIELDS: readonly string[] = [
  ...FILL_FIELDS,
  "curvature_angle",
  "smallest_size",
  "surface_step",
  "surface_step_size",
  "wrap_gap",
  "wrap_centre",
  "wrap_size",
  "clean_holes",
  "clean_pieces",
  "total_layer_thickness",
  "layer_aspect_ratio",
  "stop_after",
  "core_rows",
  "shared_faces",
];
/** What a structured grid has of the finer settings; the rest shape cells it does not have. */
const STRUCTURED_FIELDS: readonly string[] = ["along_size", "total_layer_thickness", "layer_aspect_ratio", "improve_mesh", "join_bad_cells"];
export const BODIES_FIELDS: readonly string[] = ["separate_bodies", "shared_faces"];
export const FINISH_FIELDS: readonly string[] = ["stop_after", "improve_mesh", "join_bad_cells", "strict_features", "cell_finish", "core_rows"];

/** The context read from the settings node's stored values. */
export function finerMeshContext(params: Record<string, unknown>): Omit<FinerMeshContext, "mesher" | "layerMode"> {
  const number = (name: string) => (typeof params[name] === "number" ? (params[name] as number) : 0);
  const word = (name: string, otherwise: string) => (typeof params[name] === "string" ? (params[name] as string) : otherwise);
  return {
    curvatureRuleOn: number("curvature_angle") > 0,
    sizeRuleOn: SIZE_RULES.some((name) => number(name) > 0),
    surfaceStep: word("surface_step", "none"),
    marksEdges: params.mark_edges === true,
    outerLayers: number("outer_layers"),
    cellFinish: word("cell_finish", "as_made"),
    smoothing: word("layer_smoothing", "cautious"),
    volumeFill: word("volume_fill", "poly_hexcore"),
    twoD: word("two_d", "off") !== "off",
    repairs: params.improve_mesh === true,
  };
}

/** The setting that makes this mesher take every body, or null when it takes them anyway or cannot. */
export function everyBodySetting(mesher: string, params: Record<string, unknown>): "separate_bodies" | "shared_faces" | null {
  if (params.domain === "box") return null;
  const context: FinerMeshContext = { ...finerMeshContext(params), mesher, layerMode: "" };
  const fits = (name: string) => finerSettingIncluded(name, context) === true;
  if (startsFromSurface(mesher)) return fits("shared_faces") ? "shared_faces" : null;
  if (params.shared_faces === true && fits("shared_faces")) return "shared_faces";
  return fits("separate_bodies") ? "separate_bodies" : null;
}

/** Whether one of the finer settings applies, or undefined for a setting that is not one of them. */
export function finerSettingIncluded(name: string, context: FinerMeshContext): boolean | undefined {
  const filled = startsFromSurface(context.mesher);
  const finer = [...AUTOMATIC_SIZE_FIELDS, ...SURFACE_FIELDS, ...FINER_LAYER_FIELDS, ...SWEEP_FIELDS, ...FILL_FIELDS, ...BODIES_FIELDS, ...FINISH_FIELDS];
  if (filled && finer.includes(name) && !FILLED_FIELDS.includes(name)) return false;
  if (name === "outer_box") return filled && ["poly_hexcore", "hexcore"].includes(context.volumeFill ?? "poly_hexcore");
  if (FILL_FIELDS.includes(name)) return filled;
  if (filled && name === "core_rows") return ["poly_hexcore", "hexcore", "hexahedra"].includes(context.volumeFill ?? "poly_hexcore");
  // What is left of them applies on the same terms as for the cfMesh types.
  const cf = filled || isCfMesh(context.mesher);
  if (context.mesher === "structured" && finer.includes(name) && !STRUCTURED_FIELDS.includes(name)) return false;
  if (name === "along_size") return context.mesher === "structured";
  if (name === "separate_bodies") return cf && (!context.twoD || context.mesher === "swept");
  if (BODIES_FIELDS.includes(name)) return cf && !context.twoD;
  if (SWEEP_FIELDS.includes(name)) return context.mesher === "swept" && !context.twoD;
  // A swept mesh is made from the exact outline.
  if (SURFACE_FIELDS.includes(name) && context.mesher === "swept") return false;
  if (SIZE_RULES.includes(name) || name === "keep_thin_passages" || name === "open_touching" || name === "surface_step") return cf;
  if (name === "curvature_source") return cf && context.curvatureRuleOn === true;
  if (SIZE_LIMITS.includes(name)) return cf && context.sizeRuleOn === true;
  // The poly-hexcore dual finds its own edges.
  if (name === "mark_edges") return cf && context.mesher !== "polyhex";
  if (name === "shortest_edge") return cf && context.mesher !== "polyhex" && context.marksEdges === true;
  if (name === "surface_step_size") return cf && (context.surfaceStep ?? "none") !== "none";
  if (name.startsWith("wrap_")) return cf && context.surfaceStep === "wrap";
  if (name === "clean_holes" || name === "clean_pieces") return cf && context.surfaceStep === "clean";
  if (name.startsWith("fit_")) return cf;
  if (name === "total_layer_thickness") return (cf || context.mesher === "snappy") && ["total", "first_and_total"].includes(context.layerMode);
  if (name === "layer_aspect_ratio") return cf && context.layerMode === "aspect_ratio";
  if (name === "outer_ratio") return cf && (context.outerLayers ?? 0) > 0;
  if (SMOOTHING_LIMITS.includes(name)) return cf && context.smoothing === "limits";
  if (["outer_layers", "layer_fit", "max_layer_step", "layer_exit_angle", "layer_smoothing"].includes(name)) return cf;
  if (name === "improve_mesh") return true;
  if (name === "join_bad_cells") return context.repairs === true;
  if (name === "stop_after" || name === "strict_features") return cf && context.mesher !== "swept";
  if (name === "cell_finish") return !context.twoD;
  if (name === "core_rows") return followsShape(context.mesher) && context.cellFinish === "hex_core";
  return undefined;
}

const OPTION_LABELS: Record<string, Record<string, string>> = {
  layer_mode: {
    final_ratio: "Last layer, by cell size",
    first_height: "First layer height",
    total: "Total thickness",
    first_and_total: "First height and total",
    aspect_ratio: "First layer aspect ratio",
  },
  curvature_source: { triangles: "The surface shown", exact: "The CAD shape" },
  layer_smoothing: { cautious: "Unless the mesh gets worse", limits: "Within limits", off: "No" },
  sharp_edges: { keep: "Keep", smooth: "Smooth them out" },
  align_cells: { free: "As they fall", along: "Along this face" },
  auto_sizes: { follow: "May make cells smaller", fixed: "Leave the cells as set" },
  thin_places: { follow: "As the mesh settings say", keep: "Keep", remove: "Leave out" },
  layer_fit: { squeeze: "Squeeze all layers", drop: "Drop the outer layers", exact: "Make room for them" },
  surface_step: { none: "As it is", remesh: "Even out the triangles", wrap: "Wrap and close gaps", pinch: "Close up tiny details", clean: "Clean a scan or old STL" },
  cell_finish: {
    as_made: "As the mesher makes them",
    standard_shapes: "No polyhedra",
    hex_core: "Tetrahedra at walls, hexahedra inside",
    tetrahedra: "Tetrahedra only",
    all_hex: "Hexahedra only",
  },
  stop_after: { finished: "No, the finished mesh", sizes: "Cell sizes", surface: "The surface", layers: "First layers" },
  volume_fill: { poly_hexcore: "Cubes and polyhedra", polyhedra: "Polyhedra", hexcore: "Cubes and tetrahedra", hexahedra: "Hexahedra from the walls", tetrahedra: "Tetrahedra" },
  filler: { automatic: "Gmsh, else our own", gmsh: "Gmsh", own: "Our own" },
  outer_box: { cubes: "Cubes right up to it", surface: "From its surface" },
  two_d: { off: "Off", planar: "Planar", axisymmetric: "Axisymmetric" },
  speed: { balanced: "Balanced", fast: "Fast" },
  mesh_check: { fast: "Fast, on all cores set", openfoam: "OpenFOAM's checkMesh" },
};

/** The settings with only the choices a mesher has; one that is set stays, so that it can be seen and changed. */
export function offeredChoices<T extends { enum?: unknown[] }>(properties: Record<string, T>, mesher: string, values: Record<string, unknown>): Record<string, T> {
  if (!startsFromSurface(mesher)) return properties;
  // Its surface mesh is what a preview can show, and it is evened out in any case.
  const left: Record<string, readonly string[]> = { stop_after: ["sizes", "layers"], surface_step: ["remesh"] };
  return Object.fromEntries(
    Object.entries(properties).map(([name, schema]) =>
      name in left && schema.enum ? [name, { ...schema, enum: schema.enum.filter((v) => !left[name].includes(String(v)) || values[name] === v) }] : [name, schema],
    ),
  );
}

/** The word a mesh setting's choice shows: its label, or the stored value. */
export function meshOptionLabel(name: string, value: string): string {
  return OPTION_LABELS[name]?.[value] ?? value;
}
