import { describe, expect, it } from "vitest";
import { changesSettings, readAdvice, readNext } from "./meshAdviceModel";

const label = (id: string) => ({ swept: "Swept" })[id] ?? id;
const DO = { command: "mesh.configure", params: { mesher: "swept", values: { sweep_layers: 12 } } };

describe("the mesh advice as the pages show it", () => {
  it("is one short line, with the reasons behind it", () => {
    const view = readAdvice({ mesher: "swept", cells: 41230, because: ["One outline.", "3 thin layers."], missing: [], do: DO }, label);
    expect(view?.line).toMatch(/^Swept · about 41 ?k cells$/i);
    expect(view?.because).toEqual(["One outline.", "3 thin layers."]);
    expect(view?.call).toEqual(DO);
  });

  it("says nothing without a call to apply", () => {
    expect(readAdvice({ mesher: "swept" }, label)).toBeNull();
    expect(readAdvice(null, label)).toBeNull();
  });
});

describe("what a finished mesh still needs", () => {
  it("is nothing for a good mesh and for an older server", () => {
    expect(readNext({ next: [] })).toEqual([]);
    expect(readNext({ ok: true })).toEqual([]);
  });

  it("is a press only when a setting changes", () => {
    const steps = readNext({
      next: [
        { problem: "the mesh fills 47 % of the part", why: "A passage was closed.", do: DO },
        { problem: "some faces belong to no boundary", why: "They are walls.", do: { command: "boundary.uncovered", params: {} } },
        { problem: "x", why: "y" },
      ],
    });
    expect(steps.map(changesSettings)).toEqual([true, false, false]);
    expect(steps[0].problem).toContain("47 %");
  });
});
