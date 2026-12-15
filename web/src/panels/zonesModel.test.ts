import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { buildOutline, resolveIn } from "./outlineModel";
import { curveText, figure, parseCurve, readZones, zoneBodies, zoneSummary } from "./zonesModel";

const ENTRY = {
  id: "n_1",
  name: "filter",
  kind: "porous_zone",
  body: { id: "n_b", name: "block" },
  placement: "inside",
  box: [0, 0, 0, 1, 2, 3],
  uses: ["direction_1", "curve"],
  fit: { darcy: 5e7, forchheimer: 400, points: [[0.5, 12, 12.5]], max_error: 0.04 },
  walls: [],
  problem: "",
};

describe("body zones", () => {
  it("reads zone.list and leaves out what is not a zone", () => {
    const zones = readZones({ zones: [ENTRY, { id: "n_2", kind: "wall" }, null] });
    expect(zones).toHaveLength(1);
    expect(zones[0]).toMatchObject({ inside: true, bodyName: "block", fit: { darcy: 5e7, maxError: 0.04 } });
    expect(zones[0].outline).toHaveLength(12 * 6);
    expect(zoneSummary(zones[0])).toBe("Porous · block");
    expect(readZones(undefined)).toEqual([]);
  });

  it("names a wall in no boundary by its patch, which is what the server takes", () => {
    const walls = [{ patch: "shaft", boundary: "n_w", state: "turns" }, { patch: "unassigned", boundary: null, state: "partly" }];
    expect(readZones({ zones: [{ ...ENTRY, kind: "rotating_zone", walls }] })[0].walls.map((w) => w.ref)).toEqual(["n_w", "unassigned"]);
  });

  it("reads a pasted curve and says which line is wrong", () => {
    expect(parseCurve("0.5, 12\n\n1\t40\r\n2;150")).toEqual({ points: [[0.5, 12], [1, 40], [2, 150]], error: "" });
    expect(parseCurve("0.5, 12\nfast, 3").error).toBe("Line 2 is not two numbers");
    expect(curveText([[0.5, 12], [1, 40]])).toBe("0.5, 12\n1, 40");
  });

  it("offers the picked body first and no body left out", () => {
    const bodies = [{ id: "a", name: "duct", role: "fluid" }, { id: "b", name: "chip", role: "solid" }, { id: "c", name: "jig", role: "left_out" }];
    expect(zoneBodies(bodies, ["b"]).map((b) => b.name)).toEqual(["chip", "duct"]);
  });

  it("shows three figures", () => {
    expect([figure(0), figure(5e7), figure(400.4)]).toEqual(["0", "5.00e+7", "400"]);
  });
});

describe("the tree", () => {
  it("puts a region's zones under it, and no zone among the boundaries", () => {
    const node = (id: string, type: string, path: string, children: NodeSummary[] = []): NodeSummary => ({ id, name: path.split("/").at(-1) ?? "", type, path, params: {}, children }) as unknown as NodeSummary;
    const zones = node("g_z", "group", "/regions/fluid/zones", [node("n_z", "porous_zone", "/regions/fluid/zones/filter")]);
    const walls = node("g_b", "group", "/regions/fluid/boundaries", [node("n_b", "boundary", "/regions/fluid/boundaries/inlet")]);
    const tree = node("root", "project", "/", [node("g_r", "group", "/regions", [node("n_r", "region", "/regions/fluid", [walls, zones])])]);
    const physics = buildOutline(tree, resolveIn(tree)).sections.find((s) => JSON.stringify(s).includes("n_r"));
    const text = JSON.stringify(physics);
    expect(text.match(/"n_z"/g)).toHaveLength(1);
    expect(text).toContain("filter");
  });
});
