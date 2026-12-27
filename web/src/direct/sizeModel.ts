/**
 * The size a feature is changed by on the body itself (ADR-0065): a fillet's radius, how far a face is pulled, a
 * wall, a hole. Which parameter that is, how a drag reads as a length, and what a typed text is sent as.
 * Pure: the tests run in Node.
 */
import type { NodeSummary, ParamValue } from "../api/types";
import { isQuantity } from "../api/types";
import { depthText, dragStep } from "./pull";
import type { Vec3 } from "./plane";

/** A feature's main size: the parameter, what it is called, how much of it a millimetre of drag is, and its sign. */
interface Sized {
  name: string;
  label: string;
  /** Millimetres of size for a millimetre along the arrow: a hole's diameter grows by two. */
  factor: number;
  /** It may be below zero: a face pushed in. */
  signed?: boolean;
}

const SIZED: Readonly<Record<string, Sized>> = {
  edge_blend: { name: "size", label: "Size", factor: 1 },
  push_pull: { name: "distance", label: "Distance", factor: 1, signed: true },
  hollow: { name: "thickness", label: "Wall", factor: 1 },
  hole: { name: "diameter", label: "Diameter", factor: 2 },
};

export interface SizeInfo extends Sized {
  opId: string;
  /** Millimetres. */
  value: number;
  /** Its expression when it follows something ("t / 5"): it is typed over, not dragged. */
  expression: string | null;
}

const PLAIN = /^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*(\[\s*[a-zA-Zµ]+\s*\]|[a-zA-Zµ]+)?\s*$/;

/** The size handle of `op`, or null for a feature that has none (a boolean, a pattern) or did not work out. */
export function sizeOf(op: NodeSummary | null): SizeInfo | null {
  const sized = op === null ? undefined : SIZED[op.type];
  if (op === null || sized === undefined) return null;
  const raw = op.params[sized.name] as ParamValue | undefined;
  if (raw === undefined || raw === null || !isQuantity(raw)) return null;
  const expr = (raw as { expr?: string }).expr ?? null;
  return { ...sized, opId: op.id, value: raw.value * 1000, expression: expr !== null && !PLAIN.test(expr) ? expr : null };
}

/** Where the arrow stands and which way it points, as the run reported it (`report.handle`), in metres. */
export function handleOf(info: unknown): { at: Vec3; along: Vec3 } | null {
  const report = (info as { report?: { handle?: { at?: unknown; along?: unknown } } } | null)?.report?.handle;
  const vec = (v: unknown): Vec3 | null => (Array.isArray(v) && v.length === 3 && v.every((n) => typeof n === "number" && Number.isFinite(n)) ? (v as Vec3) : null);
  const at = vec(report?.at);
  const along = vec(report?.along);
  return at !== null && along !== null && Math.hypot(...along) > 0 ? { at, along } : null;
}

/** The size after dragging by `delta` pixels, where one millimetre along the arrow moves `axis` pixels. */
export function sizeFromDrag(info: Pick<SizeInfo, "value" | "factor" | "signed">, axis: readonly [number, number], delta: readonly [number, number]): number {
  const len2 = axis[0] * axis[0] + axis[1] * axis[1];
  if (len2 < 1e-6) return info.value;
  const step = dragStep(Math.sqrt(len2) / info.factor);
  const raw = info.value + (info.factor * (delta[0] * axis[0] + delta[1] * axis[1])) / len2;
  const snapped = Number((Math.round(raw / step) * step).toPrecision(9));
  if (info.signed !== true) return Math.max(step, snapped);
  // Zero moves nothing and is refused: the drag steps over it.
  return snapped === 0 ? Math.sign(raw || info.value) * step : snapped;
}

/** What a typed size is sent as: millimetres for a bare number, a formula as it is; null for nothing or no size. */
export function typedSize(text: string, signed: boolean): string | null {
  const t = text.trim().replace(/^([+-]?\d+),(\d+)$/, "$1.$2");
  if (t === "") return null;
  if (!/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(t)) return t;
  const n = Number(t);
  return n === 0 || (n < 0 && !signed) ? null : depthText(n);
}

/** The size a new feature starts with: a tidy share of the body's diagonal (mm), small enough to fit nearly always. */
export function startSize(diagonal: number, share: number): number {
  const raw = diagonal * share;
  if (!(raw > 0)) return 1;
  const p = 10 ** Math.floor(Math.log10(raw));
  const f = raw / p;
  return Number(((f >= 5 ? 5 : f >= 2 ? 2 : 1) * p).toPrecision(6));
}
