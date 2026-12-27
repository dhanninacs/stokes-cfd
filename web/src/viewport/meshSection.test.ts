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

  it("asks for the cells' types after the plain cut, but not for several regions until told", async () => {
    const array = (a: ArrayBufferView): string => btoa(String.fromCharCode(...new Uint8Array(a.buffer)));
    const plain = {
      state: "ready", axis: "z", offset: 0.1, cells: 1, names: [], kinds: [],
      positions: array(new Float32Array(9)), triangles: array(new Uint32Array([0, 1, 2])), edges: array(new Uint32Array([0, 1])), regions: array(new Uint8Array(1)),
    };
    const typed = { ...plain, shapes: array(new Uint8Array([4])), layers: array(new Uint8Array(1)), sizes: array(new Float32Array([1])), counts: { hexahedron: 7 } };
    let names: string[] = [];
    const call = vi.fn((_: string, p: { by_type?: boolean }) => Promise.resolve({ ...(p.by_type ? typed : plain), names }));
    const setMeshCut = vi.fn();
    useStore.setState({ stage: "Mesh", tree: treeWith("j_1", "done"), section: { axis: "z", offset: 0.1 } as never, cellColours: null });
    const controller = new MeshSectionController({ call } as unknown as StokesClient, { setMeshCut });
    await vi.advanceTimersByTimeAsync(300);
    expect(call.mock.calls.map((c) => c[1].by_type === true)).toEqual([false, true]);
    expect(setMeshCut).toHaveBeenCalledTimes(2);
    expect(useStore.getState().cellCounts).toEqual({ hexahedron: 7 });

    names = ["water", "plate"];
    useStore.setState({ tree: treeWith("j_2", "done") });
    await vi.advanceTimersByTimeAsync(300);
    expect(call).toHaveBeenCalledTimes(3);
    expect(useStore.getState().cellCounts).toBeNull();
    useStore.getState().setCellColours("type");
    await vi.advanceTimersByTimeAsync(300);
    expect(call.mock.lastCall![1].by_type).toBe(true);
    controller.dispose();
  });
});
