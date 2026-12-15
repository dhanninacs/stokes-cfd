import { describe, expect, it } from "vitest";
import { factorInput, readFactors, relaxationSummary } from "../guided/steps/relaxationModel";
import { readRunRecord } from "./runApi";
import { aboutSeconds, paceLine } from "./runPanelModel";
import { needsDiagnosis, readDiagnosis } from "./runRescueModel";

const run = (over: Record<string, unknown>) => readRunRecord({ id: "r_1", state: "running", iterations: 60, ...over })!;

describe("the pace of a run", () => {
  it("names what the time counts to, and calls only the residuals' an estimate", () => {
    expect(paceLine(run({ pace: { rate: 10, remaining: 44, basis: "limit" } }))?.text).toBe("10 it/s · about 40 s at most");
    expect(paceLine(run({ pace: { rate: 0.52, remaining: 700, basis: "residual" } }))?.text).toBe("0.5 it/s · about 12 min to the target (estimate)");
    expect(paceLine(run({ transient: true, pace: { rate: 9.96, remaining: 4, basis: "time" } }))?.text).toBe("10 steps/s · under 10 s left");
  });

  it("gives the rate alone when nothing says where the run ends, and nothing without a rate", () => {
    expect(paceLine(run({ pace: { rate: 3, remaining: null, basis: null } }))?.text).toBe("3 it/s");
    expect(paceLine(run({ pace: null }))).toBeNull();
    expect(paceLine(run({ state: "done", pace: { rate: 3, remaining: 1, basis: "limit" } }))).toBeNull();
    expect(paceLine(null)).toBeNull();
    expect(paceLine(run({ diverged: true, pace: { rate: 3, remaining: 1, basis: "limit" } }))?.text).toBe("Diverged: press Stop");
  });

  it("rounds a wait as an estimate is rounded", () => {
    expect([4, 34, 95, 3600, 11_500].map(aboutSeconds)).toEqual(["under 10 s", "about 30 s", "about 2 min", "about 1 h", "about 3 h 10 min"]);
  });
});

describe("what went wrong", () => {
  it("asks about a run that failed, fell short or could hide a divergence, not a converged or a mesh run", () => {
    expect(needsDiagnosis(run({ state: "failed" }))).toBe(true);
    expect(needsDiagnosis(run({ state: "done_unconverged" }))).toBe(true);
    expect(needsDiagnosis(run({ state: "done_unconverged", stopped: true }))).toBe(true);
    expect(needsDiagnosis(run({ state: "done", transient: true }))).toBe(true);
    expect(needsDiagnosis(run({ state: "failed", kind: "mesh" }))).toBe(false);
    expect(needsDiagnosis(run({ state: "done" }))).toBe(false);
    expect(needsDiagnosis(null)).toBe(false);
  });

  it("reads the fixes, with null for one that is only to look at", () => {
    const found = readDiagnosis({
      run: "r_1",
      cause: "diverged",
      diverged: true,
      message: "m",
      evidence: ["e", 3],
      fixes: [{ id: "smaller_relaxation", label: "Use smaller relaxation", detail: "d", configure: { relax_velocity: 0.7 } }, { id: "check_mesh", label: "Check mesh quality", configure: null }, { id: "" }],
    });
    expect(found?.evidence).toEqual(["e"]);
    expect(found?.fixes.map((f) => f.configure)).toEqual([{ relax_velocity: 0.7 }, null]);
    expect(readDiagnosis({ run: "r_1", cause: "none" })).toBeNull();
  });
});

describe("the relaxation boxes", () => {
  const factors = readFactors({ factors: [{ name: "relax_pressure", default: 1, value: null }, { name: "relax_velocity", default: 0.9, value: 0.5 }, { name: "new_one", default: 1, value: null }] });

  it("shows the engine's own value in an empty box", () => {
    expect(factors.map((f) => [f.label, f.placeholder, f.value])).toEqual([
      ["Pressure", "1 (none)", null],
      ["Velocity", "0.9", 0.5],
    ]);
    expect(relaxationSummary(factors)).toBe("Velocity 0.5");
    expect(relaxationSummary(factors.slice(0, 1))).toBe("Solver's own");
  });

  it("takes a number above 0 up to 1, and empty for the solver's own", () => {
    expect(factorInput(" 0,7 ")).toEqual({ value: 0.7 });
    expect(factorInput("")).toEqual({ value: null });
    for (const bad of ["0", "1.2", "-1", "x"]) expect(factorInput(bad)).toHaveProperty("error");
  });
});
