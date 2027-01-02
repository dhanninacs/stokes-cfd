import { describe, expect, it } from "vitest";
import type { MesherInfo } from "./meshPanelModel";
import { canUse, readTrials, trialChoices, trialVariants, trialWord } from "./meshTrialsModel";

const mesher = (id: string, over: Partial<MesherInfo> = {}): MesherInfo => ({ id, label: id.toUpperCase(), built: true, domains: ["part"], why: "", outputStructures: [], ...over });
const meshers = [mesher("snappy"), mesher("cfmesh.tet", { label: "Tetrahedral (tetMesh)" }), mesher("blockmesh", { domains: ["box"] }), mesher("file"), mesher("later", { built: false }), mesher("gmsh", { hostWhy: "gmsh is not on this computer" })];

describe("trialChoices", () => {
  it("offers two cell counts and the other types this computer can make of a part", () => {
    expect(trialChoices(meshers, "snappy").map((c) => c.key)).toEqual(["half_the_cells", "twice_the_cells", "cfmesh_tet"]);
  });
  it("sends the ticked ones, a type under its own id", () => {
    expect(trialVariants(trialChoices(meshers, "snappy"), new Set(["twice_the_cells", "cfmesh_tet"]))).toEqual([
      { name: "twice_the_cells", scale: 0.794 },
      { name: "cfmesh_tet", mesher: "cfmesh.tet" },
    ]);
  });
});

describe("readTrials", () => {
  const row = (name: string, over: Record<string, unknown> = {}) => ({ name, state: "done", step: "", cells: 1000, mesh_ok: true, quality: { max_non_ortho: 41.2, max_skewness: 1.5 }, missed: [], error: "", ...over });
  const choices = trialChoices(meshers, "snappy");

  it("reads rows, the best one and the sentence", () => {
    const found = readTrials({ id: "n1", state: "done", best: "cfmesh_tet", verdict: "cfmesh_tet meets every goal.", variants: [row("cfmesh_tet"), row("as_set", { mesh_ok: false, missed: ["a gap was lost"] }), row("my_own")] }, choices);
    expect(found?.rows.map((r) => [r.label, r.best])).toEqual([["Tetrahedral", true], ["As it is set", false], ["my own", false]]);
    expect(found?.rows[1].missed).toEqual(["a gap was lost"]);
    expect(found?.rows[0].detail).toBe("tetMesh");
    expect(found?.verdict).toBe("“Tetrahedral” meets every goal.");
    expect(found?.running).toBe(false);
    expect(found?.rows.map(canUse)).toEqual([true, false, true]);
  });
  it("says where each row is", () => {
    const words = [row("a", { state: "queued" }), row("b", { state: "running", step: "mesh" }), row("c", { state: "running", step: "check" }), row("d", { state: "failed" }), row("e", { mesh_ok: false }), row("f")];
    const found = readTrials({ id: "n1", state: "running", variants: words }, choices);
    expect(found?.running).toBe(true);
    expect(found?.rows.map(trialWord)).toEqual(["waiting", "meshing", "checking", "failed", "fails its check", "passes"]);
  });
  it("gives nothing for a reply that is not one, and blanks for figures not measured", () => {
    expect(readTrials(null, choices)).toBeNull();
    expect(readTrials({ id: "n1" }, choices)).toBeNull();
    expect(readTrials({ id: "n1", state: "running", variants: [row("a", { quality: {} })] }, choices)?.rows[0].angle).toBeNull();
  });
});
