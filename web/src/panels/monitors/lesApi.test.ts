import { expect, it } from "vitest";
import { readLes } from "./lesApi";

it("reads the sentence and the step that refines the mesh", () => {
  const next = [{ command: "mesh.adapt", params: { run: "r_1", field: "eddies", smallest: 2e-4 } }];
  const found = readLes({ run: "r_1", state: "ready", says: "In 62 % of the volume", next });
  expect(found).toEqual({ reading: false, says: "In 62 % of the volume", next: next[0] });
  expect(readLes({ state: "reading" })).toEqual({ reading: true, says: "", next: null });
});

it("offers no other command than the one it knows", () => {
  expect(readLes({ state: "ready", says: "", next: [{ command: "project.delete", params: {} }] }).next).toBeNull();
  expect(readLes(null).next).toBeNull();
});
