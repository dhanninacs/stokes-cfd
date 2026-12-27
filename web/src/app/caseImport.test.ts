import { describe, expect, it } from "vitest";
import { caseImportOutcome } from "./caseImport";

describe("caseImportOutcome", () => {
  it("names the case it imported, by either kind of path", () => {
    expect(caseImportOutcome({ status: "ready" }, "D:\\runs\\cavity\\")).toEqual({ ok: true, text: "Imported cavity" });
    expect(caseImportOutcome({ status: "unverified" }, "/srv/cases/pitzDaily").text).toBe("Imported pitzDaily");
  });
  it("says a refused case was not imported, why and where", () => {
    const out = caseImportOutcome({ status: "refused", refusals: [{ file: "system/controlDict", line: 12, why: "codeStream is not allowed" }] }, "/x/jet");
    expect(out).toEqual({ ok: false, text: "jet was not imported: codeStream is not allowed (system/controlDict, line 12)" });
  });
  it("says the case takes the place of a set-up that was there", () => {
    expect(caseImportOutcome({ status: "ready" }, "/x/jet", true).text).toBe("Imported jet. The steps now show the case; undo to go back to your own set-up");
  });
  it("still counts a case whose Allrun is not understood as imported", () => {
    expect(caseImportOutcome({ status: "needs_recipe" }, "/x/jet").ok).toBe(true);
  });
});
