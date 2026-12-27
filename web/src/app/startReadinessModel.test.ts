import { describe, expect, it } from "vitest";
import { readinessLine } from "./startReadinessModel";

describe("readinessLine", () => {
  it("says a computer is ready and what with", () => {
    const line = readinessLine({ ready: true, computer: { gpus: [] }, meshers: ["snappy", "gmsh"], install: [] })!;
    expect(line).toEqual({ ready: true, text: "Ready to mesh and solve", detail: "OpenFOAM found, 2 meshers, no NVIDIA GPU." });
  });
  it("names the first missing piece and says how to get it", () => {
    const line = readinessLine({ ready: false, install: [{ item: "openfoam", how: "Get FoamWin in Settings" }] })!;
    expect(line).toEqual({ ready: false, text: "Not ready: no OpenFOAM", detail: "Get FoamWin in Settings" });
  });
  it("shows nothing for an answer it cannot read", () => {
    expect(readinessLine(null)).toBeNull();
    expect(readinessLine({})).toBeNull();
  });
});
