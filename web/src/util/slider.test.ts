import { describe, expect, it } from "vitest";
import { sliderFill } from "./slider";

const at = (value: number, min: number, max: number) => (sliderFill(value, min, max) as Record<string, string>)["--at"];

describe("sliderFill", () => {
  it("follows the centre of the thumb from one end to the other", () => {
    expect(at(0, 0, 10)).toBe("calc(0.00% + 7.00px)");
    expect(at(5, 0, 10)).toBe("calc(50.00% + 0.00px)");
    expect(at(10, 0, 10)).toBe("calc(100.00% + -7.00px)");
  });
  it("holds the ends for a value outside the range, no range, or no number", () => {
    expect(at(99, 0, 10)).toBe(at(10, 0, 10));
    expect(at(3, 3, 3)).toBe(at(0, 0, 10));
    expect(at(Number.NaN, 0, 10)).toBe(at(0, 0, 10));
  });
});
