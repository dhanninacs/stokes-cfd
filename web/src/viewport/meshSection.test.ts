/** When the volume mesh is cut again: a move of the plane, and a new mesh under the same plane. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { StokesClient } from "../api/client";
import type { NodeSummary } from "../api/types";
import { useStore } from "../state/store";
import { MeshSectionController } from "./meshSection";

// The store publishes a debugging hook on `window` as it loads; the tests run in Node.
vi.hoisted(() => {
  (globalThis as { window?: unknown }).window ??= globalThis;
});

function node(id: string, type: string, path: string, params: Record<string, unknown>, children: NodeSummary[]): NodeSummary {
  return { id, type, name: id, status: "ok", path, params: params as NodeSummary["params"], children_count: children.length, children };
}

function treeWith(job: string, state: string): NodeSummary {
  const result = node("n_res", "mesh_result", "/mesh/results/structured", { job, state }, []);
  return node("root", "root", "/", {}, [node("mesh", "group", "/mesh", {}, [node("results", "group", "/mesh/results", {}, [result])])]);
}

describe("the mesh section's requests", () => {
  const before = useStore.getState();
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    useStore.setState(before, true);
  });

  it("asks again when a mesh finishes under a section that is already on", async () => {
    const call = vi.fn().mockRejectedValueOnce(new Error("mesh.not_built")).mockResolvedValue({ state: "failed" });
    useStore.setState({ stage: "Mesh", tree: treeWith("j_1", "running"), section: { axis: "z", offset: 0.1 } as never });
    const controller = new MeshSectionController({ call } as unknown as StokesClient, { setMeshCut: vi.fn() });
    await vi.advanceTimersByTimeAsync(300);
    expect(call).toHaveBeenCalledTimes(1);

    useStore.setState({ tree: treeWith("j_1", "running") });
    await vi.advanceTimersByTimeAsync(300);
    expect(call).toHaveBeenCalledTimes(1);

    useStore.setState({ tree: treeWith("j_1", "done") });
    await vi.advanceTimersByTimeAsync(300);
    expect(call).toHaveBeenCalledTimes(2);
    expect(call).toHaveBeenLastCalledWith("mesh.section", { axis: "z", offset: 0.1 });
    controller.dispose();
  });
});
