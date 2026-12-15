import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { readBoundaries } from "../guided/guidedTree";
import { KINDS, VELOCITY, WALL } from "../setup/kindFixtures";
import { boundaryNodes, copyCall, copyChoices, moreRowFields, setCall, sharedFields, sharedValues } from "./boundaryTogether";
import { formFields, saysSomething } from "./conditions";

function boundary(name: string, params: Record<string, unknown>, displays: Record<string, string> = {}): NodeSummary {
  return { id: `n_${name}`, name, path: `/regions/fluid/boundaries/${name}`, type: "boundary", status: "ok", params, displays } as unknown as NodeSummary;
}

const HOT = boundary("hot", { kind: "velocity_inlet", velocity: { value: 2 }, temperature: { value: 350 } }, { velocity: "2 m/s" });
const COLD = boundary("cold", { kind: "velocity_inlet", velocity: { value: 2 }, temperature: { value: 300 } }, { velocity: "2 m/s" });
const SIDE = boundary("side", { kind: "wall" });
const TREE = { id: "r", name: "p", path: "/", type: "root", params: {}, children: [{ id: "g", name: "regions", path: "/regions", type: "group", params: {}, children: [HOT, COLD, SIDE] }] } as unknown as NodeSummary;

describe("boundaries changed together", () => {
  it("sends one command for one boundary or several", () => {
    expect(setCall(["a"], "velocity", 2)).toEqual({ command: "boundary.set", params: { boundary: "a", values: { velocity: 2 } } });
    expect(setCall(["a", "b"], "velocity", 2)).toEqual({ command: "boundary.set_many", params: { boundaries: ["a", "b"], values: { velocity: 2 } } });
    expect(copyCall("a", ["a", "b"])).toEqual({ command: "boundary.copy", params: { source: "a", to: ["b"] } });
  });

  it("offers the fields every one of them uses, without what the physics leaves out", () => {
    const laminar = { energy: true, turbulence: "laminar" };
    expect(Object.keys(sharedFields(VELOCITY, [HOT, COLD], laminar))).toEqual(["direction", "velocity", "temperature"]);
    const heated = boundary("heated", { kind: "wall", thermal: "temperature" });
    expect(Object.keys(sharedFields(WALL, [SIDE, heated], laminar))).toEqual(["shear", "thermal"]);
  });

  it("shows what they agree on and marks the rest mixed", () => {
    const { values, displays, mixed } = sharedValues([HOT, COLD], ["velocity", "temperature"]);
    expect(values).toEqual({ velocity: { value: 2 } });
    expect(displays).toEqual({ velocity: "2 m/s" });
    expect([...mixed]).toEqual(["temperature"]);
  });

  it("copies to each other boundary, or to every other one of the kind", () => {
    const all = boundaryNodes(TREE);
    expect(all.map((n) => n.name)).toEqual(["hot", "cold", "side"]);
    expect(copyChoices(HOT, all, "Inlet").map((c) => c.label)).toEqual(["cold", "side"]);
    const third = boundary("third", { kind: "velocity_inlet" });
    expect(copyChoices(HOT, [...all, third], "Inlet")[0]).toEqual({ label: "Every other inlet (2)", to: ["n_cold", "n_third"] });
  });
});

describe("a row and its other values", () => {
  it("leads a wall with its motion once it has one", () => {
    expect(formFields(WALL, {})).toEqual([]);
    expect(formFields(WALL, { shear: "moving" }).map((p) => p.name)).toEqual(["velocity_x"]);
    expect(formFields(WALL, { shear: "rotating" }).map((p) => p.name)).toEqual(["rotation_speed"]);
  });

  it("shows under More what the row does not, and no roughness for a laminar flow", () => {
    const physics = { energy: false, turbulence: "laminar" };
    expect(Object.keys(moreRowFields(WALL, SIDE, [], physics))).toEqual(["shear"]);
    expect(Object.keys(moreRowFields(WALL, SIDE, [], { energy: true, turbulence: "kEpsilon" }))).toEqual(["shear", "thermal", "roughness_height"]);
    expect(Object.keys(moreRowFields(VELOCITY, HOT, ["velocity"], physics))).toEqual(["direction"]);
  });

  it("leaves a roughness or a swirl of zero off the row", () => {
    expect(saysSomething("roughness_height", { value: 0 })).toBe(false);
    expect(saysSomething("roughness_height", { value: 1e-5 })).toBe(true);
    expect(saysSomething("velocity", { value: 0 })).toBe(true);
  });

  it("says how a wall moves and edits an outlet's share in percent", () => {
    const rows = (params: Record<string, unknown>) => readBoundaries({ ...TREE, children: [{ ...TREE.children![0]!, children: [boundary("b", params)] }] } as NodeSummary)[0]!;
    expect(rows({ kind: "wall", shear: "rotating" }).valueText).toBe("rotating");
    const share = rows({ kind: "mass_flow_outlet", outlet_flow: "fraction", flow_fraction: 0.3 });
    expect(share.editable?.param).toBe("flow_fraction");
    expect(share.value).toBeCloseTo(30);
    expect(rows({ kind: "velocity_inlet", direction: "components" }).editable).toBeNull();
    expect(KINDS.some((k) => k.id === "mass_flow_outlet")).toBe(true);
  });
});
