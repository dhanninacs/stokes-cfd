/** The monitors' form, words, one-press set and readings (ADR-0023 addendum 2026-12-15). */
import { describe, expect, it } from "vitest";
import { readRunRecord } from "../runApi";
import { stateLine } from "../runPanelModel";
import { PAGE_ROW } from "../outlineModel";
import { draftOf, draftParams, emptyDraft, forcesCsv, monitorWords, quantity, quickMonitors, readForces, readMonitorList, readSeries, readingsCsv, unitText, valueText, type BoundaryRef, swingText } from "./monitorApi";

const LISTED = {
  monitors: [
    {
      id: "n_1",
      name: "lift",
      kind: "force",
      field: "p",
      operation: "area_average",
      boundaries: [{ id: "b_w", name: "walls" }],
      against: [],
      region: null,
      position: [0, 0, 0],
      quantity: "moment_coefficient",
      part: "pressure",
      direction: [0, 1, 0],
      centre: [0.05, 0, 0],
      reference_velocity: 2,
      reference_area: 0.0001,
      reference_length: 0.01,
      reference_density: 0,
      stop: true,
      tolerance: 0.0001,
      window: 30,
      problem: "",
    },
    { id: "", kind: "point" },
    { id: "n_2", kind: "nonsense" },
  ],
  fields: [{ name: "p", unit: "Pa" }],
  stop_rule: "all",
  during_run: true,
  can_stop: true,
};

const openings: BoundaryRef[] = [
  { id: "b_in", name: "inlet", kind: "velocity_inlet", region: "/regions/fluid" },
  { id: "b_out", name: "outlet", kind: "pressure_outlet", region: "/regions/fluid" },
  { id: "b_w", name: "walls", kind: "wall", region: "/regions/fluid" },
];

describe("monitor.list", () => {
  it("reads the monitors it understands and leaves out the rest", () => {
    const list = readMonitorList(LISTED);
    expect(list.monitors.map((m) => m.id)).toEqual(["n_1"]);
    expect([list.stopRule, list.duringRun, list.canStop]).toEqual(["all", true, true]);
    expect(readMonitorList(null).monitors).toEqual([]);
  });
  it("goes into the form and back out unchanged", () => {
    const built = draftParams(draftOf(readMonitorList(LISTED).monitors[0]!));
    expect(built).toEqual({
      params: {
        kind: "force",
        name: "lift",
        boundaries: ["b_w"],
        quantity: "moment_coefficient",
        part: "pressure",
        direction: [0, 1, 0],
        centre: ["50 [mm]", "0 [mm]", "0 [mm]"],
        reference_velocity: "2 [m/s]",
        reference_area: "100 [mm^2]",
        reference_length: "10 [mm]",
        reference_density: 0,
        stop: true,
        tolerance: 0.0001,
        window: 30,
      },
    });
  });
});

describe("the form", () => {
  it("sends lengths with their unit, and text that has one as it is", () => {
    expect(quantity("5", "mm")).toBe("5 [mm]");
    expect(quantity("2 [in]", "mm")).toBe("2 [in]");
    expect(quantity("  ", "mm")).toBeNull();
  });
  it("sends only what the kind uses", () => {
    const flow = draftParams({ ...emptyDraft("surface"), operation: "flow_rate", boundaries: ["b_in"] });
    expect(flow).toEqual({ params: { kind: "surface", operation: "flow_rate", boundaries: ["b_in"], stop: false, window: 50, tolerance: 0.001 } });
  });
  it("says what is missing instead of sending a guess", () => {
    expect(draftParams(emptyDraft("point"))).toHaveProperty("error");
    expect(draftParams({ ...emptyDraft("force"), direction: ["1", "", "0"] })).toHaveProperty("error");
    expect(draftParams({ ...emptyDraft("volume"), window: "2.5" })).toHaveProperty("error");
    expect(draftParams({ ...emptyDraft("volume"), tolerance: "" })).toHaveProperty("error");
  });
});

describe("one press", () => {
  it("offers the drop, the outlet temperature with energy, the flow and the force", () => {
    const quick = quickMonitors(openings, false);
    expect(quick.map((q) => q.label)).toEqual(["Pressure drop", "Outlet temperature", "Outlet flow", "Force on walls"]);
    expect(quick[0]!.params).toEqual({ kind: "surface", operation: "difference", field: "p", boundaries: ["b_in"], against: ["b_out"] });
    expect(quick.map((q) => q.why)).toEqual([null, "It needs the energy equation", null, null]);
  });
  it("never spans two regions, and says why a set-up cannot have one", () => {
    const two = [...openings, { id: "b_c", name: "cold_in", kind: "velocity_inlet", region: "/regions/cold" }];
    const cold = quickMonitors(two, true).filter((q) => q.label.endsWith("· cold"));
    expect(cold[0]!.why).toBe("It needs an inlet and an outlet");
    expect(quickMonitors(two, true)[0]!.params.boundaries).toEqual(["b_in"]);
  });
});

describe("what a run measured", () => {
  const run = readRunRecord({
    id: "r_1",
    state: "done",
    iterations: 63,
    converged_on: ["drop"],
    user_monitors: [{ name: "drop", label: 'Pressure drop, "a" to b', unit: "Pa", value: 12.5, average: 12.4, averaged: 50, spread: 0.1, stop: true, after_run: false }],
  })!;
  it("reads the record and says what the run converged on", () => {
    expect(run.userMonitors?.[0]?.value).toBe(12.5);
    expect(stateLine(run, 500).text).toBe("Finished: drop settled at 63 iterations");
    expect(stateLine({ ...run, limit: 500 }, 500).text).toBe("Finished: drop settled at 63 of 500 iterations");
    expect(readRunRecord({ id: "r_2", state: "done" })!.userMonitors).toBeUndefined();
  });
  it("exports full numbers with the unit", () => {
    expect(readingsCsv(run.userMonitors!)).toBe('monitor,measures,value,average,averaged_over,unit\ndrop,"Pressure drop, ""a"" to b",12.5,12.4,50,Pa\n');
    expect(valueText(1.5e-5, "m3/s")).toBe("1.5e-5 m³/s");
    expect(valueText(null, "Pa")).toBe("-");
    expect(unitText("m2/s2")).toBe("m²/s²");
  });
  it("refuses a history whose columns do not match", () => {
    expect(readSeries({ values: { Time: [1, 2], value: [3, 4] }, unit: "Pa", label: "x" })?.y).toEqual([3, 4]);
    expect(readSeries({ values: { Time: [1, 2], value: [3] } })).toBeNull();
  });
  it("lists the forces by wall and part", () => {
    const forces = readForces({ state: "ready", walls: [{ name: "walls", pressure: [0, 1, 0], viscous: [2, 0, 0], total: [2, 1, 0] }], total: { name: "total", pressure: [0, 1, 0], viscous: [2, 0, 0], total: [2, 1, 0] } });
    expect(forcesCsv(forces).split("\n")[2]).toBe("walls,viscous,2,0,0");
    expect(readForces({ state: "reading" }).reading).toBe(true);
  });
});

it("has words for every kind, and a page in the Solve outline", () => {
  const base = { field: "p", operation: "difference", boundaries: [{ id: "a", name: "inlet" }], against: [{ id: "b", name: "outlet" }], quantity: "force", part: "total", region: null };
  expect(monitorWords({ ...base, kind: "surface" })).toBe("Pressure drop · inlet to outlet");
  expect(monitorWords({ ...base, kind: "force" })).toBe("Force · inlet");
  expect(monitorWords({ ...base, kind: "force", part: "viscous" })).toBe("Viscous force · inlet");
  expect(PAGE_ROW["solve-monitors"]).toBe("user-monitors");
});

describe("how far a number still swings", () => {
  it("is half its spread beside the average, from a tenth of a per cent on", () => {
    expect(swingText({ average: 40, spread: 0.56 })).toBe(" ±0.7 %");
    expect(swingText({ average: -2, spread: 1 })).toBe(" ±25 %");
    expect(swingText({ average: 40, spread: 0.02 })).toBe("");
    expect(swingText({ average: 0, spread: 1 })).toBe("");
    expect(swingText({ average: null, spread: null })).toBe("");
  });
});
