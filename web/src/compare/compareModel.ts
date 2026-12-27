/**
 * Side by side: what can be compared, the two cuts, and the words round them. The commands are `compare.*`
 * (`stokes/api/commands/compare.py`); the drawing is `stokes/post/side_by_side.js`, which a saved page carries too.
 *
 * Import rule: no React, no store, no DOM.
 */
import type { FlatSide } from "../../../stokes/post/side_by_side.js";
import { colorOfFraction, type ColormapId } from "../state/colormap";
import { formatNumber, prettyUnit } from "../util/units";

export type Axis = "x" | "y" | "z";

export interface Source {
  id: string;
  kind: "mesh" | "run";
  label: string;
  fields: { name: string; units: string }[];
}
export interface Sources {
  all: Source[];
  /** x0, y0, z0, x1, y1, z1 in metres; null for a project with no part. */
  box: number[] | null;
}
export interface Cut extends FlatSide {
  note: string;
  units: string;
  range: [number, number] | null;
  /** The mesh's regions, and whether each is "fluid" or "solid" where the project says. */
  names: string[];
  kinds: string[];
  /** A colour for each of `regions`' numbers, where they stand for types of cells; else empty. */
  colours: string[];
}

const text = (v: unknown): string => (typeof v === "string" ? v : "");
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((s): s is string => typeof s === "string") : []);
const list = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter((x) => typeof x === "object" && x !== null) : []);

export function readSources(raw: unknown): Sources {
  const r = (raw ?? {}) as Record<string, unknown>;
  const read = (kind: Source["kind"]) => (e: Record<string, unknown>): Source => ({
    id: text(e.id),
    kind,
    label: text(e.label),
    fields: list(e.fields).map((f) => ({ name: text(f.name), units: text(f.units) })),
  });
  const box = Array.isArray(r.box) && r.box.length === 6 && r.box.every((v) => typeof v === "number") ? (r.box as number[]) : null;
  return { all: [...list(r.meshes).map(read("mesh")), ...list(r.runs).map(read("run"))].filter((s) => s.id !== ""), box };
}

function bytes(v: unknown): ArrayBuffer {
  const raw = atob(text(v));
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out.buffer;
}

/** A `compare.cut` answer; null while it is cut. Throws for arrays that do not fit together. */
export function readCut(raw: unknown): Cut | null {
  const r = (raw ?? {}) as Record<string, unknown>;
  if (r.state !== "ready") return null;
  const points = new Float32Array(bytes(r.points));
  const triangles = new Uint32Array(bytes(r.triangles));
  const edges = new Uint32Array(bytes(r.edges));
  const values = text(r.values) === "" ? null : new Float32Array(bytes(r.values));
  const regions = text(r.regions) === "" ? null : new Uint8Array(bytes(r.regions));
  const count = points.length / 2;
  const inside = (list: Uint32Array) => list.every((n) => n < count);
  if (!inside(triangles) || !inside(edges) || (values !== null && values.length !== count) || (regions !== null && regions.length * 3 !== triangles.length)) throw new Error("The cut is damaged");
  const range = Array.isArray(r.range) && r.range.length === 2 ? (r.range as [number, number]) : null;
  return { points, triangles, edges, values, regions, note: text(r.note), units: text(r.units), range, names: strings(r.names), kinds: strings(r.kinds), colours: strings(r.fills).filter((c) => /^#[0-9a-f]{6}$/i.test(c)) };
}

/** The pair to open on: the ones asked for, then two of one kind, runs before meshes, else whatever there is. */
export function openingPair(all: readonly Source[], wanted: readonly string[] = []): [string, string] | null {
  if (all.length === 0) return null;
  const asked = wanted.filter((id) => all.some((s) => s.id === id));
  const first = asked.length > 0 ? all.find((s) => s.id === asked[0])! : null;
  const order = [...all].sort((a, b) => Number(b.kind === (first?.kind ?? "run")) - Number(a.kind === (first?.kind ?? "run")));
  const ids = [...new Set([...asked, ...order.map((s) => s.id)])];
  return [ids[0]!, ids[1] ?? ids[0]!];
}

/** The fields the runs of the pair share in one unit: what both sides can be coloured by. */
export function sharedFields(pair: readonly (Source | undefined)[]): { name: string; units: string }[] {
  const runs = pair.filter((s): s is Source => s?.kind === "run");
  if (runs.length === 0) return [];
  const shared = runs[0]!.fields.filter((f) => runs.every((r) => r.fields.some((g) => g.name === f.name && g.units === f.units)));
  // The speed is shown once: the vector's length is the same picture.
  const once = shared.some((f) => f.name === "U_mag") ? shared.filter((f) => f.name !== "U") : shared;
  const rank = (n: string) => ["U_mag", "U", "p", "p_rgh", "T"].indexOf(n);
  return [...once].sort((a, b) => (rank(a.name) + 1 || 99) - (rank(b.name) + 1 || 99));
}

/** One scale for both sides. */
export function commonRange(cuts: readonly (Cut | null)[]): [number, number] | null {
  const ranges = cuts.flatMap((c) => (c?.range ? [c.range] : []));
  if (ranges.length === 0) return null;
  return [Math.min(...ranges.map((r) => r[0])), Math.max(...ranges.map((r) => r[1]))];
}

/** 256 texels of the app's colour map, low to high. */
export function tableOf(map: ColormapId, reverse: boolean, [min, max]: readonly [number, number]): Uint8Array {
  const out = new Uint8Array(1024);
  for (let i = 0; i < 256; i += 1) out.set([...colorOfFraction(i / 255, map, reverse, { min, max }).map(Math.round), 255], i * 4);
  return out;
}

const hex = (n: number) => n.toString(16).padStart(2, "0");

/** The same colours for a saved page: 33 stops. */
export function stopsOf(table: Uint8Array): string[] {
  return Array.from({ length: 33 }, (_, k) => {
    const at = Math.round((k * 255) / 32) * 4;
    return `#${hex(table[at]!)}${hex(table[at + 1]!)}${hex(table[at + 2]!)}`;
  });
}

export function rgbOf(colour: string): number[] {
  return [1, 3, 5].map((i) => Number.parseInt(colour.slice(i, i + 2), 16));
}

/** A length as the scale bar says it. */
export function lengthText(metres: number): string {
  if (metres >= 1) return `${formatNumber(metres, 3)} m`;
  return metres >= 1e-3 ? `${formatNumber(metres * 1e3, 3)} mm` : `${formatNumber(metres * 1e6, 3)} µm`;
}

/** What the pointer reads: both values and how far apart they are. */
export function readoutText(values: readonly (number | null)[], units: string): string {
  const unit = units === "" ? "" : ` ${prettyUnit(units)}`;
  const say = (v: number | null | undefined) => (v === null || v === undefined ? "no value" : `${formatNumber(v, 4)}${unit}`);
  const [a, b] = values;
  if (a == null && b == null) return "";
  const apart = a != null && b != null ? ` · difference ${say(b - a)}` : "";
  return `Left ${say(a)} · right ${say(b)}${apart}`;
}
