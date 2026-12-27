/** The colours of the cells by type: layers warm from the wall up, the other kinds by size. */
import { describe, expect, it } from "vitest";
import { rampAt, readCounts, typeColours, typeRows } from "./cellTypes";
import { readMeshCut } from "./meshCut";

const b64 = (bytes: ArrayBufferView): string => btoa(String.fromCharCode(...new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength)));
const colour = (all: Float32Array, t: number) => Array.from(all.slice(t * 3, t * 3 + 3));

describe("cells by type", () => {
  it("colours layers from the wall up and cubes from small to large", () => {
    const all = typeColours({ shapes: new Uint8Array([4, 4, 4, 4, 4, 0]), layers: new Uint8Array([1, 2, 3, 0, 0, 0]), sizes: new Float32Array([1, 1, 1, 1, 8, 5]), counts: {} });
    expect(colour(all, 0)).toEqual([0xd7, 0x26, 0x3d]);
    expect(colour(all, 2)).toEqual([0xfb, 0xb1, 0x3c]);
    expect(colour(all, 3)).toEqual(rampAt("hexahedron", 0));
    expect(colour(all, 4)).toEqual(rampAt("hexahedron", 1));
    // Alone of its kind: the middle of the green
    expect(colour(all, 5)).toEqual(rampAt("polyhedron", 0.5));
  });

  it("lists the kinds a mesh has, layers first", () => {
    const rows = typeRows(readCounts({ hexahedron: 5, layer: 2, polyhedron: 9, pyramid: 0, other: 4, prism: "3" }));
    expect(rows.map((r) => [r.kind, r.count])).toEqual([["layer", 2], ["polyhedron", 9], ["hexahedron", 5]]);
  });

  it("reads the types with the cut, and leaves them out when they do not fit it", () => {
    const answer = {
      state: "ready", axis: "z", offset: 0, cells: 1, names: [], kinds: [],
      positions: b64(new Float32Array(9)), triangles: b64(new Uint32Array([0, 1, 2])), edges: b64(new Uint32Array([0, 1])), regions: b64(new Uint8Array(1)),
      shapes: b64(new Uint8Array([4])), layers: b64(new Uint8Array([0])), sizes: b64(new Float32Array([0.5])), counts: { hexahedron: 7 },
    };
    expect(readMeshCut(answer)!.types!.sizes[0]).toBe(0.5);
    expect(readMeshCut({ ...answer, layers: "" })!.types).toBeNull();
  });
});
