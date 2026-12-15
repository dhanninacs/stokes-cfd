import { describe, expect, it } from "vitest";
import { editPlan, pickedFaces, planMissing, readPlan, readTemplates, shownValue, typedValue, type Plan } from "./templateModel";

const RAW = {
  template: "pipe",
  label: "Pipe",
  bodies: { fluid: "n_1", solid: null },
  choices: [{ id: "n_1", name: "box" }],
  materials: [{ body: "fluid", material: null, template: "liquid", name: "water" }],
  settings: [{ name: "energy", label: "Energy", value: false, why: "no temperature" }, { name: "gravity", label: "Gravity", value: [0, 0, -9.81] }],
  boundaries: [{ name: "inlet", role: "inlet", kind: "velocity_inlet", include: true, faces: [], why: "pick the faces", values: [{ name: "velocity", label: "Velocity", unit: "m/s", value: null, required: true }] }],
  mesh: [{ name: "base_size", label: "Base size", value: 0.002, unit: "m" }],
  monitors: [{ name: "p", kind: "surface", include: true }],
  kept: "whatever else the server sends",
};
const plan = readPlan(RAW) as Plan;

describe("the template dialog's plan", () => {
  it("says what is missing until it is given", () => {
    expect(planMissing(plan)).toEqual(["Choose the solid body", "Pick the faces of inlet", "Give inlet its velocity"]);
    let next = editPlan(plan, { boundary: 0, faces: [{ part: "n_1", faces: [3, 4] }] });
    next = editPlan(next, { boundary: 0, name: "velocity", value: "2 [m/s]" });
    expect(planMissing(next)).toEqual(["Choose the solid body"]);
    expect(next.boundaries[0]).toMatchObject({ count: 2, why: "picked in the view" });
    expect(planMissing(editPlan(plan, { boundary: 0, include: false }))).toEqual(["Choose the solid body"]);
  });
  it("edits a copy and sends back everything the server sent", () => {
    const next = editPlan(editPlan(plan, { list: "settings", name: "energy", value: true }), { material: "fluid", template: "gas" });
    expect(next.raw).toMatchObject({ kept: RAW.kept, settings: [{ value: true }, {}], materials: [{ template: "gas", name: "air" }] });
    expect(RAW.settings[0]!.value).toBe(false);
    expect(editPlan(plan, { monitor: 0, include: false }).monitors[0]!.include).toBe(false);
  });
  it("reads what is typed as the kind of value it is", () => {
    const gravity = plan.settings[1]!;
    expect(shownValue(gravity.value)).toBe("0, 0, -9.81");
    expect(typedValue("0, -9.81, 0", gravity)).toEqual([0, -9.81, 0]);
    expect(typedValue("2 [mm]", plan.mesh[0]!)).toBe("2 [mm]");
    expect(typedValue("0.003", plan.mesh[0]!)).toBe(0.003);
    expect(typedValue(" ", plan.mesh[0]!)).toBeNull();
  });
  it("reads the list and a pick", () => {
    expect(readTemplates({ templates: [{ id: "user:a", label: "A", own: true }, {}] })).toEqual([{ id: "user:a", label: "A", summary: "", own: true }]);
    expect(pickedFaces({ n_1: [4, 3], n_2: [] })).toEqual([{ part: "n_1", faces: [3, 4] }]);
    expect(readPlan({})).toBeNull();
  });
});
