/**
 * What the server measured of a body or a pick (`geometry.measure`, `geometry.measure_selection`), read
 * defensively. The numbers and their units are the server's text (`displays`); nothing is computed here.
 *
 * Import rule: no React and no store, so the tests run in Node.
 */
import { prettyDisplay } from "../util/units";

export interface Measured {
  /** "2000 mm³", or null when the thing has no volume (faces) or the server sent none. */
  volume: string | null;
  area: string | null;
  centroid: string | null;
  /** The outward unit normal of a single face, "0, 0, 1". */
  normal: string | null;
  /** False for a curved face, whose normal is its mean. Null when there is no single face. */
  flat: boolean | null;
  /** False when a body's surface has gaps, so its volume is not one. Null when nothing was said. */
  closed: boolean | null;
  faces: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A direction component to three decimals, with no "-0". */
function component(value: number): string {
  const rounded = Number(value.toFixed(3));
  return String(rounded === 0 ? 0 : rounded);
}

export function readMeasured(payload: unknown): Measured | null {
  if (!isRecord(payload) || !isRecord(payload.displays)) return null;
  const shown = payload.displays;
  const text = (name: string): string | null => {
    const value = shown[name];
    return typeof value === "string" && value !== "" ? value : null;
  };
  const unit = (value: string | null): string | null => (value === null ? null : prettyDisplay(value));
  const normal = payload.normal;
  return {
    volume: unit(text("volume")),
    area: unit(text("area")),
    centroid: text("centroid"),
    normal: Array.isArray(normal) && normal.length === 3 && normal.every((v) => typeof v === "number" && Number.isFinite(v)) ? (normal as number[]).map(component).join(", ") : null,
    flat: typeof payload.flat === "boolean" ? payload.flat : null,
    closed: typeof payload.closed === "boolean" ? payload.closed : null,
    faces: typeof payload.faces === "number" ? payload.faces : 0,
  };
}

/** One row of the facts: its label, its text and the sentence behind it. */
export interface MeasuredRow {
  label: string;
  text: string;
  tip: string;
  warn?: boolean;
}

/** The rows a measurement makes: a body has a volume, one face a normal, several faces a total. */
export function measuredRows(m: Measured): MeasuredRow[] {
  const rows: MeasuredRow[] = [];
  if (m.closed === false) {
    rows.push({ label: "Volume", text: "open surface", tip: "The surface has gaps, so it encloses no volume.", warn: true });
  } else if (m.volume !== null) {
    rows.push({ label: "Volume", text: m.volume, tip: "Measured on the displayed surface; on a curved body it is close, not exact." });
  }
  if (m.area !== null) {
    rows.push({ label: m.volume === null && m.closed === null && m.faces > 1 ? "Total area" : "Area", text: m.area, tip: "Surface area, measured on the displayed surface." });
  }
  if (m.centroid !== null) rows.push({ label: "Centroid", text: m.centroid, tip: "The centre, as x, y, z." });
  if (m.normal !== null) {
    rows.push({ label: "Normal", text: m.normal, tip: m.flat === false ? "The mean outward direction: this face is curved." : "The outward direction, as x, y, z." });
  }
  return rows;
}
