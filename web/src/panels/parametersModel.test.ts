import { describe, expect, it } from "vitest";
import { INPUT_GROUPS } from "./explore/runEngine";
import { caseValues, matching, namesSomething, readParameters, sliderRange, typedValue, usedText } from "./parametersModel";

const reply = {
  parameters: [
    { name: "D", id: "n1", unit: "mm", display: "50 mm", expression: "50 [mm]", status: "ok", description: "", changes: "shape", used_by: [{ node: "n9", label: "disc: Radius" }] },
    { name: "bore", id: "n2", unit: "mm", display: "25 mm", expression: "D / 2", status: "ok", used_by: [], changes: null },
    { name: "bad", id: "n3", unit: "mm", display: "0 mm", expression: "Q / 2", status: "failed", error: "unknown name Q" },
  ],
};

describe("the parameters window's rows", () => {
  it("tells a number from an expression that follows something", () => {
    for (const plain of ["50 [mm]", "2 mm", "1.5e-3 [m/s]", "3e5", "4", ""]) expect(namesSomething(plain), plain).toBe(false);
    for (const linked of ["D / 2", "2 * W", "sqrt(A)", "L + 5 [mm]"]) expect(namesSomething(linked), linked).toBe(true);
  });

  it("reads the table", () => {
    const [d, bore, bad] = readParameters(reply);
    expect(d).toMatchObject({ number: 50, follows: "", changes: "shape", error: "" });
    expect(bore).toMatchObject({ follows: "D / 2", number: 25 });
    expect(bad!.error).toBe("unknown name Q");
    expect(usedText(d!)).toBe("Used by 1");
    expect(usedText(bore!)).toBe("Not used yet");
    expect(readParameters(null)).toEqual([]);
  });

  it("finds a row by its name, what it follows and what uses it", () => {
    const rows = readParameters(reply);
    expect(matching(rows, "radius").map((r) => r.name)).toEqual(["D"]);
    expect(matching(rows, "d / 2 bore").map((r) => r.name)).toEqual(["bore"]);
    expect(matching(rows, "").length).toBe(3);
  });
});

describe("what a typed value is sent as", () => {
  it("gives a bare number the unit beside the field, and leaves the rest alone", () => {
    expect(typedValue("60", "mm")).toBe("60 [mm]");
    expect(typedValue("2,5", "mm")).toBe("2.5 [mm]");
    expect(typedValue("6", "")).toBe(6);
    expect(typedValue("D / 2", "mm")).toBe("D / 2");
    expect(typedValue("3 cm", "mm")).toBe("3 cm");
    expect(typedValue("  ", "mm")).toBeNull();
  });
});

describe("the slider", () => {
  it("runs from half to one and a half times the value, in tidy steps", () => {
    expect(sliderRange(50, false)).toEqual({ min: 25, max: 75, step: 1 });
    expect(sliderRange(0.02, false)).toEqual({ min: 0.01, max: 0.03, step: 0.0001 });
    expect(sliderRange(-50, false)).toEqual({ min: -75, max: -25, step: 1 });
  });
  it("counts in whole numbers, and does without one at zero", () => {
    expect(sliderRange(6, true)).toEqual({ min: 3, max: 12, step: 1 });
    expect(sliderRange(0, false)).toBeNull();
  });
});

describe("the case's other values", () => {
  it("lists them by group, without the parameters, as searched", () => {
    const input = (label: string, group: string) => ({ parameter: label, label, group, dimension: "length", displayUnit: "mm", display: "1 mm" });
    const all = [input("D", "parameter"), input("disc: Radius", "shape"), input("inlet: Velocity", "flow")];
    expect(caseValues(all, INPUT_GROUPS, "").map((g) => g.title)).toEqual(["Flow conditions", "Shape"]);
    expect(caseValues(all, INPUT_GROUPS, "veloc").map((g) => g.items.length)).toEqual([1]);
  });
});
