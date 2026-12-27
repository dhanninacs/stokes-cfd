import { describe, expect, it } from "vitest";
import { boxOf, finder, niceLength, valueAt, type FlatSide } from "../../../stokes/post/side_by_side.js";
import { commonRange, lengthText, openingPair, readCut, readSources, readoutText, sharedFields, stopsOf, tableOf, type Source } from "./compareModel";

const b64 = (a: ArrayBufferView) => Buffer.from(a.buffer, a.byteOffset, a.byteLength).toString("base64");
/** A unit square of two triangles; the value is u. */
const raw = (more: Record<string, unknown> = {}) => ({
  state: "ready",
  note: "1 cell on this plane",
  units: "m/s",
  range: [0, 1],
  names: [],
  kinds: [],
  points: b64(new Float32Array([0, 0, 1, 0, 1, 1, 0, 1])),
  triangles: b64(new Uint32Array([0, 1, 2, 0, 2, 3])),
  edges: b64(new Uint32Array([0, 1, 1, 2, 2, 3, 3, 0])),
  values: b64(new Float32Array([0, 1, 1, 0])),
  regions: "",
  ...more,
});
const run = (id: string, units = "Pa"): Source => ({ id, kind: "run", label: id, fields: [{ name: "p", units }, { name: "U", units: "m/s" }, { name: "U_mag", units: "m/s" }, { name: "k", units: "m2/s2" }] });
const mesh = (id: string): Source => ({ id, kind: "mesh", label: id, fields: [] });

describe("what can be compared", () => {
  it("reads the meshes, the runs and the model's box", () => {
    const s = readSources({ meshes: [{ id: "m1", label: "Polyhedral, 9 cells" }], runs: [{ id: "r1", label: "duct", fields: [{ name: "p", units: "Pa" }] }], box: [0, 0, 0, 1, 2, 3] });
    expect(s.all.map((x) => [x.id, x.kind])).toEqual([["m1", "mesh"], ["r1", "run"]]);
    expect(s.box).toEqual([0, 0, 0, 1, 2, 3]);
    expect(readSources(null)).toEqual({ all: [], box: null });
  });

  it("opens on what was asked for, else on two runs, else on what there is", () => {
    const all = [mesh("m1"), mesh("m2"), run("r1"), run("r2")];
    expect(openingPair(all)).toEqual(["r1", "r2"]);
    expect(openingPair(all, ["m2"])).toEqual(["m2", "m1"]);
    expect(openingPair(all, ["r2", "r1"])).toEqual(["r2", "r1"]);
    expect(openingPair(all, ["gone"])).toEqual(["r1", "r2"]);
    expect(openingPair([mesh("m1"), run("r1")])).toEqual(["r1", "m1"]);
    expect(openingPair([mesh("m1")])).toEqual(["m1", "m1"]);
    expect(openingPair([])).toBeNull();
  });

  it("offers the fields both runs have in one unit, the speed once and first", () => {
    expect(sharedFields([run("a"), run("b")]).map((f) => f.name)).toEqual(["U_mag", "p", "k"]);
    expect(sharedFields([run("a"), run("b", "m2/s2")]).map((f) => f.name)).toEqual(["U_mag", "k"]);
    expect(sharedFields([run("a"), mesh("m")]).map((f) => f.name)).toEqual(["U_mag", "p", "k"]);
    expect(sharedFields([mesh("m"), undefined])).toEqual([]);
  });
});

describe("a cut", () => {
  it("is null while it is made", () => expect(readCut({ state: "cutting" })).toBeNull());

  it("is refused when its arrays do not fit", () => {
    expect(() => readCut(raw({ triangles: b64(new Uint32Array([0, 1, 9])) }))).toThrow();
    expect(() => readCut(raw({ values: b64(new Float32Array([1])) }))).toThrow();
    expect(() => readCut(raw({ regions: b64(new Uint8Array([1])) }))).toThrow();
  });

  it("gives the value under a point, and none outside it", () => {
    const cut = readCut(raw())!;
    const find = finder(cut);
    expect(boxOf(cut)).toEqual([0, 0, 1, 1]);
    expect(valueAt(cut, find, 0.25, 0.7)).toBeCloseTo(0.25);
    expect(valueAt(cut, find, 0.9, 0.1)).toBeCloseTo(0.9);
    expect(valueAt(cut, find, 1.2, 0.5)).toBeNull();
    expect(valueAt({ ...cut, values: null }, find, 0.5, 0.5)).toBeNull();
    const holed: FlatSide = { ...cut, values: new Float32Array([0, Number.NaN, 1, 0]) };
    expect(valueAt(holed, find, 0.9, 0.1)).toBeNull();
  });

  it("shares one scale between the sides", () => {
    const a = readCut(raw({ range: [2, 5] }));
    const b = readCut(raw({ range: [-1, 3] }));
    expect(commonRange([a, b])).toEqual([-1, 5]);
    expect(commonRange([null, readCut(raw({ range: null, values: "" }))])).toBeNull();
  });
});

describe("the words and colours", () => {
  it("prints round lengths under the scale bar", () => {
    expect([0.0034, 0.02, 7, 0.0000061].map(niceLength).map((v) => Number(v.toPrecision(3)))).toEqual([0.002, 0.02, 5, 0.000005]);
    expect(niceLength(0)).toBe(0);
    expect([2, 0.005, 0.00002].map(lengthText)).toEqual(["2 m", "5 mm", "20 µm"]);
  });

  it("reads both sides and their difference", () => {
    expect(readoutText([1, 1.5], "m/s")).toBe("Left 1 m/s · right 1.5 m/s · difference 0.5 m/s");
    expect(readoutText([null, 2], "")).toBe("Left no value · right 2");
    expect(readoutText([null, null], "Pa")).toBe("");
  });

  it("gives a page the app's own colours", () => {
    const stops = stopsOf(tableOf("viridis", false, [0, 1]));
    expect(stops).toHaveLength(33);
    expect(stops.every((s) => /^#[0-9a-f]{6}$/.test(s))).toBe(true);
    expect(stopsOf(tableOf("viridis", true, [0, 1]))[0]).toBe(stops[32]);
  });
});
