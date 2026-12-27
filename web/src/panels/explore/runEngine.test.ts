import { describe, expect, it } from "vitest";
import { endedText, headed, parsePasted, readInputs, readMeasures, tryValues } from "./runEngine";

const COLUMNS = [
  { name: "U", displayUnit: "m/s" },
  { name: "h", displayUnit: "mm" },
];

describe("a pasted table", () => {
  it("takes tabs, commas or spaces, in the variables' order and display units", () => {
    const rows = [{ U: "1 [m/s]", h: "2 [mm]" }, { U: "3 [m/s]", h: "4 [mm]" }];
    expect(parsePasted("1\t2\n3\t4\n", COLUMNS)).toEqual(rows);
    expect(parsePasted("1, 2\r\n3, 4", COLUMNS)).toEqual(rows);
    expect(parsePasted("1 2\n\n3 4", COLUMNS)).toEqual(rows);
  });
  it("reads a heading, with units, that names the columns", () => {
    expect(parsePasted("h [mm]\tU [m/s]\n2\t1", COLUMNS)).toEqual([{ h: "2 [mm]", U: "1 [m/s]" }]);
    expect(parsePasted("U\n5 [ft/s]", COLUMNS)).toEqual([{ U: "5 [ft/s]" }]);
    expect(() => parsePasted("U,w\n1,2", COLUMNS)).toThrow("no variable w");
  });
  it("leaves an empty cell to the base case and names a row that does not fit", () => {
    expect(parsePasted("1\t", COLUMNS.slice(0, 1).concat(COLUMNS[1]!))).toEqual([{ U: "1 [m/s]" }]);
    expect(() => parsePasted("1,2\n3", COLUMNS)).toThrow("Row 2 has 1 values");
    expect(() => parsePasted(" \n", COLUMNS)).toThrow("at least one row");
  });
});

describe("several values of one input", () => {
  it("wants three to seven different numbers", () => {
    expect(tryValues("1, 2 3", "m/s")).toEqual(["1 [m/s]", "2 [m/s]", "3 [m/s]"]);
    expect(() => tryValues("1, 2", "")).toThrow("3 to 7");
    expect(() => tryValues("1,2,3,4,5,6,7,8", "")).toThrow("3 to 7");
    expect(() => tryValues("1, 1.0, 2", "")).toThrow("once");
    expect(() => tryValues("1, two, 3", "")).toThrow("numbers");
  });
});

describe("the server's answers", () => {
  it("keeps what it can read", () => {
    const inputs = readInputs({ inputs: [{ parameter: "U_in", label: "U_in", group: "parameter", dimension: "velocity", display_unit: "m/s", display: "2 m/s" }, 3, {}] });
    expect(inputs).toEqual([{ parameter: "U_in", label: "U_in", group: "parameter", dimension: "velocity", displayUnit: "m/s", display: "2 m/s", expression: "" }]);
    expect(readMeasures({ measures: [{ expression: "run.flow", label: "flow", dimension: "volume_flow" }, null] })).toHaveLength(1);
    expect(readInputs(null)).toEqual([]);
    expect(headed("pressure drop")).toBe("Pressure drop");
  });
  it("says how a study ended", () => {
    expect(endedText({ evaluated: 3, done: 2, failed: 1, pending: 0, cancelled: false })).toEqual({ kind: "error", text: "Study finished · 2 done · 1 failed" });
    expect(endedText({ evaluated: 1, done: 1, pending: 2, cancelled: true }).text).toBe("Study stopped · 1 done · 2 left");
    expect(endedText({ evaluated: 0, cancelled: false }).kind).toBe("info");
    expect(endedText({ error: "the host is away" })).toEqual({ kind: "error", text: "the host is away" });
  });
});

describe("tryPlaceholder", () => {
  it("suggests half, the same and twice the value now", async () => {
    const { tryPlaceholder } = await import("./runEngine");
    expect(tryPlaceholder("0.05 m/s")).toBe("0.025, 0.05, 0.1");
    expect(tryPlaceholder("101325 Pa")).toBe("50700, 101000, 203000");
    expect(tryPlaceholder("0 Pa")).toBe("1, 2, 3");
  });
});

describe("shownInputs", () => {
  it("leaves out the sizes a drawn sketch does not read", async () => {
    const { shownInputs } = await import("./runEngine");
    const sketch = { id: "s", type: "implicit_sketch", name: "s", status: "ok", path: "/geometry/operations/s", children_count: 0, params: { profile: "custom", method: "extrude" } };
    const tree = { id: "r", type: "root", name: "", status: "ok", path: "/", children_count: 1, params: {}, children: [{ id: "g", type: "group", name: "geometry", status: "ok", path: "/geometry", children_count: 1, params: {}, children: [{ id: "o", type: "group", name: "operations", status: "ok", path: "/geometry/operations", children_count: 1, params: {}, children: [sketch] }] }] };
    const input = (name: string) => ({ parameter: `/geometry/operations/s.${name}`, label: name, group: "shape", dimension: "length", displayUnit: "m", display: "1 m" });
    const kept = shownInputs([input("width"), input("depth"), input("angle")], tree as never).map((i) => i.label);
    expect(kept).toEqual(["depth"]);
  });
});
