import { describe, expect, it } from "vitest";
import { MARGIN, placeLegend } from "./legendPlacement";

const WIN = { w: 1600, h: 960 };
const SIZE = { w: 120, h: 220 };

describe("placeLegend", () => {
  it("keeps a free spot where it was dropped", () => {
    expect(placeLegend(400, 300, SIZE, WIN)).toEqual({ x: 400, y: 300 });
  });

  it("keeps the legend inside the window", () => {
    expect(placeLegend(-50, -20, SIZE, WIN, false)).toEqual({ x: MARGIN, y: MARGIN });
    expect(placeLegend(5000, 5000, SIZE, WIN, false)).toEqual({ x: 1600 - 120 - MARGIN, y: 960 - 220 - MARGIN });
  });

  it("snaps flush to an edge it was dropped near", () => {
    expect(placeLegend(30, 300, SIZE, WIN)).toEqual({ x: MARGIN, y: 300 });
    expect(placeLegend(1450, 720, SIZE, WIN)).toEqual({ x: 1600 - 120 - MARGIN, y: 960 - 220 - MARGIN });
  });

  it("does not snap while dragging", () => {
    expect(placeLegend(30, 30, SIZE, WIN, false)).toEqual({ x: 30, y: 30 });
  });

  it("stays at the margin in a window smaller than the legend", () => {
    expect(placeLegend(100, 100, SIZE, { w: 100, h: 100 })).toEqual({ x: MARGIN, y: MARGIN });
  });
});
