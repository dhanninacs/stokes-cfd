import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { GUIDED_STEPS } from "./guidedModel";
import { FULL_TREE, fullTreeNode } from "./fullTreeModel";

function node(path: string, children: NodeSummary[] = []): NodeSummary {
  return { id: `n${path}`, type: "group", name: path.split("/").pop() || "root", status: "ok", params: {}, path, children_count: children.length, children } as unknown as NodeSummary;
}

describe("the full tree from a Guided step", () => {
  it("names a stage, a node and what the tree holds for every step", () => {
    for (const step of GUIDED_STEPS) {
      expect(FULL_TREE[step].paths.length).toBeGreaterThan(0);
      expect(FULL_TREE[step].more.length).toBeGreaterThan(20);
    }
  });

  it("selects the first of the step's paths the project has", () => {
    const tree = node("/", [node("/solver", [node("/solver/settings")]), node("/mesh")]);
    expect(fullTreeNode(tree, "run")?.path).toBe("/solver/settings");
    expect(fullTreeNode(tree, "mesh")?.path).toBe("/mesh");
    expect(fullTreeNode(tree, "geometry")).toBeNull();
  });
});
