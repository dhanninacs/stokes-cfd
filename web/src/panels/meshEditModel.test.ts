import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { placeable, readEdits } from "./meshEditModel";

describe("changes to the mesh", () => {
  it("reads the server's rows and leaves out what it does not know", () => {
    const plate = { id: "n_1", name: "plate", kind: "plate", uses: ["axis", "centre", 3] };
    expect(readEdits({ edits: [plate, { id: "n_2", name: "x", kind: "melt", uses: [] }, null] })).toEqual([
      { id: "n_1", name: "plate", kind: "plate", uses: ["axis", "centre"] },
    ]);
    expect(readEdits({ edits: [{ id: "n_3", name: "mend", kind: "mend", uses: ["centre", "radius"] }] })).toHaveLength(1);
    expect(readEdits(null)).toEqual([]);
  });

  it("offers the bodies that are simulated and are not the one meshed", () => {
    const node = (id: string, type: string, params: object, children: NodeSummary[] = []) => ({ id, type, name: id, params, children }) as unknown as NodeSummary;
    const parts = [node("tunnel", "part", { simulate: true }), node("wing", "part", { simulate: true }), node("step", "part", { simulate: false })];
    const tree = (domain: string | null) => node("root", "project", {}, [...parts, node("s", "mesh_settings", { domain_part: domain })]);
    expect(placeable(tree("tunnel"))).toEqual([{ id: "wing", name: "wing" }]);
    expect(placeable(tree(null))).toEqual([]);
    expect(placeable(null)).toEqual([]);
  });
});
