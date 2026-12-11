import { describe, expect, it } from "vitest";
import { prettyUnit } from "./units";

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
