import { describe, expect, it } from "vitest";
import { checkLine, readGeometryCheck } from "./geometryCheckModel";

const clean = { name: "pipe", findings: [] };
const open = { name: "duct", findings: [{ code: "open_edges", severity: "error", count: 4, message: "4 open edges", suggestion: "Close the surface in CAD" }] };
const line = (...parts: unknown[]) => checkLine(readGeometryCheck({ parts })!);

describe("the geometry check", () => {
  it("says the bodies are fine, or how many are not", () => {
    expect(line(clean)).toBe("The body is closed and clean");
    expect(line(clean, clean)).toBe("All 2 bodies are closed and clean");
    expect(line(clean, open)).toBe("1 of 2 bodies need a look");
  });

  it("never calls a body it could not check clean", () => {
    const pending = { name: "x", checked: false, reason: "no mesh yet" };
    expect(line(pending)).toBe("Nothing to check yet");
    expect(line(clean, pending)).toBe("The body is closed and clean, 1 not checked");
  });

  it("reads the B-rep's findings beside the surface's, and an unknown severity as information", () => {
    const check = readGeometryCheck({ parts: [{ ...clean, brep: { findings: [{ severity: "warning", message: "a small face" }, { severity: "odd", message: "?" }] } }] })!;
    expect(check.bodies[0]!.findings.map((f) => f.severity)).toEqual(["warning", "info"]);
    expect(check.worst).toBe("warning");
  });

  it("does not call a body clean while its CAD faces are still being checked", () => {
    const running = { ...clean, brep: { checked: false, reason: "running" } };
    expect(readGeometryCheck({ parts: [running] })!.running).toBe(true);
    expect(line(running)).toBe("Surfaces are fine. Checking the CAD faces…");
    expect(readGeometryCheck({ parts: [{ ...clean, brep: { checked: false, reason: "no B-rep" } }] })!.running).toBe(false);
  });

  it("reads nothing from an answer that is not one", () => {
    expect(readGeometryCheck(null)).toBeNull();
    expect(readGeometryCheck({ parts: 3 })).toBeNull();
  });
});
