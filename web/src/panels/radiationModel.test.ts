/** Radiation's choices and readouts: when its settings show, what the advice and the heat table say. */
import { describe, expect, it } from "vitest";
import { hiddenByPhysics } from "./conditions";
import { RAY_CHOICES, radiationIncluded, rayChoice, readAdvice, readHeatBalance, solvedRadiation } from "./radiationModel";

describe("which radiation settings show", () => {
  const fluid = { energy: true, engine: "of14.fluid" };
  it("offers radiation on the thermal engine only, and its values once it is on", () => {
    expect(radiationIncluded("radiation", fluid)).toBe(true);
    expect(radiationIncluded("radiation", { energy: true, engine: "coupled.simple" })).toBe(false);
    expect(radiationIncluded("radiation", { energy: false, engine: "of14.fluid" })).toBe(false);
    expect(radiationIncluded("wall_emissivity", { ...fluid, radiation: "none" })).toBe(false);
    expect(radiationIncluded("wall_emissivity", { ...fluid, radiation: "P1" })).toBe(true);
  });
  it("keeps the ray directions for the ray model", () => {
    expect(radiationIncluded("radiation_polar", { ...fluid, radiation: "P1" })).toBe(false);
    expect(radiationIncluded("radiation_polar", { ...fluid, radiation: "fvDOM" })).toBe(true);
  });
  it("never hides a radiation model that is set where it cannot run, so it can be turned off", () => {
    expect(radiationIncluded("radiation", { energy: true, engine: "coupled.simple", radiation: "P1" })).toBe(true);
  });
  it("hides a boundary's emissivity and radiation temperature without radiation", () => {
    const physics = { energy: true, turbulence: "laminar" };
    expect(hiddenByPhysics("emissivity", physics)).toBe(true);
    expect(hiddenByPhysics("radiation_temperature", { ...physics, radiation: true })).toBe(false);
  });
});

describe("the ray directions", () => {
  it("offers even polar counts only, which the server takes, and says its own totals", () => {
    for (const c of RAY_CHOICES) {
      expect(c.polar % 2).toBe(0);
      expect(c.sub).toBe(`${4 * c.azimuthal * c.polar} rays`);
    }
  });
  it("names the offered set, or none for the user's own counts", () => {
    expect(rayChoice({ radiation_azimuthal: 3, radiation_polar: 6 })).toBe("medium");
    expect(rayChoice({ radiation_azimuthal: 5, radiation_polar: 6 })).toBeNull();
  });
});

describe("the advice", () => {
  it("carries the comparison and its sources to the tooltip", () => {
    const read = readAdvice({ verdict: "matters", suggestion: "Solve it", hot: 800, cold: 300, radiation_coefficient: 40.98, convection_coefficient: [2, 25], sources: { radiation: "eq. A", convection: "table B" } });
    expect(read?.verdict).toBe("matters");
    expect(read?.detail).toContain("41 W/m²/K (eq. A)");
    expect(read?.detail).toContain("2 to 25 W/m²/K (table B)");
  });
  it("has no tooltip without a comparison and nothing for a malformed answer", () => {
    expect(readAdvice({ verdict: "unknown", suggestion: "Set two temperatures" })?.detail).toBe("");
    expect(readAdvice({})).toBeNull();
  });
});

describe("the heat by surface", () => {
  it("splits a wall and leaves an opening its radiation only", () => {
    const read = readHeatBalance({
      surfaces: [
        { name: "hot", region: "", kind: "wall", convective: 14.33, radiative: 66.61, total: 80.94 },
        { name: "inlet", region: "", kind: "inlet", convective: null, radiative: -27.56, total: null },
      ],
      regions: [{ region: "", imbalance: 0.0001 }],
    });
    expect(read?.rows[0]).toMatchObject({ name: "hot", convective: "+14.33 W", radiative: "+66.61 W", total: "+80.94 W" });
    expect(read?.rows[1]).toMatchObject({ convective: "-", radiative: "-27.56 W", total: "-" });
    expect(read?.lines).toEqual(["Heat agrees with the gas to 0.01 %"]);
  });
  it("is nothing for a run without one", () => {
    expect(readHeatBalance({ surfaces: [] })).toBeNull();
  });
});

describe("solvedRadiation", () => {
  it("reads it from the run's own residuals, so no other run is asked for a balance it has not got", () => {
    const run = (...names: string[]) => ({ last: names.map((name) => ({ name })) });
    expect(solvedRadiation(run("Ux", "e", "ILambda"))).toBe(true);
    expect(solvedRadiation(run("chip.e", "fluid.G"))).toBe(true);
    expect(solvedRadiation(run("Ux", "p", "e", "GG"))).toBe(false);
    expect(solvedRadiation(undefined)).toBe(false);
  });
});
