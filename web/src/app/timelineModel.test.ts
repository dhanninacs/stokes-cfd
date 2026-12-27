import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { TOOL_ICONS } from "./buildTools";
import { featuresOf, featureTool } from "./timelineModel";

const node = (id: string, type: string, path: string, more: object = {}, children: unknown[] = []) => ({ id, type, name: id, status: "ok", path, children_count: 0, params: {}, children, ...more });
const op = (id: string, type: string, params: object, more: object = {}) => node(id, type, `/geometry/operations/${id}`, { params: { outputs: [], ...params }, ...more });
const tree = (ops: unknown[]) => node("root", "project", "/", {}, [node("g", "group", "/geometry", {}, [node("os", "group", "/geometry/operations", {}, ops)])]) as unknown as NodeSummary;

describe("the timeline", () => {
  it("lists the features in order, by what they are, with what is wrong", () => {
    const found = featuresOf(
      tree([
        op("disc", "solid_sketch", { profile: "circle", method: "extrude", outputs: ["p1"] }),
        op("rim", "edge_blend", { kind: "fillet" }, { status: "failed", meta: { error: "does not fit" } }),
        op("bank", "pattern_solid", { kind: "grid" }, { status: "stale" }),
      ]),
    );
    expect(found.map((f) => [f.name, f.title, f.state])).toEqual([
      ["disc", "Cylinder", "ok"],
      ["rim", "Fillet", "failed"],
      ["bank", "Grid pattern", "stale"],
    ]);
    expect(found[1]!.error).toBe("does not fit");
    expect(featuresOf(null)).toEqual([]);
  });

  it("has the ribbon's icon for each kind of feature", () => {
    const kinds: Array<[string, object]> = [
      ["solid_sketch", { profile: "airfoil", method: "extrude" }],
      ["solid_sketch", { profile: "custom", method: "extrude" }],
      ["solid_sketch", { combine: "imprint" }],
      ["pipe", {}],
      ["coil", {}],
      ["transition", {}],
      ["edge_blend", { kind: "chamfer" }],
      ["hollow", {}],
      ["thicken", {}],
      ["push_pull", {}],
      ["hole", {}],
      ["split_solid", {}],
      ["pattern_solid", { kind: "polar" }],
      ["transform", { kind: "mirror" }],
      ["boolean", { op: "cut" }],
    ];
    for (const [type, params] of kinds) {
      const [feature] = featuresOf(tree([op("f", type, params)]));
      expect(TOOL_ICONS[featureTool(feature!)], `${type} ${feature!.title}`).toBeDefined();
    }
  });
});
