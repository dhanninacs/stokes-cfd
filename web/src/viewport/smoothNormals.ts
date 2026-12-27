/**
 * Normals for a surface cut out of a mesh. A cut leaves sliver triangles whose own direction is noise and whose
 * winding can flip from one to the next; shading from those drew rows of dark dashes (R4b), which is why
 * iso-surfaces were drawn with no shading at all and read as flat cut-outs. Weighting each triangle by its area
 * gives the slivers no say, and aligning it with what its vertex already has makes the winding irrelevant.
 *
 * Import rule: types only, so this loads in Node.
 */
import type { LoadedGroup } from "./geometry";

export function smoothNormals(positions: Float32Array, indices: Uint32Array): Float32Array {
  const out = new Float32Array(positions.length);
  for (let t = 0; t + 2 < indices.length; t += 3) {
    const [a, b, c] = [indices[t]! * 3, indices[t + 1]! * 3, indices[t + 2]! * 3];
    const [ux, uy, uz] = [positions[b]! - positions[a]!, positions[b + 1]! - positions[a + 1]!, positions[b + 2]! - positions[a + 2]!];
    const [vx, vy, vz] = [positions[c]! - positions[a]!, positions[c + 1]! - positions[a + 1]!, positions[c + 2]! - positions[a + 2]!];
    // Twice the triangle's area along its normal: the weight and the direction in one.
    const [nx, ny, nz] = [uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx];
    for (const i of [a, b, c]) {
      const side = out[i]! * nx + out[i + 1]! * ny + out[i + 2]! * nz < 0 ? -1 : 1;
      out[i] = out[i]! + side * nx;
      out[i + 1] = out[i + 1]! + side * ny;
      out[i + 2] = out[i + 2]! + side * nz;
    }
  }
  for (let i = 0; i < out.length; i += 3) {
    const length = Math.hypot(out[i]!, out[i + 1]!, out[i + 2]!);
    if (length === 0) out[i + 2] = 1;
    else for (let k = 0; k < 3; k++) out[i + k] = out[i + k]! / length;
  }
  return out;
}

/** A cut's groups with smooth normals. One whose triangles share no vertices keeps its own: there is nothing to average. */
export function withSmoothNormals(groups: readonly LoadedGroup[]): LoadedGroup[] {
  return groups.map((group) => (group.indices.length > group.vertices * 2 ? { ...group, normals: smoothNormals(group.positions, group.indices) } : group));
}
