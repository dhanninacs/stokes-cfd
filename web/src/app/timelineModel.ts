/** What the timeline shows, read off the tree. Pure: the tests run in Node. */
import type { NodeSummary } from "../api/types";
import { implicitTitle } from "../state/implicitFields";
import { isOperationNode } from "../panels/bodySteps";

export interface Feature {
  id: string;
  /** What the user or the recipe called it. */
  name: string;
  /** What it is: "Fillet", "Box", "Sketch · Pull". */
  title: string;
  type: string;
  state: "ok" | "stale" | "failed";
  error: string;
  outputs: string[];
  node: NodeSummary;
}

/** The operations of the model, in the order the tree holds them. */
export function featuresOf(tree: NodeSummary | null): Feature[] {
  const geometry = tree?.children?.find((c) => c.path === "/geometry");
  const group = geometry?.children?.find((c) => c.path === "/geometry/operations");
  return (group?.children ?? []).filter(isOperationNode).map((node) => ({
    id: node.id,
    name: node.name,
    title: implicitTitle(node.type, node.params as Record<string, unknown>) ?? node.type.replace(/_/g, " "),
    type: node.type,
    state: node.status === "failed" ? "failed" : node.status === "stale" ? "stale" : "ok",
    error: typeof node.meta?.error === "string" ? node.meta.error : "",
    outputs: Array.isArray(node.params.outputs) ? node.params.outputs.filter((o): o is string => typeof o === "string") : [],
    node,
  }));
}

const BY_TITLE: Readonly<Record<string, string>> = {
  Box: "solid-box",
  Cylinder: "solid-cylinder",
  Sphere: "solid-sphere",
  Ring: "solid-torus",
  Prism: "solid-prism",
  Airfoil: "solid-wing",
  Patch: "solid-patch",
  Fillet: "solid-fillet",
  Chamfer: "solid-chamfer",
  Move: "transform-translate",
  Rotate: "transform-rotate",
  Mirror: "transform-mirror",
  Scale: "transform-scale",
  Union: "combine-union",
  Subtract: "combine-difference",
  Intersect: "combine-intersection",
  Split: "combine-split",
  "Linear pattern": "pattern-linear",
  "Polar pattern": "pattern-polar",
  "Grid pattern": "pattern-grid",
};
const BY_TYPE: Readonly<Record<string, string>> = {
  solid_sketch: "sketch-new",
  implicit_sketch: "sketch-new",
  pipe: "solid-pipe",
  coil: "solid-coil",
  transition: "solid-transition",
  hollow: "solid-shell",
  thicken: "solid-thicken",
  push_pull: "solid-push",
  hole: "solid-hole",
  implicit_lattice: "modify-lattice",
  implicit_offset: "modify-offset",
  implicit_convert: "field-implicit",
  to_solid: "field-solid",
  flow_volume: "fluid-volume",
  enclosure: "fluid-enclosure",
  defeature: "fluid-remove",
  unify: "fluid-merge",
  cap: "fluid-cap",
};

/** The ribbon tool whose icon stands for the feature. */
export function featureTool(feature: Pick<Feature, "title" | "type">): string {
  return BY_TITLE[feature.title] ?? BY_TYPE[feature.type] ?? "";
}
