/** An incompressible pressure the server gives in Pa: the legend, the monitors and the tooltips (hand case: 2.5 m2/s2 of water is 2500 Pa). */
import { describe, expect, it } from "vitest";
import { fieldTitle } from "./fieldsModel";
import { dropReadout, kinematicNote } from "./legendModel";
import { monitorPressureUnits, pressureDrop, readMonitorsAt } from "./monitorsModel";
import { probeDetail } from "./probeModel";
import { readRunFields } from "./resultsApi";
import { readMonitors } from "./runApi";
import { readStreams } from "./streamsModel";

const data = readRunFields({ run: "r_1", time: 1, surfaces: "ok", two_d: false, density: 1000, fields: [{ name: "p", units: "Pa", min: 0, max: 2500, kinematic: { units: "m2/s2", min: 0, max: 2.5 } }, { name: "U_mag", units: "m/s", min: 0, max: 1 }] });

describe("pressure in pascals", () => {
  it("titles the legend as a pressure and keeps the solver's number in the tooltip", () => {
    expect(fieldTitle(data, "p")).toBe("p (Pa)");
    expect(kinematicNote(data, "p")).toBe("The solver's p/ρ: 0 to 2.5 m2/s2, times ρ = 1000 kg/m3");
    expect(kinematicNote(data, "U_mag")).toBe("");
    expect(kinematicNote({ ...data!, density: undefined }, "p")).toBe("");
  });

  it("reads both answers of 2-D", () => {
    expect(data?.twoD).toBe(false);
  });

  const monitors = readMonitors({ inlet: { flow_rate: -1, p_mean: 2.5, p_mean_pa: 2500 }, outlet: { flow_rate: 1, p_mean: 0, p_mean_pa: 0 } });

  it("heads the monitors with the unit of the numbers in them", () => {
    expect(monitorPressureUnits(monitors, "m2/s2")).toBe("Pa");
    expect(monitorPressureUnits(readMonitors({ inlet: { p_mean: 2.5 } }), "m2/s2")).toBe("m2/s2");
    expect(readMonitorsAt({ sampled: 1, monitors: { inlet: { p_mean: 2.5, p_mean_pa: 2500 } } })?.monitors[0].pMean).toBe(2500);
  });

  it("gives the drop in Pa, with p/ρ and the run's density behind it", () => {
    const drop = pressureDrop(monitors, "Pa");
    expect(drop).toMatchObject({ value: 2500, kinematic: 2.5, units: "Pa" });
    expect(dropReadout(drop!.kinematic!, "m2/s2", 1000)).toEqual({ symbol: "Δp", text: "2500", units: "Pa", detail: "Δp/ρ = 2.5 m2/s2, ρ = 1000 kg/m3" });
  });

  it("explains a probe and a stream the same way, and says nothing of a run that was already in Pa", () => {
    expect(probeDetail({ values: [2500], density: 1000, kinematic: { units: "m2/s2", values: [2.5] } })).toBe("The solver's p/ρ: 2.5 m2/s2, times ρ = 1000 kg/m3");
    expect(probeDetail({ values: [101325] })).toBe("");
    const s = readStreams({ streams: [{ region: "a", pressure_drop: 2500, density: 1000, kinematic: { pressure_drop: 2.5 } }, { region: "b", pressure_drop: 1 }] });
    expect(s.streams[0].dropDetail).toBe("Δp/ρ = 2.5 m²/s², ρ = 1000 kg/m³");
    expect(s.streams[1].dropDetail).toBeUndefined();
  });
});
