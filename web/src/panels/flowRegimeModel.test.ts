import { describe, expect, it } from "vitest";
import { figure, inletLine, inletTip, modelWord, type FlowRegimeInlet } from "./flowRegimeModel";

const inlet: FlowRegimeInlet = { boundary: "b", name: "inlet", reason: "", displays: {} };

describe("the flow-regime readout", () => {
  it("prints each number as it is read", () => {
    expect([19960.4, 6.9712, 0.2881, 1.277e6].map(figure)).toEqual(["19,960", "6.97", "0.288", "1.28e+6"]);
  });
  it("says one inlet in a line, with only the numbers it has", () => {
    expect(inletLine({ ...inlet, reynolds: 50000, prandtl: 7, mach: null })).toBe("inlet: Re 50,000 · Pr 7");
    expect(inletLine({ ...inlet, reynolds: 310, grashof: 2000, richardson: 0.5, convection: "mixed" })).toBe("inlet: Re 310 · Gr 2,000 · Ri 0.5 (mixed convection)");
    expect(inletLine({ ...inlet, reason: "its speed is not set" })).toBe("inlet: its speed is not set");
  });
  it("says what the number rests on", () => {
    expect(inletTip({ ...inlet, displays: { speed: "1 m/s", hydraulic_diameter: "50 mm" } })).toBe("Mean speed 1 m/s; hydraulic diameter 50 mm (4 × area over the wetted edge)");
  });
  it("names the models as the cards do", () => {
    expect([modelWord("kOmegaSST"), modelWord("laminar")]).toEqual(["k-ω SST", "Laminar"]);
  });
});
