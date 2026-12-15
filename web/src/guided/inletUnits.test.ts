import { describe, expect, it } from "vitest";
import { INLET_UNITS, OUTLET_UNITS, inletUnit, inletValue, outletUnit, outletValue, sharedText } from "./inletUnits";

describe("the inlet's unit", () => {
  it("picks the kind of inlet and sends the number with its unit", () => {
    expect(inletValue(2, inletUnit("m/s"))).toEqual({ velocity: "2 [m/s]" });
    expect(inletValue(12, inletUnit("L/min"))).toEqual({ volume_flow: "12 [L/min]" });
    expect(inletValue(0.1, inletUnit("kg/s"))).toEqual({ mass_flow: "0.1 [kg/s]" });
    expect(inletUnit("ft³/min").kind).toBe("volume_flow_inlet");
    expect(inletValue(60, inletUnit("Pa total"))).toEqual({ total_pressure: "60 [Pa]" });
  });
  it("says what is missing in the unit chosen", () => {
    expect(inletValue(0, inletUnit("m³/h"))).toBe("The inlet needs a flow rate above zero, in m³/h.");
    expect(inletValue(null, inletUnit("m/s"))).toContain("speed");
  });
  it("starts with a speed and has one label per unit", () => {
    expect(INLET_UNITS[0]!.label).toBe("m/s");
    expect(new Set(INLET_UNITS.map((u) => u.label)).size).toBe(INLET_UNITS.length);
  });
});

describe("the outlet's unit", () => {
  it("takes a pressure, a mass flow or a share of the inflow", () => {
    expect(OUTLET_UNITS[0]!.label).toBe("Pa");
    expect(outletValue(0, outletUnit("Pa"))).toEqual({ pressure: 0 });
    expect(outletValue(0.2, outletUnit("kg/s"))).toEqual({ outlet_flow: "mass_flow", mass_flow: "0.2 [kg/s]" });
    expect(outletValue(30, outletUnit("% inflow"))).toEqual({ outlet_flow: "fraction", flow_fraction: 0.3 });
  });
  it("says what is missing in the unit chosen", () => {
    expect(outletValue(null, outletUnit("Pa"))).toContain("pressure in Pa");
    expect(outletValue(0, outletUnit("kg/s"))).toContain("mass flow above zero");
    expect(outletValue(100, outletUnit("% inflow"))).toContain("between 0 and 100 %");
  });
});

describe("shared faces", () => {
  it("names the neighbour and says they are coupled", () => {
    expect(sharedText([{ with: "plate", faces: 1 }])).toBe("1 face shared with plate · coupled");
    expect(sharedText([{ with: "a", faces: 2 }, { with: "b", faces: 1 }])).toBe("3 faces shared with a and b · coupled");
    expect(sharedText([])).toBe("");
    expect(sharedText(undefined)).toBe("");
  });
});
