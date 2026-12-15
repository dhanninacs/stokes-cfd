import { describe, expect, it } from "vitest";
import { addParams, base64Of, formOf, nameOfFile, readPreview, readSets, withColumn, type MeasuredTarget } from "./measuredModel";
import { barsCsv, csvCell, histogramCsv, residualCsv, scatterCsv } from "./plotCsv";

const TARGET: MeasuredTarget = { plot: "line", field: "U_mag", axis: "", units: "m/s" };
const PREVIEW = { columns: [{ name: "y", units: "cm" }, { name: "U", units: "" }, { name: "V", units: "km/h" }], rows: 4, first: [["0", "1", "2"]] };

describe("the import form", () => {
  it("takes a heading's unit, else the plot's own", () => {
    const form = formOf(readPreview(PREVIEW)!, TARGET, "PIV");
    expect(form).toMatchObject({ x: 1, y: 2, xUnits: "cm", yUnits: "m/s", plot: "line" });
    expect(withColumn(form, "y", 3, PREVIEW)).toMatchObject({ y: 3, yUnits: "km/h" });
    expect(withColumn(form, "x", 2, PREVIEW).xUnits).toBe("cm");
  });

  it("sends an empty unit as one, the axis of an xy plot only, and the table as it came", () => {
    const form = { ...formOf(PREVIEW, TARGET, " PIV "), yUnits: " " };
    expect(addParams(form, { text: "1,2" })).toMatchObject({ name: "PIV", y_units: "", text: "1,2", x_column: 1 });
    expect(addParams(form, { text: "1,2" })).not.toHaveProperty("axis");
    expect(addParams({ ...form, plot: "xy", axis: "radius" }, { data: "QQ==", source: "a.csv" })).toMatchObject({ axis: "radius", source: "a.csv" });
  });

  it("reads the server's answers and nothing else", () => {
    expect(readPreview({ columns: [{ name: "only" }], rows: 1 })).toBeNull();
    expect(readPreview(null)).toBeNull();
    const good = { id: "n_1", name: "a", x: [1], y: [2], fits: false, y_units: "Pa" };
    expect(readSets({ references: [good, { id: "n_2", x: [1], y: [] }, 7] })).toMatchObject([{ id: "n_1", fits: false, yUnits: "Pa" }]);
    expect(readSets(undefined)).toEqual([]);
  });

  it("encodes bytes of any length and names the points after the file", () => {
    const bytes = Uint8Array.from({ length: 70000 }, (_, i) => i % 256);
    expect(Buffer.from(base64Of(bytes), "base64").equals(Buffer.from(bytes))).toBe(true);
    expect(nameOfFile("run.07.csv")).toBe("run.07");
    expect(nameOfFile(".csv")).toBe("Measured");
  });
});

describe("the CSV of each plot", () => {
  it("names the units, keeps the numbers whole and leaves a gap empty", () => {
    expect(scatterCsv({ field: "p", units: "Pa", axis: "x", x_units: "m", series: [{ surface: "a,b", x: [1 / 3], y: [Number.NaN] }] })).toBe(`surface,x[m],p[Pa]\n"a,b",${1 / 3},\n`);
    expect(histogramCsv({ field: "p", units: "", edges: [0, 1, 2], area: [3, 4], fraction: [0.5, 0.5] })).toBe("p from,p to,area[m2],fraction\n0,1,3,0.5\n1,2,4,0.5\n");
    expect(residualCsv({ iterations: [1, 2], fields: [{ name: "p", values: [1e-3, Number.NaN] }] }, "iteration")).toBe("iteration,p\n1,0.001\n2,\n");
    expect(barsCsv([{ from: 0, to: 5, count: 7 }], "deg")).toBe("from[deg],to[deg],count\n0,5,7\n");
  });

  it("does not let a name run as a formula in a spreadsheet", () => {
    expect(csvCell("=1+1")).toBe("'=1+1");
    expect(csvCell(-3)).toBe("-3");
  });
});
