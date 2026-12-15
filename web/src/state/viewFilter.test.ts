/**
 * Isolate, Hide and Invert over a whole selection, through the store and the actions the keys run: picked in the
 * viewport or chosen in the tree, drawn by a part's own mesh or in a batch.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as THREE from "three";

// `state/store` reads `window` as it loads and this test has no DOM; see app/navModes.test.ts.
vi.hoisted(() => {
  const scope = globalThis as { window?: unknown };
  scope.window ??= globalThis;
});

import type { NodeSummary } from "../api/types";
import { invertFacePick, toggleHideSelected, toggleIsolate } from "../app/actions";
import { BatchedMeshPool } from "../viewport/batch";
import { OPAQUE_BUCKET, TINT_ATTRIBUTE } from "../viewport/materials";
import { FACE_ID_ATTRIBUTE, type PatchMeta } from "../viewport/geometry";
import { drawnInView, hiddenSet, isPatchHidden } from "../viewport/hiddenNodes";
import { NO_SELECTION } from "./multiSelect";
import { NO_PICK, invertItems } from "./pick";
import { patchesNow, useStore } from "./store";

function node(id: string, name: string, type: string, children: NodeSummary[] = [], params: Record<string, unknown> = {}): NodeSummary {
  return { id, name, type, children, params, path: `/${name}` } as unknown as NodeSummary;
}

/** Two bodies called `box` in two files, a plate, a face tag with its boundary, a region's tag, a mesh patch. */
const TREE = node("root", "/", "root", [
  node("geo", "geometry", "group", [
    node("parts", "parts", "group", [
      node("f1", "one", "group", [node("a", "box", "part"), node("c", "plate", "part")]),
      node("f2", "two", "group", [node("b", "box", "part")]),
    ]),
    node("tags", "tags", "group", [
      node("t", "inlet", "tag", [], { members: [{ part: "c", faces: [[0, 1]] }] }),
      node("tr", "fluid", "tag", [], { kind: "region", members: JSON.stringify([{ part: "a", faces: "all" }, { part: "c", faces: "all" }]) }),
    ]),
  ]),
  node("bc", "inlet", "boundary", [], { tag: "t" }),
  node("rg", "fluid", "region", [], { tag: "tr" }),
  node("m", "wall", "mesh_patch"),
]);

const meta = (name: string, part: string | null, faces = 6): PatchMeta => ({ name, part, faceBase: 0, faces, color: [1, 1, 1] }) as unknown as PatchMeta;
/** `box_2`: names are unique in the scene, so the second body is not drawn under its node's name. */
const GEOMETRY = [meta("box", "a"), meta("plate", "c"), meta("box_2", "b"), meta("wall (mesh)", "mesh:m")];
const drawn = (): string[] => {
  const s = useStore.getState();
  return GEOMETRY.map((g) => g.name).filter((name) => drawnInView(name, hiddenSet(s), new Set(s.isolatedPatches), s.isolatedPatches.length > 0));
};
const get = () => useStore.getState();

beforeEach(() => {
  useStore.setState({ tree: TREE, geometry: GEOMETRY, picked: NO_PICK, pickHistory: [], pickMode: "body", selection: NO_SELECTION, selectedId: null, selectedPatch: null, hiddenPatches: [], hiddenNodes: [], isolatedPatches: [], toasts: [] });
});

describe("isolating several bodies", () => {
  it("draws only the bodies picked in the viewport, and everything again on the second press", () => {
    get().pickBody("a", "replace");
    get().pickBody("b", "toggle");
    toggleIsolate();
    expect(drawn()).toEqual(["box", "box_2"]);
    toggleIsolate();
    expect(drawn()).toHaveLength(4);
  });

  it("draws only the rows chosen in the tree, a folder, a region and a boundary included", () => {
    const order = ["f1", "a", "c", "f2", "b", "rg", "bc"];
    get().selectRow("a", {}, order);
    get().selectRow("b", { ctrl: true }, order);
    expect(patchesNow(get()).sort()).toEqual(["box", "box_2"]);
    get().selectRow("f1", {}, order);
    expect(patchesNow(get())).toEqual(["box", "plate"]);
    get().selectRow("rg", {}, order);
    expect(patchesNow(get())).toEqual(["box", "plate"]);
    get().selectRow("bc", {}, order);
    expect(patchesNow(get())).toEqual(["plate"]);
  });

  it("takes the bodies that own the picked faces", () => {
    useStore.setState({ pickMode: "face" });
    get().pickFace("a", 1, "replace");
    get().pickFace("c", 2, "add");
    toggleIsolate();
    expect(drawn()).toEqual(["box", "plate"]);
  });

  it("hides one of the isolated bodies, and Show all clears everything", () => {
    get().isolate(["box", "plate"]);
    get().toggleHidden("plate");
    expect(drawn()).toEqual(["box"]);
    get().showAll();
    expect(drawn()).toHaveLength(4);
    expect(get().hiddenNodes).toEqual([]);
  });

  it("follows a rename and lets go of a body that leaves the scene", () => {
    get().isolate(["box", "plate"]);
    get().renamePatches(new Map([["plate", "lid"]]));
    expect(get().isolatedPatches).toEqual(["box", "lid"]);
    get().setGeometry([meta("box", "a")]);
    expect(get().isolatedPatches).toEqual(["box"]);
    get().setGeometry([meta("box_2", "b")]);
    expect(get().isolatedPatches).toEqual([]);
  });
});

describe("hiding several bodies", () => {
  it("hides every picked body, then shows them, as one state with the tree's eye", () => {
    get().pickMany([{ part: "a" }, { part: "b" }], "replace");
    toggleHideSelected();
    expect(drawn()).toEqual(["plate", "wall (mesh)"]);
    expect([...get().hiddenNodes].sort()).toEqual(["a", "b"]);
    toggleHideSelected();
    expect(drawn()).toHaveLength(4);
  });

  it("hides the body of the row, not another body of the same name", () => {
    get().toggleHiddenNode("b");
    expect(drawn()).toEqual(["box", "plate", "wall (mesh)"]);
    expect(isPatchHidden("box_2", get())).toBe(true);
    expect(isPatchHidden("box", get())).toBe(false);
  });

  it("hides a mesh patch by its row: the Results card's surface chips", () => {
    get().toggleHiddenNode("m");
    expect(drawn()).toEqual(["box", "plate", "box_2"]);
  });

  it("hides a folder's bodies, and showing one of them keeps the others hidden", () => {
    get().toggleHiddenNode("f1");
    expect(drawn()).toEqual(["box_2", "wall (mesh)"]);
    get().toggleHidden("box");
    expect(drawn()).toEqual(["box", "box_2", "wall (mesh)"]);
  });

  it("never hides the body that holds a hidden tag's faces", () => {
    get().setHiddenRows(["t", "bc"], true);
    expect(drawn()).toHaveLength(4);
  });
});

describe("one selection in the tree and the viewport", () => {
  it("chooses the rows of the bodies clicked with Ctrl, and none for a face pick", () => {
    get().pickBody("a", "replace");
    get().pickBody("c", "toggle");
    expect(get().selection).toEqual({ ids: ["a", "c"], primary: "c", anchor: "c" });
    get().setPickMode("face");
    expect(get().selection.ids).toEqual([]);
  });

  it("highlights what Ctrl+A chose in the tree", () => {
    get().selectRow("a", {}, ["a", "c"]);
    get().selectSiblings();
    expect(get().picked.bodies).toEqual(["a", "c"]);
  });
});

describe("inverting the face pick", () => {
  it("picks every other face of the bodies involved, and only of those", () => {
    useStore.setState({ pickMode: "face" });
    get().pickMany([{ part: "a", faces: [0, 5] }, { part: "c", faces: [1] }], "replace");
    invertFacePick();
    expect(get().picked.faces).toEqual({ a: [1, 2, 3, 4], c: [0, 2, 3, 4, 5] });
    invertFacePick();
    expect(get().picked.faces).toEqual({ a: [0, 5], c: [1] });
    // One step of the pick history each way.
    expect(get().pickHistory).toHaveLength(3);
  });

  it("keeps the pick when every face is in it, and says so", () => {
    useStore.setState({ pickMode: "face" });
    get().pickAllFaces("a", "replace");
    invertFacePick();
    expect(get().picked.faces.a).toHaveLength(6);
    expect(get().toasts.at(-1)?.text).toMatch(/Every face is picked/);
  });

  it("adds nothing for a body with no face ids", () => {
    expect(invertItems({ ...NO_PICK, faces: { x: [1], y: [] } }, () => 0)).toEqual([]);
  });
});

/** A box with the four attributes a batch takes. */
function batchBox(): THREE.BufferGeometry {
  const box = new THREE.BoxGeometry();
  box.deleteAttribute("uv");
  const count = box.getAttribute("position").count;
  box.setAttribute(TINT_ATTRIBUTE, new THREE.BufferAttribute(new Uint8Array(count * 4), 4, true));
  box.setAttribute(FACE_ID_ATTRIBUTE, new THREE.BufferAttribute(new Float32Array(count), 1));
  return box;
}

describe("the two ways a body is drawn", () => {
  it("shows the same bodies from batches as from their own meshes, translucent ones included", () => {
    const scene = new THREE.Scene();
    const pool = new BatchedMeshPool(scene, 0, 1, true);
    // The opaque bodies share a batch; the plate is half transparent, which puts it in another.
    const bucket = new Map([["plate", 5]]);
    const handles = GEOMETRY.map((g) => [g.name, pool.add(batchBox(), "solid", [1, 1, 1], bucket.get(g.name) ?? OPAQUE_BUCKET, true)!] as const);
    expect(pool.batchCount).toBe(2);
    const batches = scene.children as THREE.BatchedMesh[];
    const batchOf = (name: string) => batches[name === "plate" ? 1 : 0]!;
    const visible = (): string[] => {
      const s = get();
      const isolated = new Set(s.isolatedPatches);
      for (const [name, handle] of handles) pool.setVisible(handle, drawnInView(name, hiddenSet(s), isolated, isolated.size > 0));
      return handles.filter(([name, handle]) => batchOf(name).getVisibleAt(handle.instanceId)).map(([name]) => name);
    };
    get().isolate(["plate", "box_2"]);
    expect(visible()).toEqual(drawn());
    expect(drawn()).toEqual(["plate", "box_2"]);
    get().showAll();
    get().setHidden(["plate", "box"], true);
    expect(visible()).toEqual(drawn());
    // Opacity changed on a hidden body moves it to another batch, still hidden.
    const box = handles[0]![1];
    pool.setOpacity(box, 5);
    expect(batches[1]!.getVisibleAt(box.instanceId)).toBe(false);
  });
});
