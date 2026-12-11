/**
 * The data behind the Guided cards' "More ... settings in the full tree" link: for each step, the stage, the node
 * and what the tree holds beyond the card. Pure, so it is tested without a window; `fullTree.ts` does the switch.
 */
import type { NodeSummary } from "../api/types";
import type { Stage } from "../state/store";
import type { GuidedStep } from "./guidedModel";

function atPath(node: NodeSummary | null, path: string): NodeSummary | null {
  if (node === null) return null;
  if (node.path === path) return node;
  for (const child of (node as NodeSummary & { children?: NodeSummary[] }).children ?? []) {
    const found = atPath(child, path);
    if (found !== null) return found;
  }
  return null;
}

export interface FullTreeTarget {
  stage: Stage;
  /** The node to select, the first that exists. */
  paths: readonly string[];
  /** What the tree holds beyond the card, for the link's tooltip. */
  more: string;
}

export const FULL_TREE: Record<GuidedStep["id"], FullTreeTarget> = {
  geometry: {
    stage: "Geometry",
    paths: ["/geometry"],
    more: "Every body and the operation that made it, its dimensions and parameters, tags and the faces they hold, body checks.",
  },
  fluid: {
    stage: "Physics",
    paths: ["/physics/materials", "/physics"],
    more: "Each material's properties and their temperature dependence, regions per body, solids for heat transfer, parameters.",
  },
  boundaries: {
    stage: "Physics",
    paths: ["/physics"],
    more: "Every boundary's kind and values: turbulence at inlets, time profiles, mass-flow inlets, wall heat flux or temperature, symmetry and slip walls.",
  },
  mesh: {
    stage: "Mesh",
    paths: ["/mesh/settings", "/mesh"],
    more: "Surface and refinement sizes, the domain box, layer thickness and growth, feature angle, quality limits, the cell cap and the host.",
  },
  run: {
    stage: "Solve",
    paths: ["/solver/settings", "/solver"],
    more: "Relaxation factors, write interval, transient controls, initial turbulence, reference conditions, the host and the result slice.",
  },
  results: {
    stage: "Results",
    paths: ["/results"],
    more: "Every field and surface, probes, plots, monitors and the report.",
  },
  optimise: {
    stage: "Explore",
    paths: ["/studies"],
    more: "Studies, their parameters and objectives, design tables and plots.",
  },
};

/** The node a step's link selects, or null when the project has none of its paths. `find` is the store's
 * `findByPath` in the app (it reads the tree's path index); the plain walk serves the tests. */
export function fullTreeNode(
  tree: NodeSummary | null,
  step: GuidedStep["id"],
  find: (tree: NodeSummary | null, path: string) => NodeSummary | null = atPath,
): NodeSummary | null {
  for (const path of FULL_TREE[step].paths) {
    const found = find(tree, path);
    if (found !== null) return found;
  }
  return null;
}
