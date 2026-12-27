/**
 * The modeller's tools in Solid mode (ADR-0065), as data: exact B-rep bodies, in the groups the ribbon and
 * the Create menu show for the implicit tools (`createEntries.ts`), with the same entry shape.
 *
 * - **Sketch**: the sketcher; it draws on a picked flat face, or on a world plane.
 * - **Shape**: boxes, cylinders and the rest are named profiles pulled or revolved (`solid_sketch`), so each has
 *   the pull handle and can be joined to or cut from a picked body; a pipe and a transition stand on their own.
 * - **Feature**: what is done to a body: fillet and chamfer (edges), hole and push or pull (faces), shell.
 * - **Transform**, **Pattern**, **Combine**: whole bodies, imported ones included.
 *
 * An entry says what it `needs`, so pressing one without the pick can turn the right pick mode on.
 *
 * Pure data and pure functions: the tests run in Node.
 */
import { CREATE_COMBINE_ACTION, CREATE_MODIFY_ACTION, CREATE_PATTERN_ACTION, CREATE_SHAPE_ACTION, CREATE_SKETCH_ACTION, CREATE_TRANSFORM_ACTION, NOT_BUILT, SKETCHER_ID, SKETCH_TOOLS, type CreateEntry } from "./createEntries";

/** What the pick holds, as the solid tools read it. */
export interface SolidOptions {
  /** Picked B-rep bodies, those of picked faces and edges included. */
  bodies: number;
  /** Picked bodies that are only a mesh (STL, OBJ): no tool here can change one. */
  foreign: number;
  faces: number;
  edges: number;
  /** Bodies the picked faces or edges are on. */
  owners: number;
  /** Picked bodies made with the implicit tools: every tool reads them, but a pick on one needs its solid. */
  implicit?: number;
  built?: Record<string, boolean>;
}

export const NOT_SOLID = "This body is a mesh, with no surfaces to work on: import it as STEP";
export const PICK_SOLID = "Pick a body first";
export const PICK_ONE = "This works on one body: pick just one";
export const PICK_TWO = "Pick two bodies: Shift-click the second one";
export const PICK_EDGES = "Click the edges to change, then press this again";
export const PICK_FACE = "Click the flat face it goes into, then press this again";
export const PICK_PATCH = "Click the flat face to mark, then press this again";
export const PICK_FACES = "Click the faces to move, then press this again";

/** The drawing tools worth a button here; the sketcher has them all. */
const STARTS: ReadonlySet<string> = new Set(["line", "rectangle", "circle"]);

/** A named profile as the shape it makes: the parameters `solid_sketch` starts with. */
const SHAPES: ReadonlyArray<readonly [string, string, Record<string, unknown>]> = [
  ["box", "Box", { profile: "rectangle", method: "extrude" }],
  ["cylinder", "Cylinder", { profile: "circle", method: "extrude" }],
  ["sphere", "Sphere", { profile: "circle", method: "revolve", axis_distance: 0 }],
  ["torus", "Ring", { profile: "circle", method: "revolve" }],
  ["prism", "Prism", { profile: "polygon", method: "extrude" }],
  ["wing", "Airfoil", { profile: "airfoil", method: "extrude" }],
];

export function solidEntries({ bodies, foreign, faces, edges, owners, implicit = 0, built = {} }: SolidOptions): CreateEntry[] {
  const has = (op: string) => built[op] !== false;
  const leaf = (id: string, label: string, action: string, op: string, params: Record<string, unknown>, enabled: boolean, why = "", needs?: CreateEntry["needs"]): CreateEntry => ({
    id,
    label,
    action,
    op,
    params,
    enabled: enabled && has(op),
    why: has(op) ? why : NOT_BUILT,
    ...(needs === undefined ? {} : { needs }),
  });
  const group = (id: string, label: string, action: string, entries: CreateEntry[]): CreateEntry => ({
    id,
    label,
    action,
    enabled: entries.some((e) => e.enabled),
    why: entries.find((e) => !e.enabled)?.why ?? "",
    entries,
  });

  const one = foreign === 0 && bodies === 1;
  const oneWhy = foreign > 0 ? NOT_SOLID : bodies > 1 ? PICK_ONE : PICK_SOLID;
  const any = foreign === 0 && bodies >= 1;
  const two = foreign === 0 && bodies >= 2;
  const onOne = foreign === 0 && owners === 1;
  /** A tool that reads faces or edges: enabled by them, all on one body. */
  const by = (count: number, words: string): [boolean, string] => [onOne && count > 0, foreign > 0 ? NOT_SOLID : owners > 1 ? PICK_ONE : words];
  const [edged, edgeWhy] = by(edges, PICK_EDGES);
  const [faced, faceWhy] = by(faces, PICK_FACES);
  const [single, singleWhy] = by(faces === 1 ? 1 : 0, faces > 1 ? "A hole goes into one face: pick just one" : PICK_FACE);

  const canSketch = has("solid_sketch");
  const sketchWhy = canSketch ? "" : NOT_BUILT;
  return [
    {
      id: "sketch",
      label: "Sketch",
      action: CREATE_SKETCH_ACTION,
      enabled: canSketch,
      why: sketchWhy,
      entries: [
        { id: SKETCHER_ID, label: "Sketch…", action: CREATE_SKETCH_ACTION, enabled: canSketch, why: sketchWhy },
        ...SKETCH_TOOLS.filter(([tool]) => STARTS.has(tool)).map(([tool, label]) => ({ id: `sketch-${tool}`, label, action: CREATE_SKETCH_ACTION, tool, enabled: canSketch, why: sketchWhy })),
      ],
    },
    group("shape", "Shape", CREATE_SHAPE_ACTION, [
      ...SHAPES.map(([id, label, params]) => leaf(`solid-${id}`, label, CREATE_SHAPE_ACTION, "solid_sketch", params, true)),
      leaf("solid-pipe", "Pipe", CREATE_SHAPE_ACTION, "pipe", {}, true),
      leaf("solid-coil", "Coil", CREATE_SHAPE_ACTION, "coil", {}, true),
      leaf("solid-transition", "Transition", CREATE_SHAPE_ACTION, "transition", {}, true),
    ]),
    group("modify", "Feature", CREATE_MODIFY_ACTION, [
      leaf("solid-fillet", "Fillet", CREATE_MODIFY_ACTION, "edge_blend", { kind: "fillet" }, edged, edgeWhy, "edge"),
      leaf("solid-chamfer", "Chamfer", CREATE_MODIFY_ACTION, "edge_blend", { kind: "chamfer" }, edged, edgeWhy, "edge"),
      leaf("solid-hole", "Hole", CREATE_MODIFY_ACTION, "hole", {}, single, singleWhy, "face"),
      leaf("solid-push", "Push/pull", CREATE_MODIFY_ACTION, "push_pull", {}, faced, faceWhy, "face"),
      // A shell with no face picked is a closed one, so a body is enough.
      // A sketch on the face, marked and not pulled: `startSketch` reads the entry's parameters.
      leaf("solid-patch", "Patch", CREATE_MODIFY_ACTION, "solid_sketch", { combine: "imprint" }, single, faces > 1 ? "A patch goes on one face: pick just one" : PICK_PATCH, "face"),
      leaf("solid-shell", "Shell", CREATE_MODIFY_ACTION, "hollow", {}, one || (onOne && faces > 0), oneWhy, "face"),
      leaf("solid-thicken", "Thicken", CREATE_MODIFY_ACTION, "thicken", {}, one, oneWhy, "body"),
    ]),
    group("fluid", "Fluid", CREATE_MODIFY_ACTION, [
      // Its openings are the picked faces or edges; without a pick it finds the holes itself.
      leaf("fluid-volume", "Volume", CREATE_MODIFY_ACTION, "flow_volume", {}, any || (foreign === 0 && owners > 0), oneWhy, "body"),
      leaf("fluid-enclosure", "Enclosure", CREATE_MODIFY_ACTION, "enclosure", {}, any, oneWhy, "body"),
      leaf("fluid-remove", "Remove", CREATE_MODIFY_ACTION, "defeature", {}, faced, "Click the faces of the fillet, hole or boss to take away, then press this again", "face"),
      leaf("fluid-merge", "Merge", CREATE_MODIFY_ACTION, "unify", {}, any, oneWhy, "body"),
      leaf("fluid-cap", "Close", CREATE_MODIFY_ACTION, "cap", {}, any, oneWhy, "body"),
    ]),
    group("transform", "Transform", CREATE_TRANSFORM_ACTION, [
      leaf("transform-translate", "Move", CREATE_TRANSFORM_ACTION, "transform", { kind: "translate" }, any, oneWhy, "body"),
      leaf("transform-rotate", "Rotate", CREATE_TRANSFORM_ACTION, "transform", { kind: "rotate" }, any, oneWhy, "body"),
      leaf("transform-mirror", "Mirror", CREATE_TRANSFORM_ACTION, "transform", { kind: "mirror" }, any, oneWhy, "body"),
      leaf("transform-scale", "Scale", CREATE_TRANSFORM_ACTION, "transform", { kind: "scale" }, any, oneWhy, "body"),
    ]),
    group("pattern", "Pattern", CREATE_PATTERN_ACTION, [
      leaf("pattern-linear", "Linear", CREATE_PATTERN_ACTION, "pattern_solid", { kind: "linear" }, one, oneWhy, "body"),
      leaf("pattern-polar", "Polar", CREATE_PATTERN_ACTION, "pattern_solid", { kind: "polar" }, one, oneWhy, "body"),
      leaf("pattern-grid", "Grid", CREATE_PATTERN_ACTION, "pattern_solid", { kind: "grid" }, one, oneWhy, "body"),
    ]),
    group("combine", "Combine", CREATE_COMBINE_ACTION, [
      leaf("combine-union", "Union", CREATE_COMBINE_ACTION, "boolean", { op: "fuse" }, two, foreign > 0 ? NOT_SOLID : PICK_TWO, "body"),
      leaf("combine-difference", "Subtract", CREATE_COMBINE_ACTION, "boolean", { op: "cut" }, two, foreign > 0 ? NOT_SOLID : PICK_TWO, "body"),
      leaf("combine-intersection", "Intersect", CREATE_COMBINE_ACTION, "boolean", { op: "common" }, two, foreign > 0 ? NOT_SOLID : PICK_TWO, "body"),
      leaf("combine-blend", "Blend", CREATE_COMBINE_ACTION, "implicit_boolean", { op: "union", blend_radius: "2 [mm]" }, two, foreign > 0 ? NOT_SOLID : PICK_TWO, "body"),
      leaf("combine-split", "Split", CREATE_COMBINE_ACTION, "split_solid", {}, one, oneWhy, "body"),
    ]),
    // The implicit tools read a solid as a field, and give an implicit body; the way back is To solid.
    group("field", "Implicit", CREATE_MODIFY_ACTION, [
      leaf("modify-lattice", "Lattice", CREATE_MODIFY_ACTION, "implicit_lattice", {}, one, oneWhy, "body"),
      leaf("modify-offset", "Offset", CREATE_MODIFY_ACTION, "implicit_offset", { kind: "offset" }, one, oneWhy, "body"),
      leaf("field-solid", "To solid", CREATE_MODIFY_ACTION, "to_solid", {}, any && implicit > 0, implicit > 0 ? oneWhy : "This body is a solid already", "body"),
      leaf("field-implicit", "To implicit", CREATE_MODIFY_ACTION, "implicit_convert", {}, one && implicit === 0, implicit > 0 ? "This body is implicit already" : oneWhy, "body"),
    ]),
  ];
}
