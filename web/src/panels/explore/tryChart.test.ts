import { describe, expect, it } from "vitest";
import { tryChart } from "./tryChart";

describe("the line of several values", () => {
  it("needs two finished points and draws them in the input's order", () => {
    expect(tryChart([1, 2], [3, NaN], 100, 50, 10)).toBeNull();
    const chart = tryChart([3, 1, 2], [30, 10, NaN], 100, 50, 10);
    expect(chart?.points.map((p) => [p.from, p.x, p.y])).toEqual([
      [1, 10, 40],
      [3, 90, 10],
    ]);
    expect(chart?.path).toBe("M10.0 40.0 L90.0 10.0");
  });
  it("puts equal answers across the middle", () => {
    expect(tryChart([1, 2], [5, 5], 100, 50, 10)?.points.map((p) => p.y)).toEqual([25, 25]);
  });
});
