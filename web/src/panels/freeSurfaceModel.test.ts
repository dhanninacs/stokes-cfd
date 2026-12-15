import { describe, expect, it } from "vitest";
import { setupContextOf, visibleFields } from "../setup/basicSets";
import { hiddenByPhysics } from "./conditions";
import { FREE_SURFACE_ENGINE, TWO_FLUID_FIELDS, fillOutline, levelLine, pairLine, readStatus, regionBasics, regionFieldApplies, volumeLine } from "./freeSurfaceModel";
import { solverSettingIncluded } from "./settingsPresentation";

const two = setupContextOf({ engine: FREE_SURFACE_ENGINE, transient: true });

describe("the two-fluid fields", () => {
  it("are on a region's page only with the free-surface engine, and only the chosen shape's", () => {
    const params = { fill: "sphere" };
    const names = ["material", "kind", ...TWO_FLUID_FIELDS];
    const on = visibleFields("region", names, params, two);
    expect(on.second_material).toBe("basic");
    expect(on.fill_radius).toBe("basic");
    expect(on.contact_angle).toBe("advanced");
    expect(on.fill_level).toBe("hidden");
    const off = visibleFields("region", names, params, setupContextOf({ engine: "of14.fluid" }));
    for (const name of TWO_FLUID_FIELDS) expect(off[name]).toBe("hidden");
    expect(off.material).toBe("basic");
  });

  it("need what their shape reads", () => {
    expect(regionBasics({})).toEqual(["second_material", "surface_tension", "fill", "fill_level"]);
    expect(regionFieldApplies("fill_size", { fill: "box" }, true)).toBe(true);
    expect(regionFieldApplies("fill_size", { fill: "level" }, true)).toBe(false);
  });

  it("are hidden on a boundary with one fluid", () => {
    expect(hiddenByPhysics("phase_fraction", two)).toBe(false);
    expect(hiddenByPhysics("contact_angle", setupContextOf({}))).toBe(true);
  });

  it("leave out of the settings what a free surface cannot have", () => {
    const context = { energy: false, turbulence: "laminar", transient: true, engine: FREE_SURFACE_ENGINE };
    for (const name of ["energy", "transient", "turbulence", "pressure_solver"]) expect(solverSettingIncluded(name, context)).toBe(false);
    for (const name of ["gravity", "max_surface_courant", "end_time"]) expect(solverSettingIncluded(name, context)).toBe(true);
    expect(solverSettingIncluded("max_surface_courant", { ...context, engine: "of14.fluid" })).toBe(false);
  });
});

describe("what the server answers, in words and lines", () => {
  const status = readStatus({
    on: true,
    region: { id: "n_1", name: "fluid" },
    heavier: { name: "water_liquid", density: 998 },
    lighter: { name: "air", density: 1.2 },
    problem: null,
    fill: { shape: "level", polygon: [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]] },
  });

  it("names the fluids and outlines a level with its edges and diagonals", () => {
    expect(pairLine(status)).toBe("water liquid under air");
    expect(status.outline).toHaveLength(6 * 6);
    expect(readStatus({ on: false }).on).toBe(false);
    expect(fillOutline({ shape: "box", min: [0, 0, 0], max: [1, 1, 1] })).toHaveLength(12 * 6);
    expect(fillOutline(null)).toEqual([]);
  });

  it("says how well the fluid was kept, as an alert when it was not", () => {
    expect(volumeLine({ state: "ready", text: "water volume changed 0.02 %", percent: 0.02 })).toMatchObject({ text: "Water volume changed 0.02 %", bad: false });
    expect(volumeLine({ state: "ready", text: "water volume changed 3 %", percent: -3 })?.bad).toBe(true);
    expect(volumeLine({ state: "waiting", text: "", percent: null })).toBeNull();
  });

  it("says a level as a depth", () => {
    expect(levelLine({ fluid: "water", at: "surface", level: 0.25, depth: 0.05, levels: [0.25] }).text).toBe("50 mm deep");
    expect(levelLine({ fluid: "water", at: "dry", level: null, depth: 0, levels: [] }).text).toBe("No water there");
    expect(levelLine({ fluid: "water", at: "full", level: null, depth: 1, levels: [] }).text).toBe("Full to the top");
  });
});
