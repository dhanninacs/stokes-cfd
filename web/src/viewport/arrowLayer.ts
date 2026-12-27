/**
 * Vector arrows drawn as ONE instanced mesh: a cone on a shaft, coloured by speed.
 *
 * **One `InstancedMesh`, not one object per arrow**: 200 arrows as separate `ArrowHelper`s would be 200
 * draw calls for a picture that changes only when the density or the scale moves. The instance count is
 * the number of arrows, so the cost is one matrix write each.
 *
 * **The arrow points along its velocity**, which is what makes it readable: the colour says how fast and
 * the direction says which way, and neither is possible from the scalar alone.
 */
import * as THREE from "three";
import { colorAtIn, fraction, type Colormap, type ColormapId } from "../state/colormap";
import type { ArrowSeed } from "../panels/arrowModel";

/** The arrow's shape in its own space: a shaft along +Z and a head at its tip. */
function arrowGeometry(): THREE.BufferGeometry {
  const shaft = new THREE.CylinderGeometry(0.06, 0.06, 0.7, 6);
  // **The head is a cone on the tip**, and both parts are merged so one instanced mesh carries them.
  const head = new THREE.ConeGeometry(0.16, 0.3, 8);
  head.translate(0, 0.85, 0);
  // A cylinder runs along +Y; rotate so the whole arrow runs along +Z, which is what `orient` expects.
  shaft.rotateX(Math.PI / 2);
  head.rotateX(Math.PI / 2);
  return mergeGeometries([shaft, head]);
}

/**
 * An arrow colour that can be seen: the dark end of a map (viridis and magma start near black) lifted
 * toward white, hue kept. Most of a flow is slower than its jet, so most arrows sat at that dark end and
 * came out as black specks on the dark viewport (the elbow walkthrough, 2026-11-05: "vectors are not
 * correct"). A bright colour is left as it is.
 */
export function legible([r, g, b]: readonly [number, number, number]): [number, number, number] {
  const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  const lift = Math.max(0, 0.5 - luminance) * 1.2;
  return [r + (255 - r) * lift, g + (255 - g) * lift, b + (255 - b) * lift];
}

/** Minimal merge, so this module needs no addon: two indexed geometries with position and normal. */
function mergeGeometries(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  const positions: number[] = [];
  const normals: number[] = [];
  const indices: number[] = [];
  let offset = 0;
  for (const part of parts) {
    const pos = part.getAttribute("position");
    const nor = part.getAttribute("normal");
    for (let i = 0; i < pos.count; i++) {
      positions.push(pos.getX(i), pos.getY(i), pos.getZ(i));
      if (nor) normals.push(nor.getX(i), nor.getY(i), nor.getZ(i));
    }
    const index = part.getIndex();
    if (index) for (let i = 0; i < index.count; i++) indices.push(index.getX(i) + offset);
    else for (let i = 0; i < pos.count; i++) indices.push(i + offset);
    offset += pos.count;
  }
  const merged = new THREE.BufferGeometry();
  merged.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  if (normals.length > 0) merged.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3));
  merged.setIndex(indices);
  return merged;
}

/**
 * The range arrows are coloured over: the legend's own for the speed. Spread between the slowest and the fastest
 * ARROW, as it was, a 1.9 m/s arrow came out dark blue beside a bar that calls 1.9 yellow. Theirs is the answer
 * only for a run that has no speed range of its own.
 */
export function arrowRange(legend: { min: number; max: number } | null, speeds: readonly number[]): { min: number; max: number } {
  if (legend !== null && legend.max > legend.min) return legend;
  return speeds.length === 0 ? { min: 0, max: 0 } : { min: Math.min(...speeds), max: Math.max(...speeds) };
}

/**
 * One instanced mesh for `seeds`, or null when there is nothing to draw.
 *
 * `length` is the world length of a full-speed arrow; `range` is the legend's range of the speed
 * (`arrowRange`), so an arrow has the colour the bar gives its speed.
 */
export function arrowMesh(
  seeds: readonly ArrowSeed[],
  length: number,
  range: { min: number; max: number },
  map?: Colormap | ColormapId,
  reverse = false,
): THREE.InstancedMesh | null {
  if (seeds.length === 0 || length <= 0) return null;
  /*
    **Depth-tested** (2026-11-04, "not volumetric"): with `depthTest: false` every arrow was painted over
    everything, so arrows behind the slice, behind each other or behind the far wall all came out on top
    and the picture read as a flat decal. Tested against depth, nearer arrows hide farther ones and the
    cloud has a front and a back. The walls are faded while arrows show (`wallsFaded`), and a faded wall
    is drawn after the opaque pass, so it does not hide them.
  */
  // The colour is the INSTANCE's. `vertexColors` asked for one per vertex as well, which the geometry has not:
  // WebGL reads a missing attribute as zero, and every arrow was drawn black.
  const material = new THREE.MeshBasicMaterial({ toneMapped: false });
  // Shaded by how far it turns from the eye, so a head reads as a cone; the hue stays the map's.
  material.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying float vFacing;")
      .replace("#include <project_vertex>", `#include <project_vertex>
vec3 arrowNormal = normal;
#ifdef USE_INSTANCING
arrowNormal = mat3(instanceMatrix) * (arrowNormal / vec3(dot(instanceMatrix[0].xyz, instanceMatrix[0].xyz), dot(instanceMatrix[1].xyz, instanceMatrix[1].xyz), dot(instanceMatrix[2].xyz, instanceMatrix[2].xyz)));
#endif
vFacing = abs(dot(normalize(normalMatrix * arrowNormal), normalize(-mvPosition.xyz)));`);
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vFacing;")
      .replace("#include <color_fragment>", "#include <color_fragment>\ndiffuseColor.rgb *= 0.5 + 0.5 * vFacing;");
  };
  const mesh = new THREE.InstancedMesh(arrowGeometry(), material, seeds.length);
  mesh.name = "arrows";
  mesh.renderOrder = 3;
  const matrix = new THREE.Matrix4();
  const quaternion = new THREE.Quaternion();
  const from = new THREE.Vector3(0, 0, 1);
  const to = new THREE.Vector3();
  const colour = new THREE.Color();
  const top = Math.max(range.max, ...seeds.map((s) => s.speed));
  seeds.forEach((seed, i) => {
    /*
      **The arrow's LENGTH is proportional to its speed** - `|U| / max |U|` - so an arrow half as long
      is half as fast. It was the arrow's place in the min..max range with a floor of 0.15, which drew
      the slowest arrow at 15 % whatever its speed (a 1.0 m/s arrow beside a 1.2 m/s one came out a
      sixth of its length) - a magnitude the field does not have.
    */
    const share = top > 0 ? Math.min(1, seed.speed / top) : 1;
    const scale = new THREE.Vector3(length, length, length * share);
    to.set(seed.vector[0], seed.vector[1], seed.vector[2]).normalize();
    quaternion.setFromUnitVectors(from, to);
    matrix.compose(new THREE.Vector3(seed.point[0], seed.point[1], seed.point[2]), quaternion, scale);
    mesh.setMatrixAt(i, matrix);
    const tint = range.max > range.min ? fraction(seed.speed, range.min, range.max) : 1;
    const [r, g, b] = legible(colorAtIn(map ?? "viridis", tint, reverse));
    colour.setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace);
    mesh.setColorAt(i, colour);
  });
  mesh.instanceMatrix.needsUpdate = true;
  if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  return mesh;
}
