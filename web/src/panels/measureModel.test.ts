import { describe, expect, it } from "vitest";
import { measuredRows, readMeasured } from "./measureModel";

const box = { volume: 2e-6, area: 1e-3, closed: true, displays: { volume: "2000 mm**3", area: "1000 mm**2", centroid: "10, 5, 5 mm" } };

describe("the measured facts", () => {
  it("shows a body's volume, area and centroid in the server's units", () => {
    expect(measuredRows(readMeasured(box)!).map((r) => [r.label, r.text])).toEqual([
      ["Volume", "2000 mm³"],
      ["Area", "1000 mm²"],
      ["Centroid", "10, 5, 5 mm"],
    ]);
  });

  it("gives no volume for an open surface", () => {
    const rows = measuredRows(readMeasured({ ...box, closed: false })!);
    expect(rows[0]).toMatchObject({ label: "Volume", text: "open surface", warn: true });
  });

  it("shows one face's normal, and a total for several faces", () => {
    const face = { faces: 1, volume: null, closed: null, flat: true, normal: [0, -0.00001, 1], displays: { area: "100 mm**2", centroid: "0, 0, 1 mm" } };
    expect(measuredRows(readMeasured(face)!).map((r) => [r.label, r.text])).toEqual([
      ["Area", "100 mm²"],
      ["Centroid", "0, 0, 1 mm"],
      ["Normal", "0, 0, 1"],
    ]);
    const two = { ...face, faces: 2, normal: null, flat: null };
    expect(measuredRows(readMeasured(two)!)[0].label).toBe("Total area");
  });

  it("reads nothing from an answer that is not one", () => {
    expect(readMeasured(null)).toBeNull();
    expect(readMeasured({ volume: 1 })).toBeNull();
  });
});
