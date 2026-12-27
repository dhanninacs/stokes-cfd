/** The Solid mode's tools (ADR-0065) and the pure rules behind their cards, the sketcher and the pull handle. */
import { describe, expect, it } from "vitest";
import { NOT_SOLID, PICK_EDGES, PICK_FACE, PICK_ONE, PICK_TWO, solidEntries, type SolidOptions } from "./solidEntries";
import { TOOL_ICONS } from "./buildTools";
import { planeOfFace } from "../direct/plane";
import { pullOf, signedDepth } from "../direct/opPull";
import { nextPoint, parseMm, pathToMm } from "../panels/pathModel";
import { targetAndTools } from "../panels/bodySteps";
import { implicitShows, implicitTitle, isModellingOperation } from "../state/implicitFields";
import { operationCreatePayload, operationInputs, operationJsonText } from "../state/operations";

const none: SolidOptions = { bodies: 0, foreign: 0, faces: 0, edges: 0, owners: 0 };
const tool = (options: Partial<SolidOptions>, id: string) => {
  const hit = solidEntries({ ...none, ...options }).flatMap((g) => g.entries ?? []).find((e) => e.id === id);
  if (hit === undefined) throw new Error(`no tool ${id}`);
  return hit;
};

describe("the solid tools", () => {
  it("offers sketches and shapes with nothing picked, and an icon for every tool", () => {
    for (const id of ["sketch-new", "solid-box", "solid-pipe", "solid-transition"]) expect(tool({}, id).enabled).toBe(true);
    for (const e of solidEntries(none).flatMap((g) => g.entries ?? [])) expect(TOOL_ICONS[e.id], e.id).toBeDefined();
  });

  it("says what each feature lacks and which pick mode gives it", () => {
    expect(tool({}, "solid-fillet")).toMatchObject({ enabled: false, why: PICK_EDGES, needs: "edge" });
    expect(tool({}, "solid-hole")).toMatchObject({ enabled: false, why: PICK_FACE, needs: "face" });
    expect(tool({ bodies: 1, edges: 3, owners: 1 }, "solid-fillet").enabled).toBe(true);
    expect(tool({ bodies: 1, faces: 1, owners: 1 }, "solid-hole").enabled).toBe(true);
    expect(tool({ bodies: 1, faces: 2, owners: 1 }, "solid-hole").enabled).toBe(false);
    expect(tool({ bodies: 2, edges: 2, owners: 2 }, "solid-fillet")).toMatchObject({ enabled: false, why: PICK_ONE });
    expect(tool({ bodies: 1 }, "solid-shell").enabled).toBe(true);
    expect(tool({ bodies: 1 }, "combine-union")).toMatchObject({ enabled: false, why: PICK_TWO });
    expect(tool({ bodies: 2 }, "combine-difference")).toMatchObject({ enabled: true, op: "boolean", params: { op: "cut" } });
  });

  it("refuses a body that is not an exact solid, and a type the server has not built", () => {
    expect(tool({ bodies: 1, implicit: 1 }, "transform-translate").enabled).toBe(true);
    expect(tool({ bodies: 1, implicit: 1 }, "field-solid").enabled).toBe(true);
    expect(tool({ bodies: 1 }, "field-solid").enabled).toBe(false);
    expect(tool({ foreign: 1 }, "transform-translate")).toMatchObject({ enabled: false, why: NOT_SOLID });
    expect(tool({ built: { pipe: false } }, "solid-pipe").enabled).toBe(false);
  });
});

describe("a sketch on a face", () => {
  it("finds the plane of a flat face and the way out of it", () => {
    expect(planeOfFace([0, 0, 1])).toEqual({ plane: "xy", outward: 1 });
    expect(planeOfFace([-1, 0, 0])).toEqual({ plane: "yz", outward: -1 });
    expect(planeOfFace([0, 0.7071, 0.7071])).toBeNull();
    expect(planeOfFace([0, 0, 0.3])).toBeNull(); // a curved face's mean normal is short
  });

  it("reads a pocket's depth as a length and a direction, and writes it back the same way", () => {
    const node = (depth: unknown) => ({ id: "o", type: "solid_sketch", name: "s", status: "ok" as const, path: "/geometry/operations/s", children_count: 0, params: { profile: "circle", plane: "xy", depth } as never });
    expect(pullOf(node(-0.02))).toMatchObject({ depth: 20, sign: -1 });
    expect(pullOf(node(0.02))).toMatchObject({ depth: 20, sign: 1 });
    expect(pullOf(node(0))).toBeNull();
    expect(signedDepth("20 [mm]", 1)).toBe("20 [mm]");
    expect(signedDepth("20 [mm]", -1)).toBe("-20 [mm]");
    expect(signedDepth("2 * W", -1)).toBe("-(2 * W)");
  });
});

describe("what a card reads and shows", () => {
  it("takes the picked bodies into a solid sketch only to join or cut", () => {
    expect(operationInputs("solid_sketch", ["a"], { combine: "new" }).inputs).toEqual([]);
    expect(operationInputs("solid_sketch", ["a"], { combine: "cut" }).inputs).toEqual(["a"]);
    expect(operationInputs("pipe", ["a"]).inputs).toEqual([]);
    expect(targetAndTools("solid_sketch", [])).toBeNull();
    expect(targetAndTools("solid_sketch", ["a"])).toEqual({ target: "a", tools: [] });
  });

  it("sends the picked edges with a fillet", () => {
    const edges = [{ part: "a", edges: [[3, 4]] as Array<[number, number]> }];
    const schema = { properties: { edges: {}, size: {} } } as never;
    expect(operationCreatePayload("edge_blend", { kind: "fillet" }, ["a"], null, schema, edges)).toEqual({ inputs: ["a"], params: { kind: "fillet", edges } });
    expect(operationJsonText(edges)).toBe("2 edges of 1 body");
  });

  it("shows the fields the chosen kind reads", () => {
    expect(implicitShows("hole", { kind: "simple", through: true }, "depth")).toBe(false);
    expect(implicitShows("hole", { kind: "simple", through: false }, "depth")).toBe(true);
    expect(implicitShows("hole", { kind: "countersink" }, "head_depth")).toBe(false);
    expect(implicitShows("pipe", { section: "circle" }, "width")).toBe(false);
    expect(implicitShows("pipe", {}, "path")).toBe(false);
    expect(implicitShows("hollow", { faces: [] }, "faces")).toBe(false);
  });

  it("gives a fluid volume its openings, and says a rule in words", () => {
    const edges = [{ part: "a", edges: [[3, 4]] as Array<[number, number]> }];
    const schema = { properties: { openings: {} } } as never;
    expect(operationCreatePayload("flow_volume", {}, ["a"], null, schema, edges).params).toEqual({ openings: edges });
    expect(operationJsonText([{ at: "z_max", curve: "circle" }, { on: [{ at: "x_min" }] }])).toBe("at z_max, curve circle or on (at x_min)");
  });

  it("names a shape by what it is", () => {
    expect(implicitTitle("solid_sketch", { profile: "circle", method: "extrude" })).toBe("Cylinder");
    expect(implicitTitle("solid_sketch", { profile: "circle", method: "revolve", axis_distance: 0 })).toBe("Sphere");
    expect(implicitTitle("solid_sketch", { profile: "custom", method: "extrude" })).toMatch(/^Sketch/);
    expect(isModellingOperation("edge_blend")).toBe(true);
    expect(isModellingOperation("enclosure")).toBe(false);
  });
});

describe("a pipe's path", () => {
  it("is edited in millimetres and stays clean", () => {
    expect(pathToMm([[0, 0, 0], [0.07, 0, 0.1]])).toEqual([[0, 0, 0], [70, 0, 100]]);
    expect(pathToMm("nonsense")).toEqual([[0, 0, 0], [0, 0, 100]]);
    expect(parseMm("2 cm")).toBe(20);
    expect(parseMm("1,5")).toBe(1.5);
    expect(parseMm("far")).toBeNull();
  });

  it("adds a point that turns, so the pipe stays valid", () => {
    expect(nextPoint([[0, 0, 0], [0, 0, 100]])).toEqual([100, 0, 100]);
    expect(nextPoint([[0, 0, 0], [50, 0, 0]])).toEqual([50, 50, 0]);
  });
});

describe("a body an operation replaced", () => {
  it("is a step, not a body to choose a role for", async () => {
    const { readBodies } = await import("../guided/guidedTree");
    const node = (id: string, type: string, path: string, params: object, children: unknown[] = []) => ({ id, type, name: id, status: "ok", path, children_count: children.length, params, children });
    const tree = node("root", "project", "/", {}, [
      node("g", "group", "/geometry", {}, [
        node("ps", "group", "/geometry/parts", {}, [
          node("disc", "part", "/geometry/parts/disc", { family: "brep", visible: false, simulate: false }),
          node("boss", "part", "/geometry/parts/boss", { family: "brep", visible: true, simulate: true }),
        ]),
        node("os", "group", "/geometry/operations", {}, [node("o1", "solid_sketch", "/geometry/operations/o1", { inputs: ["disc"], outputs: ["boss"] })]),
      ]),
    ]);
    expect(readBodies(tree as never).map((b) => b.id)).toEqual(["boss"]);
  });
});
