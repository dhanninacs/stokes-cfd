import { describe, expect, it } from "vitest";
import { smoothNormals } from "./smoothNormals";

describe("smoothNormals", () => {
  // A flat square in z = 0 with one more vertex a hair off its edge, joined by a sliver standing upright.
  const positions = new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0.5, 0, 1e-7]);

  it("lets a sliver change nothing, whatever way it faces", () => {
    const normals = smoothNormals(positions, new Uint32Array([0, 1, 2, 0, 2, 3, 0, 1, 4]));
    for (let v = 0; v < 4; v++) expect(Math.abs(normals[v * 3 + 2]!)).toBeGreaterThan(0.9999);
  });

  it("does not cancel out when neighbours are wound the other way", () => {
    const normals = smoothNormals(positions, new Uint32Array([0, 1, 2, 0, 3, 2]));
    expect(Math.abs(normals[2]!)).toBeCloseTo(1, 6);
  });

  it("gives a unit normal to a vertex no triangle uses", () => {
    expect(Array.from(smoothNormals(positions, new Uint32Array([0, 1, 2])).subarray(12, 15))).toEqual([0, 0, 1]);
  });
});
