import { describe, expect, it } from "vitest";
import { hiddenByPhysics } from "./conditions";
import { GPU_SPECIES_ENGINE, SPECIES_BASIC, SPECIES_ENGINE, SPECIES_FIELDS, SPECIES_SECTION, SOLVER_SETTINGS_SECTIONS, solverOptionLabel, solverSettingIncluded } from "./settingsPresentation";
import { mechanismLine, mechanismTip, readMechanism } from "./speciesModel";
import { setupContextOf, visibleFields } from "../setup/basicSets";
import { kind } from "../setup/kindFixtures";
import { residualLabel } from "../state/residualSeries";

const base = { energy: false, turbulence: "laminar", transient: true };

describe("species settings (ADR-0052)", () => {
  it("shows the species section only with the species engine", () => {
    for (const name of SPECIES_FIELDS) {
      expect(solverSettingIncluded(name, { ...base, engine: SPECIES_ENGINE, mechanism: "file" })).toBe(true);
      expect(solverSettingIncluded(name, { ...base, engine: "of14.fluid" })).toBe(false);
    }
    expect(SOLVER_SETTINGS_SECTIONS.find((s) => s.id === SPECIES_SECTION)?.fields).toEqual(SPECIES_FIELDS.filter((name) => name !== "initial_temperature"));
    // The starting temperature is with the other starting fields; with species it is Basic all the same.
    expect(SPECIES_BASIC).toContain("initial_temperature");
  });

  it("shows the same section for its GPU twin, gpu.species (ADR-0062 M4b)", () => {
    for (const name of SPECIES_FIELDS) {
      expect(solverSettingIncluded(name, { ...base, engine: GPU_SPECIES_ENGINE, mechanism: "file" })).toBe(true);
    }
    expect(solverSettingIncluded("energy", { ...base, engine: GPU_SPECIES_ENGINE })).toBe(false);
    expect(setupContextOf({ engine: GPU_SPECIES_ENGINE }).species).toBe(true);
  });

  it("shows the mechanism file only for a file mechanism", () => {
    expect(solverSettingIncluded("mechanism_file", { ...base, engine: SPECIES_ENGINE, mechanism: "gri30" })).toBe(false);
    expect(solverSettingIncluded("mechanism_file", { ...base, engine: SPECIES_ENGINE, mechanism: "file" })).toBe(true);
  });

  it("hides the energy switch and the density model the species engine fixes", () => {
    for (const name of ["energy", "density_model", "molar_mass"]) {
      expect(solverSettingIncluded(name, { ...base, engine: SPECIES_ENGINE })).toBe(false);
    }
    expect(solverSettingIncluded("energy", { ...base, engine: "of14.fluid" })).toBe(true);
  });

  it("names the mechanisms and models in words", () => {
    expect(solverOptionLabel("mechanism", "h2o2")).toMatch(/Hydrogen/);
    expect(solverOptionLabel("combustion_model", "EDC")).toMatch(/Eddy/);
    expect(solverOptionLabel("composition_basis", "mole")).toBe("Mole fractions");
    expect(solverOptionLabel("chemistry_solver", "gpu")).toMatch(/GPU/);
  });

  it("makes the mechanism and the initial mixture Basic with the species engine", () => {
    const names = ["engine", "iterations", ...SPECIES_FIELDS];
    const ctx = setupContextOf({ engine: SPECIES_ENGINE });
    const levels = visibleFields("solver_settings", names, { engine: SPECIES_ENGINE, mechanism: "file" }, ctx);
    for (const name of SPECIES_BASIC) expect(levels[name]).toBe("basic");
    expect(levels.reactions).toBe("advanced");
    const plain = visibleFields("solver_settings", names, { engine: "of14.fluid" }, setupContextOf({ engine: "of14.fluid" }));
    for (const name of SPECIES_FIELDS) expect(plain[name]).toBe("hidden");
  });

  it("reads the species engine as energy on and species on", () => {
    const ctx = setupContextOf({ engine: SPECIES_ENGINE, energy: false });
    expect(ctx.energy).toBe(true);
    expect(ctx.species).toBe(true);
    expect(setupContextOf({ engine: "of14.fluid" }).species).toBe(false);
  });
});

describe("species boundaries", () => {
  const inlet = kind("velocity_inlet", [["velocity", true], ["temperature"], ["composition", false, {}, { type: "string", default: "" }]]);
  const outlet = kind("pressure_outlet", [["pressure"], ["backflow_temperature"], ["backflow_composition", false, {}, { type: "string", default: "" }]]);
  const names = ["kind", "velocity", "temperature", "composition", "pressure", "backflow_temperature", "backflow_composition"];

  it("hides compositions without the species engine", () => {
    expect(hiddenByPhysics("composition", { energy: true, turbulence: "laminar" })).toBe(true);
    expect(hiddenByPhysics("backflow_composition", { energy: true, turbulence: "laminar", species: true })).toBe(false);
  });

  it("makes an inlet's composition a lead value and an outlet's backflow Advanced", () => {
    const ctx = setupContextOf({ engine: SPECIES_ENGINE });
    const kinds = [inlet, outlet];
    expect(visibleFields("boundary", names, { kind: "velocity_inlet" }, ctx, kinds).composition).toBe("basic");
    expect(visibleFields("boundary", names, { kind: "pressure_outlet" }, ctx, kinds).backflow_composition).toBe("advanced");
    const plain = setupContextOf({ engine: "of14.fluid", energy: true });
    expect(visibleFields("boundary", names, { kind: "velocity_inlet" }, plain, kinds).composition).toBe("hidden");
  });
});

describe("mechanism summary and residuals", () => {
  it("reads species.mechanism defensively", () => {
    expect(readMechanism(null)).toBeNull();
    expect(readMechanism({ species: [] })).toBeNull();
    const m = readMechanism({ label: "H2/O2", species: ["H2", "O2", "N2"], reactions: 29, temperature_range: [300, 3500], warnings: ["no transport"] });
    expect(m).not.toBeNull();
    expect(mechanismLine(m!)).toBe("3 species, 29 reactions, thermo 300-3500 K");
    expect(mechanismTip(m!)).toMatch(/H2 O2 N2[\s\S]*300-3500 K[\s\S]*no transport/);
    expect(readMechanism({ species: ["A"], temperature_range: [0, 0] })?.temperatureRange).toBeNull();
  });

  it("labels the folded species residual", () => {
    expect(residualLabel("Yi")).toBe("Species (max)");
  });
});
