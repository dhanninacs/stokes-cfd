/**
 * `geometry.details` on the wire: a body's small details by kind, as the rows the card shows (ADR-0073). The sizes,
 * the words of a kind and the call that removes them are the server's. Import rule: no React, no store.
 */
import { formatLength } from "../../viewport/scale";

export interface DetailItem {
  size: number;
  faces: number[];
  /** The boundary on it, which keeps it, or "". */
  boundary: string;
}

export interface DetailKind {
  kind: string;
  label: string;
  /** All of them; `items` has the smallest. */
  count: number;
  smallest: number;
  /** What the size measures, in the server's words. */
  sizeIs: string;
  degrees: boolean;
  removable: boolean;
  items: DetailItem[];
}

export interface Details {
  part: string;
  running: boolean;
  /** Why this body has none to show, or "". */
  skipped: string;
  suggested: number;
  kinds: DetailKind[];
}

const LABELS: Record<string, string> = {
  holes: "Holes",
  pockets: "Pockets",
  bosses: "Studs",
  fillets: "Fillets",
  chamfers: "Chamfers",
  short_edges: "Short edges",
  narrow_faces: "Narrow strips",
  small_faces: "Small faces",
  voids: "Hollows",
  small_bodies: "Loose bodies",
  spikes: "Sharp corners",
  knife_edges: "Knife edges",
  cracks: "Cracks",
};
/** Merged into what is round them, so only far below a cell: the server suggests a tenth for these too. */
const MERGED: ReadonlySet<string> = new Set(["short_edges", "narrow_faces", "small_faces"]);

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const number = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);

export function readDetails(reply: unknown): Details | null {
  if (!isRecord(reply) || typeof reply.part !== "string") return null;
  const kinds = Object.entries(isRecord(reply.kinds) ? reply.kinds : {}).flatMap(([kind, v]): DetailKind[] => {
    if (!isRecord(v) || LABELS[kind] === undefined) return [];
    const items = (Array.isArray(v.list) ? v.list : []).filter(isRecord).map((d): DetailItem => ({
      size: number(d.size),
      faces: Array.isArray(d.faces) ? d.faces.filter((f): f is number => typeof f === "number") : [],
      boundary: typeof d.boundary === "string" ? d.boundary : "",
    }));
    return [{ kind, label: LABELS[kind], count: number(v.count), smallest: number(v.smallest), sizeIs: String(v.size_is ?? ""), degrees: v.unit === "deg", removable: v.removable === true, items }];
  });
  return { part: reply.part, running: reply.running === true, skipped: typeof reply.skipped === "string" ? reply.skipped : "", suggested: number(reply.suggested_size), kinds };
}

/** The kinds worth a row: those to remove that have one near a cell's size, and the sharp places. */
export function rowsOf(details: Details): DetailKind[] {
  return details.kinds.filter((k) => !k.removable || k.smallest <= 2 * startSize(details, k.kind));
}

/** The size a kind's box starts from, metres; 0 leaves it alone. */
export function startSize(details: Details, kind: string): number {
  if (kind === "voids" || kind === "small_bodies") return 0;
  return MERGED.has(kind) ? 0.1 * details.suggested : details.suggested;
}

/** The details of a kind that go at a size: up to it, without those that hold a boundary. */
export function within(kind: DetailKind, size: number): DetailItem[] {
  return kind.items.filter((d) => d.size <= size * (1 + 1e-6) && d.boundary === "");
}

/** "12, from 1 mm", or "2, from 5.7°". */
export function countText(kind: DetailKind): string {
  return `${kind.count}, from ${kind.degrees ? `${Number(kind.smallest.toPrecision(2))}°` : formatLength(kind.smallest)}`;
}

/** A typed size in millimetres as metres: "2", "0.5 cm", "1e-3 m"; null when it is no size. */
export function parseSize(text: string): number | null {
  const match = /^\s*([0-9]*[.,]?[0-9]+(?:e-?[0-9]+)?)\s*(mm|cm|m|µm|um|in)?\s*$/i.exec(text);
  if (match === null) return text.trim() === "" ? 0 : null;
  const unit = { mm: 1e-3, cm: 1e-2, m: 1, "µm": 1e-6, um: 1e-6, in: 0.0254 }[(match[2] ?? "mm").toLowerCase()] ?? 1e-3;
  const value = Number(match[1]!.replace(",", ".")) * unit;
  return Number.isFinite(value) ? value : null;
}

/** The sizes as `geometry.details` takes them: only the kinds with one. */
export function limitsOf(sizes: Record<string, number>): Record<string, string> {
  return Object.fromEntries(Object.entries(sizes).flatMap(([kind, size]) => (size > 0 ? [[kind, `${Number(size.toPrecision(9))} [m]`]] : [])));
}

/** What a finished clean-up says: how many went, and how many it could not take. */
export function doneText(info: unknown): string {
  const report = isRecord(info) && isRecord(info.report) ? info.report : {};
  const removed = Object.values(isRecord(report.removed) ? report.removed : {}).reduce<number>((n, v) => n + number(v), 0);
  const left = number(report.left_count);
  return `${removed} removed${left > 0 ? `, ${left} could not be` : ""}`;
}
