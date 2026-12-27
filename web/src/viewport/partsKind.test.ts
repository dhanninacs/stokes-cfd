import { describe, expect, it } from "vitest";
import { asBodies } from "./geometry";

describe("a part read from triangles", () => {
  it("is drawn as a body, not as a patch of the computed mesh", () => {
    const groups = [{ kind: "mesh", name: "water" }, { kind: "solid", name: "plate" }];
    expect(asBodies(groups)).toEqual([{ kind: "solid", name: "water" }, { kind: "solid", name: "plate" }]);
    expect(groups[0].kind).toBe("mesh");
  });
});
