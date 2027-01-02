/**
 * The refinement regions as the pages show them: `mesh.refine_list`'s reply read into rows, the lines that outline
 * a volume in the view, and the words of a row. Pure; the sizes, the levels and the shapes are the server's.
 */
export type RefineShape = "box" | "sphere" | "cylinder" | "near" | "taper" | "body" | "slab" | "edges" | "solution" | "directional" | "wake";

export interface Refinement {
  id: string;
  name: string;
  shape: RefineShape;
  /** The parameters this shape reads, for its form. */
  uses: string[];
  /** The size asked for and the one the mesher's halvings reach, metres. */
  cellSize: number;
  achieved: number;
  tagName: string;
  /** Why it cannot be meshed as it stands, or "". */
  problem: string;
  /** The segments that outline it, six numbers each (metres); empty for a near-face region. */
  outline: number[];
}

export const SHAPE_LABELS: Record<RefineShape, string> = { box: "Box", sphere: "Sphere", cylinder: "Cylinder", near: "Near a boundary", taper: "Tapered box", body: "Inside a part", slab: "Thin cells at a plane", edges: "Along edges", solution: "Where a run changes most", directional: "Box, thin one way", wake: "Wake behind a body" };

/** Segments per drawn circle. */
const CIRCLE = 48;

type Vec = [number, number, number];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function vec(value: unknown): Vec | null {
  return Array.isArray(value) && value.length === 3 && value.every((v) => typeof v === "number" && Number.isFinite(v)) ? [value[0], value[1], value[2]] : null;
}

/** A circle about `axis` (0, 1, 2) as segments. */
function circle(centre: Vec, radius: number, axis: number): number[] {
  const u = (axis + 1) % 3;
  const v = (axis + 2) % 3;
  const at = (i: number): Vec => {
    const angle = (2 * Math.PI * i) / CIRCLE;
    const p: Vec = [...centre];
    p[u] += radius * Math.cos(angle);
    p[v] += radius * Math.sin(angle);
    return p;
  };
  const out: number[] = [];
  for (let i = 0; i < CIRCLE; i++) out.push(...at(i), ...at(i + 1));
  return out;
}

function boxEdges(min: Vec, max: Vec): number[] {
  const corner = (i: number): Vec => [i & 1 ? max[0] : min[0], i & 2 ? max[1] : min[1], i & 4 ? max[2] : min[2]];
  const out: number[] = [];
  for (let i = 0; i < 8; i++) for (const bit of [1, 2, 4]) if ((i & bit) === 0) out.push(...corner(i), ...corner(i | bit));
  return out;
}

/** The lines that outline a listed region, from the shape the server worked out. */
export function outlineOf(entry: Record<string, unknown>): number[] {
  if (entry.shape === "wake") return Array.isArray(entry.pieces) ? entry.pieces.flatMap((piece) => (isRecord(piece) && piece.shape !== "wake" ? outlineOf(piece) : [])) : [];
  const radius = typeof entry.radius === "number" ? entry.radius : 0;
  if (entry.shape === "box" || entry.shape === "directional") {
    const min = vec(entry.min);
    const max = vec(entry.max);
    return min !== null && max !== null ? boxEdges(min, max) : [];
  }
  if (entry.shape === "sphere") {
    const centre = vec(entry.centre);
    return centre !== null ? [0, 1, 2].flatMap((axis) => circle(centre, radius, axis)) : [];
  }
  if (entry.shape === "cylinder") {
    const a = vec(entry.point1);
    const b = vec(entry.point2);
    if (a === null || b === null) return [];
    const axis = [0, 1, 2].find((i) => a[i] !== b[i]) ?? 2;
    if (radius === 0) return [...a, ...b];
    const inner = typeof entry.inner === "number" ? entry.inner : 0;
    const out = [...circle(a, radius, axis), ...circle(b, radius, axis), ...(inner > 0 ? [...circle(a, inner, axis), ...circle(b, inner, axis)] : [])];
    for (const side of [(axis + 1) % 3, (axis + 2) % 3]) {
      for (const sign of [-1, 1]) {
        const from: Vec = [...a];
        const to: Vec = [...b];
        from[side] += sign * radius;
        to[side] += sign * radius;
        out.push(...from, ...to);
      }
    }
    return out;
  }
  if (entry.shape === "taper") {
    const a = vec(entry.point1);
    const b = vec(entry.point2);
    const near = pair(entry.size1);
    const far = pair(entry.size2);
    if (a === null || b === null || near === null || far === null) return [];
    const axis = [0, 1, 2].find((i) => a[i] !== b[i]) ?? 2;
    const [u, v] = [0, 1, 2].filter((i) => i !== axis);
    const ring = (p: Vec, size: [number, number]): Vec[] =>
      [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => {
        const q: Vec = [...p];
        q[u] += 0.5 * x * size[0];
        q[v] += 0.5 * y * size[1];
        return q;
      });
    const low = ring(a, near);
    const high = ring(b, far);
    return low.flatMap((p, i) => [...p, ...low[(i + 1) % 4], ...high[i], ...high[(i + 1) % 4], ...p, ...high[i]]);
  }
  return [];
}

function pair(value: unknown): [number, number] | null {
  return Array.isArray(value) && value.length === 2 && value.every((v) => typeof v === "number" && Number.isFinite(v)) ? [value[0], value[1]] : null;
}

/** `mesh.refine_list`'s reply as rows; anything that is not one is left out. */
export function readRefinements(reply: unknown): Refinement[] {
  const list = isRecord(reply) && Array.isArray(reply.refinements) ? reply.refinements : [];
  return list.flatMap((entry): Refinement[] => {
    if (!isRecord(entry) || typeof entry.id !== "string" || typeof entry.shape !== "string" || !(entry.shape in SHAPE_LABELS)) return [];
    return [
      {
        id: entry.id,
        name: String(entry.name ?? ""),
        shape: entry.shape as RefineShape,
        uses: Array.isArray(entry.uses) ? entry.uses.filter((u): u is string => typeof u === "string") : [],
        cellSize: typeof entry.cell_size === "number" ? entry.cell_size : 0,
        achieved: typeof entry.achieved === "number" ? entry.achieved : 0,
        tagName: String(entry.tag_name ?? ""),
        problem: String(entry.problem ?? ""),
        outline: outlineOf(entry),
      },
    ];
  });
}

/** Why the mesher cannot make a shape, or "" when it can (the rule is `stokes/mesh/refinements.py`'s). */
export function shapeRefusal(mesher: string, shape: RefineShape): string {
  if (mesher === "blockmesh") return "blockMesh has one cell size; choose snappyHexMesh or a cfMesh type";
  if (mesher === "snappy" && (shape === "taper" || shape === "slab" || shape === "edges" || shape === "solution" || shape === "directional")) return "snappyHexMesh cannot make this one; choose a cfMesh type";
  if (mesher === "swept" && shape !== "near" && shape !== "slab" && shape !== "directional") return "A swept mesh is the same all the way through; refine near a boundary";
  if (mesher === "filled" && !["box", "sphere", "cylinder", "near", "wake"].includes(shape)) return "The fill from a surface mesh cannot make this one; choose a cfMesh type";
  if (mesher === "gmsh" && shape !== "near") return "Gmsh refines near boundaries only; choose snappyHexMesh or a cfMesh type";
  return "";
}
