import { describe, expect, it } from "vitest";
import { mergeView } from "./viewMerge";

describe("view.show's partial view", () => {
  it("replaces only what the agent named and keeps the rest of the view on screen", () => {
    const base = {
      version: 1,
      stokes: { field: { name: "p" }, map: "viridis", camera: { x: 1 }, looks: { iso: { field: "p", value: 0 } }, extras: { slices: [1], midSlice: true } },
    };
    const partial = { partial: true, stokes: { field: { name: "T" }, map: "inferno", looks: { streamlines: true }, extras: { stream: { seeds: "inlet", count: 200 } } } };
    const merged = mergeView(base, partial) as { version: number; stokes: Record<string, unknown> };
    expect(merged.version).toBe(1);
    expect(merged.stokes.field).toEqual({ name: "T" });
    expect(merged.stokes.map).toBe("inferno");
    expect(merged.stokes.camera).toEqual({ x: 1 });
    expect(merged.stokes.looks).toEqual({ iso: { field: "p", value: 0 }, streamlines: true });
    expect(merged.stokes.extras).toEqual({ slices: [1], midSlice: true, stream: { seeds: "inlet", count: 200 } });
  });

  it("works from nothing", () => {
    expect(mergeView(null, { stokes: { map: "turbo" } })).toEqual({ stokes: { map: "turbo", looks: {} } });
  });
});
