import { describe, expect, it } from "vitest";
import { defaultFolder, exportRequest, formProblem, initialForm, parentOf, targetName, type ExportContext } from "./exportDataModel";

const ctx: ExportContext = {
  project: "duct",
  path: "C:\\work\\duct.stokes",
  parts: ["n_1", "n_2"],
  selectedParts: [],
  sources: [{ value: "setup", label: "Set-up now" }, { value: "run:r_1", label: "Run 1" }],
  run: "r_1",
};

describe("the export request", () => {
  it("goes to the project's exports folder, by a relative path, unless another is chosen", () => {
    const form = initialForm("case", ctx);
    expect(form.folder).toBe("C:\\work\\duct.stokes\\exports");
    expect(exportRequest("case", form, ctx)).toEqual({ command: "case.export", params: { path: "exports/duct_case" }, background: true });
    const other = { ...form, folder: "D:\\out\\", zip: true };
    expect(exportRequest("case", other, ctx).params).toEqual({ path: "duct_case.zip", folder: "D:\\out" });
    expect(exportRequest("case", { ...form, folder: "D:\\" }, ctx).params.folder).toBe("D:\\");
  });

  it("names a run and its times, or an imported case", () => {
    const form = initialForm("case", ctx);
    expect(exportRequest("case", { ...form, source: "run:r_1", times: "all" }, ctx).params).toMatchObject({ run: "r_1", times: "all" });
    const imported = exportRequest("case", { ...form, source: "case:n_9", times: "all" }, ctx).params;
    expect(imported).toMatchObject({ case: "n_9" });
    expect(imported).not.toHaveProperty("times");
  });

  it("exports every part, or only the selected ones", () => {
    expect(exportRequest("step", initialForm("step", ctx), ctx)).toEqual({ command: "geometry.export_step", params: { path: "exports/duct.step", parts: ["n_1", "n_2"] }, background: false });
    const some = { ...ctx, selectedParts: ["n_2"] };
    const form = initialForm("stl", some);
    expect(form.selectedOnly).toBe(true);
    expect(exportRequest("stl", form, some).params.parts).toEqual(["n_2"]);
    expect(exportRequest("stl", { ...form, selectedOnly: false }, some).params.parts).toEqual(["n_1", "n_2"]);
  });

  it("asks for the formats and tables ticked", () => {
    expect(exportRequest("mesh", { ...initialForm("mesh", ctx), stl: true }, ctx).params.formats).toEqual(["polymesh", "stl"]);
    const others = { ...initialForm("mesh", ctx), polymesh: false, su2: true, cgns: true };
    expect(exportRequest("mesh", others, ctx).params.formats).toEqual(["cgns", "su2"]);
    expect(exportRequest("results", { ...initialForm("results", ctx), times: "latest" }, ctx).params).toMatchObject({ run: "r_1", tables: true, points: false, fields: "latest" });
  });

  it("saves a copy beside the project, under its new name", () => {
    expect(defaultFolder("copy", ctx)).toBe("C:\\work");
    const form = { ...initialForm("copy", ctx), name: "duct rev 2" };
    expect(exportRequest("copy", form, ctx)).toEqual({ command: "project.save_copy", params: { name: "duct_rev_2", path: "C:\\work\\duct_rev_2.stokes" }, background: false });
  });
});

describe("the form's problems", () => {
  it("refuses a name that is a path, and nothing to export", () => {
    const form = initialForm("mesh", ctx);
    expect(formProblem("mesh", form)).toBeNull();
    for (const name of ["", "a/b", "a\\b", "..", "a:b", "end."]) expect(formProblem("mesh", { ...form, name })).not.toBeNull();
    expect(formProblem("mesh", { ...form, polymesh: false })).toBe("Choose at least one format.");
    expect(formProblem("results", { ...form, tables: false })).toBe("Choose what to export.");
    expect(formProblem("copy", { ...form, name: "2nd" })).not.toBeNull();
  });

  it("adds a suffix once", () => {
    const form = initialForm("case", ctx);
    expect(targetName("case", { ...form, name: "a.zip", zip: true })).toBe("a.zip");
    expect(targetName("case", { ...form, name: "a.zip" })).toBe("a");
    expect(targetName("step", { ...form, name: "a.STP" })).toBe("a.STP");
  });

  it("finds the folder a path lies in", () => {
    expect(parentOf("/srv/cfd/duct.stokes")).toBe("/srv/cfd");
    expect(parentOf("C:\\duct.stokes")).toBe("C:\\");
    expect(parentOf("/duct.stokes")).toBe("/");
  });
});
