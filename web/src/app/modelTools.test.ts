/** One set of tools for both kinds of body (ADR-0065 decision 10). */
import { describe, expect, it } from "vitest";
import type { CreateEntry } from "./createEntries";
import { TOOL_ICONS } from "./buildTools";
import { modelEntries, type ModelMode } from "./modelTools";

const part = (id: string, params: object) => ({ id, type: "part", name: id, status: "ok", path: `/geometry/parts/${id}`, children_count: 0, params });
const tree = {
  id: "root",
  type: "project",
  name: "p",
  status: "ok",
  path: "/",
  children_count: 1,
  params: {},
  children: [part("solid", { family: "brep", derived: "o1" }), part("field", { family: "implicit", derived: "o2" }), part("step", { family: "brep" }), part("stl", { family: "mesh" })],
};
const none = { faces: {}, edges: {}, vertices: {} };
const tools = (mode: ModelMode, bodies: string[]) => {
  const groups = modelEntries(mode, { picked: { ...none, bodies } as never, pickMode: "body", tree: tree as never, operationTypes: {} });
  return new Map(groups.flatMap((g) => g.entries ?? []).map((e): [string, CreateEntry] => [e.id, e]));
};

describe("the tools of each mode", () => {
  it("offers features, fluid and the shared shapes in both, each with an icon", () => {
    for (const mode of ["solid", "implicit"] as const) {
      const found = tools(mode, ["field"]);
      for (const id of ["solid-fillet", "solid-hole", "solid-push", "solid-pipe", "solid-coil", "solid-wing", "fluid-volume", "pattern-grid", "modify-lattice", "field-solid"]) expect(found.has(id), `${mode} ${id}`).toBe(true);
      for (const id of found.keys()) expect(TOOL_ICONS[id], id).toBeDefined();
    }
  });

  it("lets either mode work on a solid or an implicit body made here", () => {
    for (const body of ["solid", "field"]) {
      expect(tools("solid", [body]).get("modify-lattice")!.enabled, body).toBe(true);
      expect(tools("solid", [body]).get("transform-rotate")!.enabled, body).toBe(true);
      expect(tools("implicit", [body]).get("modify-offset")!.enabled, body).toBe(true);
      expect(tools("implicit", [body]).get("pattern-grid")!.enabled, body).toBe(true);
    }
    expect(tools("solid", ["solid", "field"]).get("combine-union")!.enabled).toBe(true);
  });

  it("does not offer a field of an imported body, nor anything on a mesh", () => {
    expect(tools("implicit", ["step"]).get("modify-offset")!.enabled).toBe(false);
    expect(tools("solid", ["step"]).get("fluid-volume")!.enabled).toBe(true);
    expect(tools("solid", ["stl"]).get("transform-rotate")!.enabled).toBe(false);
  });
});
