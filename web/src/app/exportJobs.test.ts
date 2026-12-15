import { describe, expect, it, vi } from "vitest";

vi.mock("../state/store", () => ({ useStore: { getState: () => ({ pushToast, log: vi.fn(), execute: vi.fn() }) } }));
const pushToast = vi.fn();

import { applyExportEvent, exportText, noteExportStarted, readExportEvent, useExportJob } from "./exportJobs";

const progress = { export: "x_1", label: "Mesh", stage: "fetch", fraction: 0.62 };

describe("the export events", () => {
  it("move the line and end it", () => {
    applyExportEvent(readExportEvent("export.progress", progress, 5)!);
    expect(exportText(useExportJob.getState().job!)).toBe("Export: Mesh, copying 62 %");
    applyExportEvent(readExportEvent("export.done", { ...progress, path: "/a/mesh", bytes: 2_000_000 }, 6)!);
    expect(useExportJob.getState().job).toBeNull();
    expect(pushToast).toHaveBeenCalledWith("ok", "Exported /a/mesh (2 MB)");
  });

  it("a reply read after the export ended does not bring the line back", () => {
    noteExportStarted({ export: "x_1", label: "Mesh", state: "running" });
    expect(useExportJob.getState().job).toBeNull();
    noteExportStarted({ export: "x_2", label: "Mesh", state: "running" });
    expect(useExportJob.getState().job?.id).toBe("x_2");
  });

  it("leaves other events alone", () => {
    expect(readExportEvent("mesh.progress", progress, 1)).toBeNull();
    expect(readExportEvent("export.progress", {}, 1)).toBeNull();
  });
});
