import { describe, expect, it } from "vitest";
import { applyEvent, optionText, primaryAction, progressText, sizeText, toolSummary, type ChatLine, type LocalModel } from "./assistantModel";

const model = (over: Partial<LocalModel> = {}): LocalModel => ({
  id: "qwen3.5-9b",
  label: "Qwen 3.5 9B (recommended)",
  summary: "",
  size: 5_680_522_464,
  vram: 7.5,
  params: "9B dense",
  licence: "Apache-2.0",
  installed: false,
  fits: true,
  recommended: true,
  ...over,
});

describe("the drop-down", () => {
  it("shows the size until the model is here, and what a model that does not fit needs", () => {
    expect(sizeText(5_680_522_464)).toBe("5.7 GB");
    expect(optionText(model(), 20)).toBe("Qwen 3.5 9B (recommended) (5.7 GB)");
    expect(optionText(model({ installed: true }), 20)).toContain("downloaded");
    expect(optionText(model({ fits: false, vram: 22.5 }), 20)).toContain("needs ~22.5 GB GPU");
  });

  it("offers download, then start, then stop", () => {
    expect(primaryAction(model(), "idle", false, null)).toBe("download");
    expect(primaryAction(model({ installed: true }), "idle", false, null)).toBe("download");
    expect(primaryAction(model({ installed: true }), "idle", true, null)).toBe("start");
    expect(primaryAction(model({ installed: true }), "ready", true, "qwen3.5-9b")).toBe("stop");
    expect(primaryAction(model(), "download", true, null)).toBe("busy");
  });

  it("says which download is running", () => {
    expect(progressText({ model: "m", stage: "runtime", done: 50, total: 100 })).toContain("runtime (llama.cpp, once): 50%");
    expect(progressText(null)).toBe("");
  });
});

describe("the chat", () => {
  it("shows each tool call and marks it when its result comes back", () => {
    let lines: ChatLine[] = [];
    lines = applyEvent(lines, "assistant.asked", { question: "mesh it" });
    lines = applyEvent(lines, "assistant.tool_call", { id: "1", tool: "stokes_run", arguments: { command: "mesh.generate" } });
    expect(lines[1]).toMatchObject({ kind: "tool", summary: "mesh.generate", ok: null });
    lines = applyEvent(lines, "assistant.tool_result", { id: "1", error: false, text: "{}" });
    expect(lines[1]).toMatchObject({ ok: true });
    lines = applyEvent(lines, "assistant.message", { text: "Meshed: 120k cells." });
    lines = applyEvent(lines, "assistant.done", { stopped: false, tokens_per_second: 95.2, tool_calls: 1, seconds: 4 });
    expect(lines.map((l) => l.kind)).toEqual(["user", "tool", "assistant", "note"]);
    expect((lines[3] as { text: string }).text).toContain("95.2 tokens/s");
  });

  it("ignores events that are not the chat's and names searches", () => {
    const lines: ChatLine[] = [];
    expect(applyEvent(lines, "assistant.download_progress", {})).toBe(lines);
    expect(toolSummary("stokes_search", { query: "mesh" })).toBe('search "mesh"');
  });

  it("notes the harness's corrections and what it repaired", () => {
    let lines: ChatLine[] = [];
    lines = applyEvent(lines, "assistant.tool_call", { id: "1", tool: "stokes_run", arguments: { command: "tag.create" }, repaired: ["wrapped members in a list"] });
    expect((lines[0] as { detail: string }).detail).toContain("fixed: wrapped members in a list");
    lines = applyEvent(lines, "assistant.correction", { text: "Before you answer: these commands failed" });
    expect(lines[1]).toEqual({ kind: "note", text: "Checked: asked it to fix or report a failed step" });
  });
});
