import { describe, expect, it } from "vitest";
import { countText, doneText, limitsOf, parseSize, readDetails, rowsOf, startSize, within } from "./smallDetailsModel";

const reply = {
  part: "n_1",
  running: false,
  suggested_size: 0.005,
  kinds: {
    holes: { count: 3, smallest: 0.002, size_is: "the largest diameter", unit: "m", removable: true, list: [{ size: 0.002, faces: [4] }, { size: 0.004, faces: [5, 6], boundary: "inlet" }, { size: 0.03, faces: [7] }] },
    short_edges: { count: 40, smallest: 0.004, unit: "m", removable: true, list: [] },
    knife_edges: { count: 1, smallest: 5.71, unit: "deg", removable: false, list: [{ size: 5.71, faces: [1, 2] }] },
    odd: { count: 1 },
  },
};

describe("the small details of a body", () => {
  const details = readDetails(reply)!;
  const holes = details.kinds[0]!;

  it("shows the kinds near a cell's size and the sharp places", () => {
    expect(details.kinds.map((k) => k.kind)).toEqual(["holes", "short_edges", "knife_edges"]);
    expect(rowsOf(details).map((k) => k.kind)).toEqual(["holes", "knife_edges"]);
    expect(startSize(details, "short_edges")).toBeCloseTo(0.0005);
    expect(startSize(details, "voids")).toBe(0);
    expect([countText(holes), countText(details.kinds[2]!)]).toEqual(["3, from 2 mm", "1, from 5.7°"]);
  });

  it("leaves out what is larger and what holds a boundary", () => {
    expect(within(holes, 0.005).map((d) => d.faces)).toEqual([[4]]);
    expect(within(holes, 0.03)).toHaveLength(2);
  });

  it("reads a size as millimetres unless told, and an empty box as none", () => {
    expect([parseSize("2"), parseSize("0,5 cm"), parseSize(""), parseSize("two")]).toEqual([0.002, 0.005, 0, null]);
    expect(limitsOf({ holes: 0.002, fillets: 0 })).toEqual({ holes: "0.002 [m]" });
  });

  it("says what went and what would not", () => {
    expect(doneText({ report: { removed: { holes: 2, fillets: 4 }, left_count: 0 } })).toBe("6 removed");
    expect(doneText({ report: { removed: {}, left_count: 1 } })).toBe("0 removed, 1 could not be");
    expect(readDetails({ kinds: {} })).toBeNull();
  });
});
