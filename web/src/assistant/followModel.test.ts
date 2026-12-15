import { describe, expect, it } from "vitest";
import { drawerForCommand, stepForCommand } from "./followModel";
import { clampWidth, DOCK_MAX, DOCK_MIN } from "./dockStore";

describe("following the assistant", () => {
  it("shows the step of what the agent is doing", () => {
    expect(stepForCommand("geometry.faces")).toBe("geometry");
    expect(stepForCommand("tag.create")).toBe("geometry");
    expect(stepForCommand("material.add_from_library")).toBe("fluid");
    expect(stepForCommand("region.create")).toBe("fluid");
    expect(stepForCommand("boundary.assign")).toBe("boundaries");
    expect(stepForCommand("mesh.generate")).toBe("mesh");
    expect(stepForCommand("run.start")).toBe("run");
    expect(stepForCommand("run.status")).toBe("run");
    expect(stepForCommand("run.streamlines")).toBe("results");
    expect(stepForCommand("results.surface_integrals")).toBe("results");
    expect(stepForCommand("view.show")).toBe("results");
    expect(stepForCommand("shape.optimise")).toBe("optimise");
  });

  it("leaves the view alone for reads of the whole case", () => {
    expect(stepForCommand("project.digest")).toBeNull();
    expect(stepForCommand("parameter.define")).toBeNull();
    expect(stepForCommand("view.list")).toBeNull();
  });

  it("brings forward the residuals for a run and the log for a mesh", () => {
    expect(drawerForCommand("run.start")).toBe("residuals");
    expect(drawerForCommand("mesh.generate")).toBe("log");
    expect(drawerForCommand("boundary.assign")).toBeNull();
  });

  it("keeps the dock's width sensible", () => {
    expect(clampWidth(10)).toBe(DOCK_MIN);
    expect(clampWidth(5000)).toBe(DOCK_MAX);
  });
});
