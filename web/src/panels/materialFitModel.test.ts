import { describe, expect, it } from "vitest";
import { extraUnits, fitSweeps, formName, percent, pointsCall, previewOf, ranked, withPoints, type Compared, type FittedForm } from "./materialFitModel";

const form = (method: string, cross: number | null, chosen = false): FittedForm => ({
  method,
  label: method,
  degree: 0,
  max_rel_err: 0.02,
  rms_rel_err: 0.01,
  cross_rel_err: cross,
  note: "",
  chosen,
  curve: { x: [300, 400], values: [1, 2] },
});

describe("what is sent", () => {
  it("sends the numbers as typed with their units", () => {
    expect(pointsCall("viscosity", "temperature", [["20", "85"], ["40", "38,5"], ["", ""]], ["degC", "mPa*s"])).toEqual({
      params: { property: "viscosity", sweep: "temperature", x: [20, 40], values: [85, 38.5], units: { x: "degC", values: "mPa*s" } },
    });
  });
  it("names the row that is not two numbers and stays quiet about an empty table", () => {
    expect(pointsCall("density", "temperature", [["20", "85"], ["40", ""]], ["K", ""])).toEqual({ error: "Row 2 needs two numbers." });
    expect(pointsCall("density", "temperature", [["", ""]], ["K", ""])).toEqual({ error: "" });
  });
  it("offers a flow curve and other units for a viscosity only", () => {
    expect(fitSweeps("density")).toEqual(["temperature"]);
    expect(fitSweeps("viscosity")).toEqual(["temperature", "strain_rate"]);
    expect(extraUnits("viscosity", "strain_rate")).toContain("Pa");
    expect(extraUnits("viscosity", "temperature")).not.toContain("Pa");
    expect(extraUnits("density", "temperature")).toEqual([]);
  });
});

describe("the forms", () => {
  it("leads with the chosen one, then the smallest error on unseen points, the table last", () => {
    const order = ranked([form("table", null), form("worse", 0.2), form("better", 0.03), form("picked", 0.04, true)]);
    expect(order.map((f) => f.method)).toEqual(["picked", "better", "worse", "table"]);
  });
  it("reads as words", () => {
    expect(formName({ label: "Polynomial", degree: 2 })).toBe("Polynomial, degree 2");
    expect(formName({ label: "Sutherland", degree: 0 })).toBe("Sutherland");
    expect([percent(0.0001), percent(0.0123), percent(0.32)]).toEqual(["< 0.1 %", "1.2 %", "32 %"]);
  });
});

describe("the plot", () => {
  it("merges the points into the curve in increasing x, repeats kept", () => {
    const merged = withPoints([1, 3], [[10, 30]], { x: [2, 2, 4], values: [19, 21, 41] });
    expect(merged.x).toEqual([1, 2, 2, 3, 4]);
    expect(merged.columns).toEqual([[10, null, null, 30, null]]);
    expect(merged.measured).toEqual([null, 19, 21, null, 41]);
  });
  it("leaves a curve without points as it is", () => {
    expect(withPoints([1, 2], [[1, 2]], null)).toEqual({ x: [1, 2], columns: [[1, 2]], measured: null });
  });
  it("draws a compared form as an evaluated property", () => {
    const found = { property: "viscosity", sweep: "strain_rate", x_unit: "1/s", unit: "Pa*s", data: { x: [1], values: [2] } } as Compared;
    const drawn = previewOf(found, form("cross", 0.01));
    expect(drawn.sweep).toBe("strain_rate");
    expect(drawn.properties.viscosity.data?.values).toEqual([2]);
  });
});
