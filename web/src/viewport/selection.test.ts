/**
 * What the pick overlay tints: the picked faces and no others, on one body or on several.
 *
 * Seen in the app (2026-12-15): one face picked on each of two bodies tinted both bodies whole, because the
 * instanced path draws a body's whole geometry and took face picks too.
 */
import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { SelectionHighlight, type FacePick } from "./selection";

/** A unit cube with face ids 0..5, two triangles each, moved along x. */
function cube(x: number): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry());
  mesh.position.x = x;
  mesh.updateMatrixWorld(true);
  return mesh;
}

function pick(mesh: THREE.Mesh, faces: number[] | null): FacePick {
  const indices = new Uint32Array(mesh.geometry.getIndex()!.array);
  return { source: { mesh, indices, faceIds: Uint32Array.from({ length: indices.length / 3 }, (_v, t) => Math.floor(t / 2)) }, faces: faces === null ? null : new Set(faces) };
}

/** The triangles on screen: the plain overlay's, and each instanced geometry's times its instances. */
function triangles(overlay: SelectionHighlight): { plain: number; instanced: number } {
  const [plain, ...instanced] = overlay.objects as THREE.Mesh[];
  const count = (mesh: THREE.Mesh): number => (mesh.visible ? (mesh.geometry.getIndex()?.count ?? 0) / 3 : 0);
  return { plain: count(plain!), instanced: instanced.reduce((n, mesh) => n + count(mesh) * (mesh as THREE.InstancedMesh).count, 0) };
}

const overlay = () => new SelectionHighlight("#ff0000", new THREE.Group());

describe("the pick overlay", () => {
  it("tints only the picked faces of several bodies", () => {
    const o = overlay();
    o.show([pick(cube(0), [0]), pick(cube(5), [0, 3])]);
    expect(triangles(o)).toEqual({ plain: 6, instanced: 0 });
    // Faces 0 and 3 are +x and -y: the bounds reach the far body's +x side, 5.5.
    expect(o.bounds.max.x).toBeCloseTo(5.5);
    expect(o.bounds.min.x).toBeCloseTo(0.5);
  });

  it("draws whole bodies instanced, and a body with every face picked is whole", () => {
    const o = overlay();
    o.show([pick(cube(0), null), pick(cube(5), [0, 1, 2, 3, 4, 5])]);
    expect(triangles(o)).toEqual({ plain: 0, instanced: 24 });
  });

  it("draws whole bodies and single faces together, then the faces alone", () => {
    const o = overlay();
    const [a, b] = [cube(0), cube(5)];
    o.show([pick(a, [0, 1, 2, 3, 4, 5]), pick(b, [2])]);
    expect(triangles(o)).toEqual({ plain: 2, instanced: 12 });
    expect(o.bounds.min.x).toBeCloseTo(-0.5);
    expect(o.bounds.max.x).toBeCloseTo(5.5);
    o.show([pick(b, [2])]);
    expect(triangles(o)).toEqual({ plain: 2, instanced: 0 });
    o.show([pick(a, null), pick(b, null)]);
    expect(triangles(o)).toEqual({ plain: 0, instanced: 24 });
    expect(o.clear()).toBe(true);
    expect(o.visible).toBe(false);
  });
});
