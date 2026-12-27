import { describe, expect, it } from "vitest";
import { applyEngineHostTools, readSolveEngines } from "./runApi";

const payload = {
  engines: [
    { id: "of14.incompressibleFluid", label: "OpenFOAM 14", built: true, turbulence: ["laminar"], why: "", needs: ["foamRun"] },
    { id: "gpu.pimple", label: "gpuPimpleFoam", built: true, turbulence: ["laminar"], why: "Transient on one GPU.", needs: ["gpuPimpleFoam"] },
    { id: "gpu.species", label: "gpuSpeciesFoam", built: true, turbulence: [], why: "", needs: ["chemkinToFoam", "gpuSpeciesFoam"] },
    { id: "old.engine", label: "Not built", built: false, turbulence: [], why: "Coming later.", needs: ["nothing"] },
  ],
};

describe("solve.engines on a host", () => {
  it("reads the programs each engine needs, and none from an older server", () => {
    const engines = readSolveEngines(payload);
    expect(engines[1].needs).toEqual(["gpuPimpleFoam"]);
    expect(readSolveEngines({ engines: [{ id: "x", built: true }] })[0].needs).toEqual([]);
  });

  it("marks an engine unavailable when the host reports its program missing, naming it", () => {
    const engines = applyEngineHostTools(readSolveEngines(payload), { foamRun: "C:/of/foamRun.exe", gpuPimpleFoam: null, chemkinToFoam: "C:/of/chemkinToFoam.exe", gpuSpeciesFoam: null });
    expect(engines.map((e) => e.built)).toEqual([true, false, false, false]);
    expect(engines[1].why).toBe("Not installed on this host: gpuPimpleFoam");
    expect(engines[2].why).toBe("Not installed on this host: gpuSpeciesFoam");
    expect(engines[3].why).toBe("Coming later.");
  });

  it("refuses nothing without an answer, or for a program the host was not asked about", () => {
    const engines = readSolveEngines(payload);
    expect(applyEngineHostTools(engines, null).every((e, i) => e.built === engines[i].built)).toBe(true);
    expect(applyEngineHostTools(engines, { foamRun: "x" })[1].built).toBe(true);
  });
});
