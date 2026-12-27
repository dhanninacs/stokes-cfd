import { describe, expect, it } from "vitest";
import { leftOutOf, recipeName, savedOf } from "./meshRecipeModel";

describe("mesh recipes", () => {
  it("reads the saved names and what was left out, whatever comes back", () => {
    expect(savedOf({ saved: ["fine", 3, "coarse"] })).toEqual(["fine", "coarse"]);
    expect(savedOf(null)).toEqual([]);
    expect(leftOutOf({ left_out: [] })).toBe("");
    expect(leftOutOf({ left_out: ["no boundary 'lid'"] })).toBe("Left out: no boundary 'lid'");
  });

  it("turns a typed name into one the server takes", () => {
    expect(recipeName("  Fine duct, 4 layers ")).toBe("Fine_duct_4_layers");
    expect(recipeName("../..")).toBe("");
  });
});
