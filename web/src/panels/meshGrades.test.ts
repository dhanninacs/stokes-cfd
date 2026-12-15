import { describe, expect, it } from "vitest";
import { adviceOf, gradeTip, metricText, readGrades, withGrades } from "./meshGrades";
import type { QualityRow } from "./meshPanelModel";

const reply = {
  result: "n_1",
  grades: {
    overall: "poor",
    metrics: [
      { key: "non_ortho", label: "Non-orthogonality", value: 54.23, average: 8.11, unit: "deg", good: 60, limit: 70, grade: "good", fix: "", advice: "" },
      { key: "skewness", label: "Skewness", value: 9, average: null, unit: "", good: 2, limit: 4, grade: "poor", fix: "smaller cells", advice: "Use smaller cells." },
      { key: "aspect_ratio", label: "Aspect ratio", value: null, average: null, unit: "", good: 100, limit: 1000, grade: "unknown", fix: "", advice: "" },
    ],
  },
};
const row = (key: QualityRow["key"]): QualityRow => ({ key, label: key, value: 1, valueText: "54.2 deg", limit: 70, limitText: "limit 70", verdict: "pass", verdictText: "within limit" });

describe("the mesh's grades", () => {
  const grades = readGrades(reply);

  it("reads the server's words and numbers", () => {
    expect(grades?.overall).toBe("poor");
    expect(metricText(grades!.metrics[0])).toBe("54.2°, average 8.11°");
    expect(metricText(grades!.metrics[2])).toBe("not measured");
    expect(gradeTip(grades!.metrics[1])).toBe("Good up to 2, acceptable up to 4. Use smaller cells.");
  });

  it("says what to do about a poor one only", () => {
    expect(adviceOf(grades)).toEqual([{ text: "Skewness: smaller cells", advice: "Use smaller cells." }]);
    expect(adviceOf(null)).toEqual([]);
  });

  it("puts the word and the average on the panel's own rows, and leaves the others alone", () => {
    const rows = withGrades([row("maxNonOrtho"), row("maxSkewness"), row("maxAspectRatio"), row("failedChecks")], grades);
    expect(rows.map((r) => [r.verdict, r.verdictText])).toEqual([
      ["pass", "good"],
      ["warn", "poor"],
      ["pass", "within limit"],
      ["pass", "within limit"],
    ]);
    expect(rows[0].valueText).toBe("54.2° (avg 8.11)");
    expect(rows[0].limitText).toBe("≤ 70°");
  });

  it("is nothing from a server that does not grade", () => {
    expect(readGrades({ ok: true, result: "n_1" })).toBeNull();
    expect(withGrades([row("maxSkewness")], null)[0].verdictText).toBe("within limit");
  });
});
