import { describe, expect, it } from "vitest";
import { readRunRecord } from "./runApi";
import { readStability, STABILITY_WORDS, worthAsking } from "./runStabilityModel";

describe("whether a flow is stable", () => {
  it("is asked of a finished steady run only", () => {
    const run = (raw: object) => readRunRecord({ id: "r1", state: "done", ...raw });
    expect(worthAsking(run({}))).toBe(true);
    for (const raw of [{ state: "done_unconverged" }, { state: "running" }, { transient: true }, { kind: "mesh" }]) expect(worthAsking(run(raw))).toBe(false);
    expect(worthAsking(null)).toBe(false);
  });

  it("reads the reply, and whether the check can be started", () => {
    const next = { command: "run.start", params: { start_from: "r1", push: true } };
    expect(readStability({ run: "r1", check: "", state: "unchecked", message: "Not checked", next })?.checkable).toBe(true);
    const left = readStability({ run: "r1", check: "r2", state: "left", message: "It did not come back", next: null });
    expect(left).toEqual({ run: "r1", check: "r2", state: "left", message: "It did not come back", checkable: false });
    expect(STABILITY_WORDS.left).toContain("Not stable");
    expect(readStability({ run: "r1", state: "other" })).toBeNull();
    expect(readStability(null)).toBeNull();
  });
});
