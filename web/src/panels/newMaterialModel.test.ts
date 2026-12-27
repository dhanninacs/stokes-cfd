import { describe, expect, it } from "vitest";
import { createCall, nodeNameOf } from "./newMaterialModel";

const unitOf = (d: string) => ({ density: "kg/m**3", dynamic_viscosity: "mPa*s", molar_mass: "g/mol" })[d] ?? "";

describe("a material of one's own", () => {
  it("is named as the tree takes names", () => {
    expect(nodeNameOf("  Gear oil 220 ")).toBe("Gear_oil_220");
    expect(nodeNameOf("50/50 glycol")).toBe("m_50_50_glycol");
    expect(nodeNameOf("  ")).toBe("");
  });
  it("sends numbers in the unit shown and leaves out what was left empty", () => {
    expect(createCall("liquid", "Oil", { density: "870", viscosity: "0.2 [Pa*s]", specific_heat: " " }, unitOf)).toEqual({
      name: "Oil",
      kind: "fluid",
      template: "liquid",
      properties: { density: "870 [kg/m**3]", viscosity: "0.2 [Pa*s]" },
    });
  });
  it("asks a gas for its molar mass and not for a density", () => {
    expect(createCall("gas", "Mix", { density: "1", molar_mass: "28" }, unitOf).properties).toEqual({ molar_mass: "28 [g/mol]" });
    expect(createCall("solid", "Alloy", {}, unitOf)).toMatchObject({ kind: "solid", template: "solid", properties: {} });
  });
});
