import { describe, expect, it } from "vitest";
import { prettyUnit, readableSi } from "./units";

describe("prettyUnit", () => {
  it("raises pint's exponents", () => {
    expect(prettyUnit("m**3/s")).toBe("m³/s");
    expect(prettyUnit("kg/m**3")).toBe("kg/m³");
  });

  it("raises the compact exponents OpenFOAM and the server write", () => {
    expect(prettyUnit("m3/s")).toBe("m³/s");
    expect(prettyUnit("m2/s2")).toBe("m²/s²");
    expect(prettyUnit("W/m2/K")).toBe("W/m²/K");
    expect(prettyUnit("s-1")).toBe("s⁻¹");
  });

  it("leaves units without exponents alone", () => {
    expect(prettyUnit("m/s")).toBe("m/s");
    expect(prettyUnit("Pa")).toBe("Pa");
    expect(prettyUnit("degC")).toBe("°C");
    expect(prettyUnit("")).toBe("");
  });
});

describe("readableSi", () => {
  it("writes part-sized volumes, areas and flows in the unit a person reads them in", () => {
    expect(readableSi("0.00024087 m**3")).toBe("240.9 cm³");
    expect(readableSi("0.017082 m²")).toBe("170.8 cm²");
    expect(readableSi("7.0331e-05 m³")).toBe("70.33 cm³");
    expect(readableSi("0.005643 m³/s")).toBe("5.643 L/s");
    expect(readableSi("2.496e-5 m3/s")).toBe("24.96 mL/s");
    expect(readableSi("3e-10 m³")).toBe("0.3 mm³");
  });
  it("leaves large values, other units and words alone", () => {
    expect(readableSi("2.5 m³")).toBe("2.5 m³");
    expect(readableSi("319.6 Pa")).toBe("319.6 Pa");
    expect(readableSi("0.4 g/s")).toBe("0.4 g/s");
    expect(readableSi("open surface")).toBe("open surface");
    expect(readableSi("0 m³")).toBe("0 m³");
  });
});
