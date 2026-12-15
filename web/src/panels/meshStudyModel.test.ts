import { describe, expect, it } from "vitest";
import { levelWord, newestStudy, readStudyResult, studyChart, studyFraction, studyValue } from "./meshStudyModel";

const level = (name: string, state: string, step = "", cells = 0) => ({ name, state, step, cells, expected_cells: 999, base_size: 0.001 });
const reply = {
  studies: [
    { id: "n_old", state: "done", levels: [] },
    { id: "n_new", state: "running", ratio: 1.5, levels: [level("coarse", "done", "", 4096), level("medium", "running", "solve", 13824), level("fine", "queued")] },
  ],
  running: "n_new",
};

describe("the mesh study as the page shows it", () => {
  it("takes the newest study and says what each mesh is doing", () => {
    const study = newestStudy(reply)!;
    expect(study.id).toBe("n_new");
    expect(study.levels.map(levelWord)).toEqual(["done", "solving", "waiting"]);
    expect(study.levels[2]).toMatchObject({ cells: 999, made: false });
    expect(studyFraction(study)).toBeCloseTo(4 / 9);
    expect(newestStudy({ studies: [] })).toBeNull();
  });

  it("reads a result and plots it with the value it tends to", () => {
    const result = readStudyResult({
      available: [{ key: "pressure_drop", label: "pressure drop" }],
      outputs: [{ key: "pressure_drop", label: "pressure drop", units: "Pa", cells: [1000, 8000, 64000], values: [8, 9.5, 9.875], extrapolated: 10, sentence: "It changes." }, { cells: [1, 2], values: [] }],
      cautions: ["The fine run stopped early."],
    })!;
    expect(result.outputs).toHaveLength(1);
    const chart = studyChart(result.outputs[0]!, 200, 100, 10);
    expect(chart.points.map((p) => Math.round(p.x))).toEqual([10, 100, 190]);
    expect(chart.points[0]!.y).toBeCloseTo(90);
    expect(chart.limitY).toBeCloseTo(10);
    expect(result.cautions).toEqual(["The fine run stopped early."]);
  });

  it("draws three equal values across the middle", () => {
    const chart = studyChart({ key: "f", label: "flow", units: "", cells: [1, 10, 100], values: [2, 2, 2], extrapolated: null, sentence: "" }, 100, 80, 5);
    expect(chart.points.map((p) => p.y)).toEqual([40, 40, 40]);
    expect(chart.limitY).toBeNull();
  });

  it("keeps four digits", () => {
    expect([studyValue(0.00263416), studyValue(1234.56)]).toEqual(["0.002634", "1235"]);
  });
});
