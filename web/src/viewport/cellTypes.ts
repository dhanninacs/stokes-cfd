/**
 * What the cells of a mesh are, in colour: boundary layers warm, from red on the wall to amber at the top,
 * cubes blue, polyhedra green, tetrahedra violet, prisms and pyramids rose, each darker or lighter with the
 * cell's size. The host works the kinds out (`stokes_agent.cell_kinds`); here they only get their colours.
 */

/** The kinds in the order of the host's numbers. */
export const SHAPES = ["polyhedron", "tetrahedron", "pyramid", "prism", "hexahedron"] as const;
export type CellKind = "layer" | (typeof SHAPES)[number];

export interface CellTypes {
  /** One per triangle of the cut. */
  shapes: Uint8Array;
  layers: Uint8Array;
  sizes: Float32Array;
  /** The whole mesh's cells of each kind, those in layers apart. */
  counts: Partial<Record<CellKind, number>>;
}

const LABELS: Record<CellKind, string> = {
  layer: "Boundary layers",
  hexahedron: "Hexahedra",
  polyhedron: "Polyhedra",
  tetrahedron: "Tetrahedra",
  prism: "Prisms",
  pyramid: "Pyramids",
};
/** Small cells first; for the layers, the one on the wall first. */
const RAMPS: Record<CellKind, readonly string[]> = {
  layer: ["#d7263d", "#f46036", "#fbb13c"],
  hexahedron: ["#9cc6f0", "#3f7fd0", "#2b4fa3"],
  polyhedron: ["#0f8b8d", "#2fb7a5", "#a5e3c6"],
  tetrahedron: ["#6a4bc4", "#9a82dc", "#cfc3f0"],
  prism: ["#a63d73", "#d77fa8"],
  pyramid: ["#7d5a6b", "#b99aa8"],
};
export type Rgb = [number, number, number];

const read = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;
const TABLES = Object.fromEntries(Object.entries(RAMPS).map(([kind, stops]) => [kind, stops.map(read)])) as Record<CellKind, Rgb[]>;

/** The colour at `t`, 0 to 1, between a kind's stops; 0 to 255 each. */
export function rampAt(kind: CellKind, t: number): Rgb {
  const stops = TABLES[kind];
  const at = Math.min(Math.max(t, 0), 1) * (stops.length - 1);
  const i = Math.min(Math.floor(at), stops.length - 2);
  return stops[i]!.map((v, k) => v + (stops[i + 1]![k]! - v) * (at - i)) as Rgb;
}

const kindAt = (types: CellTypes, t: number): CellKind => (types.layers[t]! > 0 ? "layer" : (SHAPES[types.shapes[t]!] ?? "polyhedron"));

/** Three numbers from 0 to 255 for each triangle. Sizes are compared within a kind, on the cut, on a log scale. */
export function typeColours(types: CellTypes): Float32Array {
  const n = types.shapes.length;
  const span = new Map<CellKind, [number, number]>();
  for (let t = 0; t < n; t += 1) {
    const kind = kindAt(types, t);
    const v = kind === "layer" ? types.layers[t]! : Math.log(Math.max(types.sizes[t]!, 1e-30));
    const held = span.get(kind);
    if (held === undefined) span.set(kind, [v, v]);
    else {
      if (v < held[0]) held[0] = v;
      if (v > held[1]) held[1] = v;
    }
  }
  const out = new Float32Array(n * 3);
  for (let t = 0; t < n; t += 1) {
    const kind = kindAt(types, t);
    const [low, high] = span.get(kind)!;
    // Layers from the first on the wall, so one alone is red; a kind of one size (within a twentieth) takes its middle
    const share = kind === "layer" ? (types.layers[t]! - 1) / Math.max(high - 1, 1) : high - low < 0.05 ? 0.5 : (Math.log(Math.max(types.sizes[t]!, 1e-30)) - low) / (high - low);
    out.set(rampAt(kind, share), t * 3);
  }
  return out;
}

export interface TypeRow {
  kind: CellKind;
  label: string;
  count: number;
  /** A CSS gradient from the kind's first colour to its last. */
  bar: string;
}

/** The legend: the kinds this mesh has, layers first and then the most cells first. */
export function typeRows(counts: CellTypes["counts"]): TypeRow[] {
  const rows = (Object.keys(LABELS) as CellKind[]).flatMap((kind) => {
    const count = counts[kind] ?? 0;
    return count > 0 ? [{ kind, label: LABELS[kind], count, bar: `linear-gradient(90deg, ${RAMPS[kind].join(", ")})` }] : [];
  });
  return rows.sort((a, b) => Number(b.kind === "layer") - Number(a.kind === "layer") || b.count - a.count);
}

/** The counts of an answer; numbers under names that are kinds. */
export function readCounts(raw: unknown): CellTypes["counts"] {
  if (typeof raw !== "object" || raw === null) return {};
  return Object.fromEntries(Object.entries(raw).filter(([kind, n]) => kind in LABELS && typeof n === "number"));
}
