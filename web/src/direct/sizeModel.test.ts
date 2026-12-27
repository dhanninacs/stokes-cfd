import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { handleOf, sizeFromDrag, sizeOf, startSize, typedSize } from "./sizeModel";

const op = (type: string, params: Record<string, unknown>) => ({ id: "o", type, name: "f", status: "ok", path: "/geometry/operations/f", children_count: 0, params }) as unknown as NodeSummary;
const q = (value: number, expr?: string) => ({ value, unit: "m", ...(expr === undefined ? {} : { expr }) });

describe("the size a feature is changed by", () => {
  it("is the feature's own main size, in millimetres", () => {
    expect(sizeOf(op("edge_blend", { size: q(0.002) }))).toMatchObject({ name: "size", value: 2, expression: null });
    expect(sizeOf(op("push_pull", { distance: q(-0.003) }))).toMatchObject({ value: -3, signed: true });
    expect(sizeOf(op("boolean", {}))).toBeNull();
    expect(sizeOf(null)).toBeNull();
  });
  it("keeps a formula apart from a plain length", () => {
    expect(sizeOf(op("hole", { diameter: q(0.005, "5 [mm]") }))!.expression).toBeNull();
    expect(sizeOf(op("edge_blend", { size: q(0.002, "t / 5") }))!.expression).toBe("t / 5");
  });
});

describe("dragging and typing it", () => {
  const fillet = { value: 2, factor: 1 };
  it("follows the arrow in tidy steps and never reaches nothing", () => {
    expect(sizeFromDrag(fillet, [10, 0], [30, 5])).toBe(5);
    expect(sizeFromDrag(fillet, [10, 0], [-500, 0])).toBeGreaterThan(0);
    expect(sizeFromDrag({ value: 10, factor: 2 }, [0, -10], [0, -20])).toBe(14);
  });
  it("lets a face be pushed in, but not by nothing", () => {
    const push = { value: 1, factor: 1, signed: true };
    expect(sizeFromDrag(push, [10, 0], [-40, 0])).toBe(-3);
    expect(sizeFromDrag(push, [10, 0], [-10, 0])).not.toBe(0);
  });
  it("sends a number as millimetres and a formula as it is", () => {
    expect(typedSize("3", false)).toBe("3 [mm]");
    expect(typedSize("2,5", false)).toBe("2.5 [mm]");
    expect(typedSize("D / 20", false)).toBe("D / 20");
    expect(typedSize("-3", false)).toBeNull();
    expect(typedSize("-3", true)).toBe("-3 [mm]");
    expect(typedSize("0", true)).toBeNull();
  });
  it("starts with a tidy share of the body", () => {
    expect(startSize(120, 0.02)).toBe(2);
    expect(startSize(30, 0.02)).toBe(0.5);
    expect(startSize(0, 0.02)).toBe(1);
  });
});

describe("where the arrow stands", () => {
  it("reads the run's report, and does without one", () => {
    expect(handleOf({ report: { handle: { at: [0, 0, 0.01], along: [0, 0, 1] } } })).toEqual({ at: [0, 0, 0.01], along: [0, 0, 1] });
    expect(handleOf({ report: { handle: { at: [0, 0], along: [0, 0, 1] } } })).toBeNull();
    expect(handleOf({ report: { handle: { at: [0, 0, 0], along: [0, 0, 0] } } })).toBeNull();
    expect(handleOf(null)).toBeNull();
  });
});
