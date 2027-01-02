import { describe, expect, it } from "vitest";
import { movedWord, readRounds, resumable, roundWord } from "./meshRoundsModel";

const level = (name: string, state: string, cells: number, value?: number, moved?: number, extra = {}) => ({
  name,
  state,
  step: "",
  cells,
  error: "",
  values: value === undefined ? {} : { heat: { label: "heat", units: "W", value: 1 }, pressure_drop: { label: "pressure drop", units: "Pa", value } },
  moved: moved === undefined ? {} : { pressure_drop: moved },
  ...extra,
});

describe("refining in rounds as the page shows it", () => {
  it("shows the first number watched, round by round", () => {
    const found = readRounds({
      id: "n_1",
      state: "done",
      watched: ["pressure_drop", "heat"],
      settled: true,
      verdict: "It has settled.",
      cautions: ["One stopped early."],
      next: [{ command: "mesh.adapt_use", params: {} }],
      levels: [level("round_0", "done", 1000, 17.9698), level("round_1", "done", 3000, 18.2, 0.01265), level("round_2", "left", 9000)],
    })!;
    expect(found.heading).toBe("pressure drop, Pa");
    expect(found.rounds.map((r) => r.name)).toEqual(["first", "round 1", "round 2"]);
    expect(found.rounds.map(roundWord)).toEqual(["17.97", "18.2", "not used"]);
    expect(found.rounds.map((r) => movedWord(r.moved))).toEqual(["", "1.3 %", ""]);
    expect(found).toMatchObject({ settled: true, usable: true, cautions: ["One stopped early."] });
    expect(resumable(found)).toBe(false);
  });

  it("says what the round under way is doing", () => {
    const found = readRounds({ id: "n_1", state: "running", watched: [], levels: [level("round_0", "running", 0, undefined, undefined, { step: "solve" })] })!;
    expect(found.rounds.map(roundWord)).toEqual(["solving"]);
    expect(found.usable).toBe(false);
  });

  it("is nothing before the first rounds, and nothing for what is not a reply", () => {
    expect(readRounds({ state: "none", next: [] })).toBeNull();
    expect(readRounds(null)).toBeNull();
    expect(movedWord(0)).toBe("0 %");
    expect(movedWord(0.00001)).toBe("< 0.01 %");
  });
});
