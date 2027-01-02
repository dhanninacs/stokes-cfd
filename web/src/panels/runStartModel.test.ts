import { describe, expect, it } from "vitest";
import { readRunRecord, type RunSummary } from "./runApi";
import { RUN_PREFIX, startFields, startRefusal, startRunLabel, startRuns, startValue } from "./runStartModel";

const run = (id: string, extra: Record<string, unknown> = {}): RunSummary => readRunRecord({ id, name: `duct ${id}`, state: "done", iterations: 120, ...extra })!;

describe("where a run starts", () => {
  it("offers finished solves only", () => {
    const runs = [run("a"), run("b", { state: "failed" }), run("c", { state: "done_unconverged" }), run("d", { kind: "mesh" })];
    expect(startRuns(runs).map((r) => r.id)).toEqual(["a", "c"]);
  });

  it("names a run with how far it got", () => {
    expect(startRunLabel(run("a"))).toBe("duct a · 120 iterations");
    expect(startRunLabel(run("a", { transient: true, sim_time: 0.25 }))).toBe("duct a · 0.25 s");
  });

  it("shows the chosen run while it is there, else the setting", () => {
    const runs = [run("a")];
    expect(startValue("inlets", "a", runs)).toBe(`${RUN_PREFIX}a`);
    expect(startValue("inlets", "gone", runs)).toBe("inlets");
    expect(startValue(undefined, "", runs)).toBe("automatic");
  });

  it("keeps the potential flow for the solver that reads it, and the temperature for the energy equation", () => {
    expect(startRefusal("potential", "of14.incompressibleFluid")).toBe("");
    expect(startRefusal("potential", "of14.fluid")).not.toBe("");
    expect(startRefusal("inlets", "of14.fluid")).toBe("");
    expect(startFields(false)).not.toContain("initial_temperature");
    expect(startFields(true)).toContain("initial_temperature");
  });

  it("reads what a record says it started from", () => {
    expect(run("b", { started_from: "a" }).startedFrom).toBe("a");
  });
});
