import { describe, expect, it } from "vitest";
import { outlineOf, readRefinements, shapeRefusal } from "./refineModel";

describe("the refinement regions' rows and outlines", () => {
  it("outlines a box by its twelve edges", () => {
    const lines = outlineOf({ shape: "box", min: [0, 0, 0], max: [1, 2, 3] });
    expect(lines.length).toBe(12 * 6);
    let total = 0;
    for (let i = 0; i < lines.length; i += 6) total += Math.hypot(lines[i + 3]! - lines[i]!, lines[i + 4]! - lines[i + 1]!, lines[i + 5]! - lines[i + 2]!);
    expect(total).toBeCloseTo(4 * (1 + 2 + 3));
  });

  it("keeps a cylinder's and a sphere's lines at their radius", () => {
    const rod = outlineOf({ shape: "cylinder", point1: [0, 5, 5], point2: [4, 5, 5], radius: 2 });
    for (let i = 0; i < rod.length; i += 3) {
      expect(Math.hypot(rod[i + 1]! - 5, rod[i + 2]! - 5)).toBeCloseTo(2);
      expect([0, 4]).toContain(rod[i]);
    }
    const ball = outlineOf({ shape: "sphere", centre: [1, 1, 1], radius: 3 });
    for (let i = 0; i < ball.length; i += 3) expect(Math.hypot(ball[i]! - 1, ball[i + 1]! - 1, ball[i + 2]! - 1)).toBeCloseTo(3);
  });

  it("outlines a wake by its pieces", () => {
    const piece = { shape: "box", min: [0, 0, 0], max: [1, 1, 1] };
    expect(outlineOf({ shape: "wake", pieces: [piece, piece, { shape: "wake", pieces: [piece] }] }).length).toBe(2 * 12 * 6);
    expect(outlineOf({ shape: "wake" })).toEqual([]);
  });

  it("draws nothing for a near-face region or a shape with no numbers", () => {
    expect(outlineOf({ shape: "near", distance: 1 })).toEqual([]);
    expect(outlineOf({ shape: "box", min: [0, 0], max: null })).toEqual([]);
  });

  it("reads the list and leaves out what is not a region", () => {
    const rows = readRefinements({ refinements: [{ id: "n_1", name: "jet", shape: "sphere", centre: [0, 0, 0], radius: 1, cell_size: 0.001, achieved: 0.00125, uses: ["cell_size", "centre", "radius"] }, { id: "n_2", shape: "cone" }, 3] });
    expect(rows.map((r) => [r.name, r.achieved, r.uses.length])).toEqual([["jet", 0.00125, 3]]);
    expect(readRefinements(null)).toEqual([]);
  });

  it("says which mesher cannot make a shape", () => {
    expect(shapeRefusal("snappy", "box")).toBe("");
    expect(shapeRefusal("gmsh", "near")).toBe("");
    for (const shape of ["box", "sphere", "cylinder", "near", "wake"] as const) expect(shapeRefusal("filled", shape)).toBe("");
    expect(shapeRefusal("filled", "taper")).toContain("cannot make this one");
    expect(shapeRefusal("gmsh", "sphere")).toContain("near boundaries only");
    expect(shapeRefusal("blockmesh", "near")).toContain("one cell size");
  });
});
