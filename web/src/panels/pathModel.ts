/** A pipe's path as the table edits it. Import rule: no React, no store, no DOM. */
export type Point3 = readonly [number, number, number];

/** The path a new pipe starts with: 100 mm up. */
const START: Point3[] = [[0, 0, 0], [0, 0, 100]];

/** The stored path (metres) as points in millimetres; anything that is not a path is the starting one. */
export function pathToMm(value: unknown): Point3[] {
  if (!Array.isArray(value) || value.length < 2) return START;
  const points: Point3[] = [];
  for (const p of value) {
    if (!Array.isArray(p) || p.length !== 3 || !p.every((v) => typeof v === "number" && Number.isFinite(v))) return START;
    // 0.07 m is 70 mm, not 70.00000000000001.
    points.push(p.map((v: number) => Number((v * 1000).toPrecision(12))) as unknown as Point3);
  }
  return points;
}

/** A typed length in mm: a number, or one with its unit ("2 cm", "0.1 m"); null when it is neither. */
export function parseMm(text: string): number | null {
  const m = /^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(mm|cm|m|in)?\s*$/i.exec(text.replace(",", "."));
  if (m === null) return null;
  const scale = { mm: 1, cm: 10, m: 1000, in: 25.4 }[(m[2] ?? "mm").toLowerCase() as "mm" | "cm" | "m" | "in"];
  return Number((Number(m[1]) * scale).toPrecision(12));
}

/**
 * The point an added row starts with: a turn to the side as long as the last leg, so the pipe is valid at once
 * (a copy of the last point would be refused, and one straight on would show nothing new).
 */
export function nextPoint(points: readonly Point3[]): Point3 {
  const last = points[points.length - 1] ?? [0, 0, 0];
  const before = points[points.length - 2] ?? [0, 0, 0];
  const leg = [last[0] - before[0], last[1] - before[1], last[2] - before[2]];
  const length = Math.hypot(leg[0]!, leg[1]!, leg[2]!) || 100;
  // Along x, unless the last leg already runs along it.
  const axis = Math.abs(leg[0]!) > 0.9 * length ? 1 : 0;
  return last.map((v, k) => (k === axis ? v + Math.round(length) : v)) as unknown as Point3;
}
