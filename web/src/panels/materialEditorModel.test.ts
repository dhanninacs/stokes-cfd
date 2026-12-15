import { describe, expect, it } from "vitest";
import type { NodeSummary } from "../api/types";
import { RANGE, draftOf, methodCall, paramLabel, parseNumbers, parseTable, sweepsOf, type MaterialMethod } from "./materialEditorModel";

const UNIT: Record<string, string> = { density: "kg/m**3", dynamic_viscosity: "mPa*s", temperature: "degC" };
const SI: Record<string, string> = { density: "kg/m**3", dynamic_viscosity: "Pa*s", temperature: "K" };
const unitOf = (d: string) => UNIT[d] ?? "";
const siOf = (d: string) => SI[d] ?? "";

function method(id: string, params: MaterialMethod["params"], more: Partial<MaterialMethod> = {}): MaterialMethod {
  return { id, label: id, property: "viscosity", params, independent: "T", pressure_dependent: false, needs_molar_mass: false, note: "", available: true, ...more };
}
const CONSTANT = method("constant", [{ name: "value", kind: "quantity", dimension: "dynamic_viscosity", required: true, doc: "" }]);
const POLYNOMIAL = method("polynomial", [{ name: "coefficients", kind: "array", dimension: null, required: true, doc: "" }]);
const TABLE = method("piecewise_linear", [
  { name: "table_temperatures", kind: "array", dimension: "temperature", required: true, doc: "" },
  { name: "table_values", kind: "array", dimension: "dynamic_viscosity", required: true, doc: "" },
]);

function node(params: Record<string, unknown>, displays: Record<string, string> = {}): NodeSummary {
  return { id: "n", type: "property", name: "viscosity", status: "ok", params: params as NodeSummary["params"], displays, path: "/p", children_count: 0 };
}
const q = (value: number, expr?: string) => ({ value, unit: "Pa*s", expr: expr ?? null });

describe("parseTable", () => {
  it("reads what a spreadsheet copies, its heading left out", () => {
    expect(parseTable("T\tmu\r\n20\t1.002\r\n40\t0.653\r\n")).toEqual({ rows: [[20, 1.002], [40, 0.653]], skipped: 0 });
  });
  it("reads decimal commas in tabbed and semicolon cells", () => {
    expect(parseTable("20,5\t1,002\n40\t0,653").rows).toEqual([[20.5, 1.002], [40, 0.653]]);
    expect(parseTable("20,5;1,002\n40;0,653").rows).toEqual([[20.5, 1.002], [40, 0.653]]);
  });
  it("reads commas and spaces as separators too", () => {
    expect(parseTable("20,1.002\n40,0.653").rows).toEqual([[20, 1.002], [40, 0.653]]);
    expect(parseTable("20 1.0e-3\n40   6.5e-4").rows).toEqual([[20, 1e-3], [40, 6.5e-4]]);
  });
  it("counts the lines it leaves out", () => {
    expect(parseTable("20\t1\nn/a\t2\n40\t")).toEqual({ rows: [[20, 1]], skipped: 2 });
    expect(parseTable("")).toEqual({ rows: [], skipped: 0 });
  });
});

describe("parseNumbers", () => {
  it("takes any separator and refuses words", () => {
    expect(parseNumbers("1, 2;3 4e-5")).toEqual([1, 2, 3, 4e-5]);
    expect(parseNumbers("1, two")).toBeNull();
    expect(parseNumbers("")).toEqual([]);
  });
});

describe("a draft", () => {
  it("shows the stored value in its display unit and sends it back in that unit", () => {
    const draft = draftOf(node({ method: "constant", value: q(8.5e-4) }, { value: "0.85 mPa*s" }), CONSTANT, unitOf, siOf);
    expect(draft.texts.value).toBe("0.85");
    expect(methodCall(draft, CONSTANT)).toEqual({
      params: { property: "viscosity", method: "constant", params: { value: "0.85 [mPa*s]" }, valid_min: 0, valid_max: 0 },
    });
  });
  it("keeps an expression and a typed unit as they are", () => {
    const draft = draftOf(node({ method: "constant", value: q(1e-3, "mu0 * 2") }, { value: "1 mPa*s" }), CONSTANT, unitOf, siOf);
    expect(draft.texts.value).toBe("mu0 * 2");
    const typed = methodCall({ ...draft, texts: { ...draft.texts, value: "3 cP" } }, CONSTANT);
    expect(typed).toMatchObject({ params: { params: { value: "3 cP" } } });
  });
  it("leaves another method's empty parameters empty and asks for them by name", () => {
    const draft = draftOf(node({ method: "polynomial", value: q(0), coefficients: [1, 2] }, { value: "0 mPa*s" }), CONSTANT, unitOf, siOf);
    expect(draft.texts.value).toBe("");
    expect(methodCall(draft, CONSTANT)).toEqual({ error: "Enter value.", param: "value" });
  });
  it("round-trips coefficients without losing digits", () => {
    const c = [-1.23456789012e-5, 4.2];
    const draft = draftOf(node({ method: "polynomial", coefficients: c }), POLYNOMIAL, unitOf, siOf);
    expect(methodCall(draft, POLYNOMIAL)).toMatchObject({ params: { params: { coefficients: c } } });
  });
  it("sends a table with the units it was typed in", () => {
    const draft = draftOf(node({ method: "constant" }), TABLE, unitOf, siOf);
    expect(methodCall(draft, TABLE)).toMatchObject({ param: "table_values" });
    const filled = { ...draft, table: [["20", "1.0"], ["40", "0,65"], ["", ""]] as [string, string][], tableUnits: ["degC", "mPa*s"] as [string, string] };
    expect(methodCall(filled, TABLE)).toMatchObject({
      params: { params: { table_temperatures: [20, 40], table_values: [1, 0.65] }, units: { table_temperatures: "degC", table_values: "mPa*s" } },
    });
  });
  it("has the validity range on every method", () => {
    expect(RANGE.map((p) => p.name)).toEqual(["valid_min", "valid_max"]);
  });
});

describe("words and sweeps", () => {
  it("calls mu0 what it is in each law", () => {
    expect(paramLabel("value", "constant")).toBe("Value");
    expect(paramLabel("value", "carreau")).toBe("Viscosity at rest");
    expect(paramLabel("critical_pressure", "peng_robinson")).toBe("Critical pressure");
  });
  it("plots a law along what it depends on", () => {
    expect(sweepsOf(CONSTANT)).toEqual(["temperature"]);
    expect(sweepsOf(method("ideal_gas", [], { pressure_dependent: true }))).toEqual(["temperature", "pressure"]);
    expect(sweepsOf(method("carreau", [], { independent: "strain_rate" }))).toEqual(["strain_rate"]);
  });
});

describe("the validity range", () => {
  it("stays with the method it was given for", () => {
    const held = node({ method: "constant", value: q(1e-3), valid_min: { value: 275, unit: "K" } }, { value: "1 mPa*s", valid_min: "1.85 degC" });
    expect(draftOf(held, CONSTANT, unitOf, siOf).texts.valid_min).toBe("1.85");
    expect(draftOf(held, POLYNOMIAL, unitOf, siOf).texts.valid_min).toBe("");
  });
});
