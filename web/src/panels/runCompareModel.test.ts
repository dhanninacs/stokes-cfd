import { describe, expect, it } from "vitest";
import { comparableRuns, defaultPair, overlay, readCompare, seriesOf, sharedFields, sharedMonitors } from "./runCompareModel";
import { readRunRecord, type RunSummary } from "./runApi";

const run = (id: string, over: Record<string, unknown> = {}): RunSummary => readRunRecord({ id, name: id, state: "done", iterations: 10, ...over })!;

describe("which runs can be compared", () => {
  it("offers finished solves only", () => {
    const runs = [run("a"), run("b", { state: "failed" }), run("c", { state: "done_unconverged" }), run("d", { kind: "mesh" }), run("e", { state: "running" })];
    expect(comparableRuns(runs).map((r) => r.id)).toEqual(["a", "c"]);
  });

  it("opens on the run shown against the one before it", () => {
    const runs = [run("new"), run("mid"), run("old")];
    expect(defaultPair(runs, "new")).toEqual(["mid", "new"]);
    expect(defaultPair(runs, "old")).toEqual(["mid", "old"]);
    expect(defaultPair(runs, null)).toEqual(["mid", "new"]);
    expect(defaultPair([run("only")], "only")).toBeNull();
  });
});

describe("the table", () => {
  it("formats the server's values and changes, and a missing one is never a zero", () => {
    const rows = readCompare({
      rows: [
        { key: "pressure_drop", label: "Pressure drop", stream: "", units: "Pa", values: [2000, 3000], change: [null, 0.5] },
        { key: "T_out", label: "Outlet temperature", stream: "hot", units: "K", values: [300, 297.5], change: [null, -2.5] },
        { key: "heat", label: "Heat gained", stream: "", units: "W", values: [null, 12], change: [null, null] },
        { key: "seconds", label: "Run time", stream: "", units: "s", values: [75, 75], change: [null, 0] },
      ],
    });
    expect(rows.map((r) => [r.label, r.values, r.change])).toEqual([
      ["Pressure drop", ["2000", "3000"], "+50 %"],
      ["hot: outlet temperature", ["300", "297.5"], "-2.5 K"],
      ["Heat gained", ["-", "12"], ""],
      ["Run time", ["1 min 15 s", "1 min 15 s"], "same"],
    ]);
    expect(readCompare(null)).toEqual([]);
  });
});

describe("the curves", () => {
  const a = seriesOf({ iterations: [1, 2, 3], time: [], fields: { Ux: [1, 0.1, 0.01], p: [1, 0.5, 0.2] } });
  const b = seriesOf({ iterations: [1, 2], time: [], fields: { p: [1, 0.4], k: [1, 1] } });

  it("offers the fields both have, pressure first", () => {
    expect(sharedFields(a, b)).toEqual(["p"]);
  });

  it("lines two runs up by iteration, and the shorter one stops", () => {
    const both = overlay(a, b, "p", ["first", "second"]);
    expect(both.iterations).toEqual([1, 2, 3]);
    expect(both.fields[0]).toEqual({ name: "first", values: [1, 0.5, 0.2] });
    expect(both.fields[1].values.slice(0, 2)).toEqual([1, 0.4]);
    expect(both.fields[1].values[2]).toBeNaN();
  });

  it("tells two runs of one name apart", () => {
    expect(overlay(a, b, "p", ["duct", "duct"]).fields.map((f) => f.name)).toEqual(["duct (A)", "duct (B)"]);
  });

  it("keeps the monitors both runs wrote", () => {
    const one = { monitors: [{ name: "x", sign: -1, opening: "inlet" }, { name: "y" }] };
    expect(sharedMonitors(one, { monitors: [{ name: "x" }] })).toEqual([{ name: "x", opening: "inlet", sign: -1 }]);
    expect(sharedMonitors(null, one)).toEqual([]);
  });
});
