import { describe, expect, it, vi } from "vitest";
import { isVolumeMesh, applyImportedZones, zonesLine } from "./meshImport";

const MADE = { regions: [{}], boundaries: [{}, {}], undecided: [] };

describe("importing a mesh of cells", () => {
  it("knows the file by its suffix", () => {
    expect(isVolumeMesh("C:/a/Duct.MSH")).toBe(true);
    expect(isVolumeMesh("C:/a/duct.nas")).toBe(true);
    expect(isVolumeMesh("C:/a/duct.bdf")).toBe(true);
    expect(isVolumeMesh("C:/a/duct.cgns")).toBe(true);
    expect(isVolumeMesh("C:/a/duct.stl")).toBe(false);
    expect(isVolumeMesh("C:/a/nas")).toBe(false);
  });

  it("says what came and what is left", () => {
    expect(zonesLine(MADE)).toBe("The mesh came with 1 body and 2 boundaries. Add materials and the inlet values.");
    expect(zonesLine({ ...MADE, undecided: [{ name: "side_a" }, { name: "side_b" }] })).toContain("Choose a condition for side_a, side_b.");
  });

  it("waits for the parts, then applies the zones once", async () => {
    const states = ["importing", "ready"];
    const execute = vi.fn(async (method: string) => (method === "geometry.info" ? { import: { status: states.shift() } } : MADE));
    const pause = vi.fn(async () => undefined);
    expect(await applyImportedZones(execute, { id: "n1", import: { status: "importing" } }, pause)).toContain("1 body");
    expect(pause).toHaveBeenCalledTimes(2);
    expect(execute.mock.calls.filter(([m]) => m === "mesh.use_zones")).toEqual([["mesh.use_zones", { node: "n1" }]]);
  });

  it("leaves a failed import alone", async () => {
    const execute = vi.fn(async () => ({ import: { status: "failed" } }));
    expect(await applyImportedZones(execute, { id: "n1", import: { status: "importing" } }, async () => undefined)).toBeNull();
    expect(execute).toHaveBeenCalledTimes(1);
  });
});
