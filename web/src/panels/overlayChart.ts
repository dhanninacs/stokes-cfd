/**
 * A computed curve with measured points over it, as pure functions: the plot's geometry (linear or logarithmic x),
 * what the plot over a line and the profile from a wall put on their axes, the picture of it as SVG text, and the
 * words for a difference. `guided/LineBlock.tsx` draws the same geometry; `viewport/plotImage.ts` makes the PNG from
 * the same SVG, so the card, the files and the report cannot disagree.
 *
 * Nothing here computes a difference: `results.reference_compare` does, and this words its answer.
 *
 * Import rule: no React, no store, no DOM. This loads in Node.
 */
import { niceTicks, type Tick } from "../state/residualChart";
import { LINE_PAD, lengthUnitFor, lineTitle, tickText, type LinePad, type LineState } from "./lineModel";

/** A set of measured points as a plot draws it, in SI. */
export interface PointSet {
  id: string;
  name: string;
  x: readonly number[];
  y: readonly number[];
}

/** The colours of the measured sets in a file or a report (a white page), in order. */
export const PRINT_COLOURS: readonly string[] = ["#c2571a", "#1f6fb2", "#7a3ea1", "#2e7d4f"];
/** The same on screen, as theme tokens. */
export const SCREEN_COLOURS: readonly string[] = ["var(--series-2)", "var(--series-3)", "var(--danger)", "var(--text-muted)"];

// ---------------------------------------------------------------------------------------------- what is plotted
/** One plot over a line or from a wall: its columns in SI, and the words of its axes. */
export interface LineFigure {
  x: readonly number[];
  y: readonly number[];
  /** `"m"` for a length (shown in mm and so on), `""` for y+. */
  xUnits: string;
  /** What x is, without its unit. */
  xName: string;
  title: string;
  /** The measured data that belongs on it: the plot and the field `results.reference_list` is asked for, and y's units. */
  plot: "line" | "wall" | "wall_plus";
  field: string;
  units: string;
  logX: boolean;
}

/** The figure of a line that is ready, or null. `label` and `units` are the field's. */
export function lineFigure(line: LineState, label: string, units: string): LineFigure | null {
  if (line.phase !== "ready" || line.field === null || line.values.length < 2) return null;
  const total = line.along[line.along.length - 1] ?? 0;
  if (line.kind === "line") return { x: line.along, y: line.values, xUnits: "m", xName: "distance", title: lineTitle(label, units, total), plot: "line", field: line.field, units, logX: false };
  if (line.wallUnits && line.plus !== null) return { x: line.plus.yPlus, y: line.plus.uPlus, xUnits: "", xName: "y+", title: "u+ against y+", plot: "wall_plus", field: "u_plus", units: "", logX: line.logX };
  return { x: line.along, y: line.values, xUnits: "m", xName: "from the wall", title: `${units === "" ? label : `${label} (${units})`} from the wall`, plot: "wall", field: line.field, units, logX: line.logX };
}

function cell(v: number): string {
  return Number.isFinite(v) ? String(Number(v.toPrecision(8))) : "";
}

/** A wall profile's CSV: the distance and the field, with y+ and u+ when there are any. */
export function wallCsv(line: LineState, units: string): string {
  const plus = line.plus;
  const head = ["distance_from_wall_m", `${line.field}${units === "" ? "" : `[${units}]`}`, ...(plus === null ? [] : ["y_plus", "u_plus"])];
  const rows = line.along.map((d, i) => [d, line.values[i] ?? Number.NaN, ...(plus === null ? [] : [plus.yPlus[i] ?? Number.NaN, plus.uPlus[i] ?? Number.NaN])].map(cell).join(","));
  return `${[head.join(","), ...rows].join("\n")}\n`;
}

// ---------------------------------------------------------------------------------------------- the geometry
export interface OverlayChart {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  /** The curve's `<path>` d; gaps break it. */
  d: string;
  xTicks: Tick[];
  yTicks: Tick[];
  /** The x axis' unit as shown, or "". */
  unit: string;
  /** Each set's points in px, in the order given. */
  points: { x: number; y: number }[][];
}

export interface OverlayOptions {
  width: number;
  height: number;
  pad?: LinePad;
  logX?: boolean;
  /** `"m"`: a length, shown in the unit its size asks for. */
  xUnits?: string;
}

/** The ticks of a logarithmic axis from 10^lo to 10^hi: the decades, with 2 and 5 between them when there are few. */
export function logTicks(lo: number, hi: number): number[] {
  const steps = hi - lo < 2.5 ? [1, 2, 5] : [1];
  const every = Math.max(1, Math.ceil((hi - lo) / 6));
  const out: number[] = [];
  for (let e = Math.floor(lo); e <= Math.ceil(hi); e += every) {
    for (const s of steps) {
      const at = Math.log10(s) + e;
      if (at >= lo - 1e-9 && at <= hi + 1e-9) out.push(Number((s * 10 ** e).toPrecision(3)));
    }
  }
  return out;
}

function widen(lo: number, hi: number): [number, number] {
  const flat = hi - lo < 1e-12 * Math.max(1, Math.abs(hi));
  const w = flat ? (Math.abs(hi) > 0 ? Math.abs(hi) * 0.05 : 0.5) : (hi - lo) * 0.05;
  return [lo - w, hi + w];
}

/**
 * The curve and the points on one pair of axes that hold them all: a measured point past the computed curve is
 * shown, not dropped. On a logarithmic axis what is at or below zero (the wall itself) has no place and is left out.
 */
export function overlayChart(x: readonly number[], y: readonly number[], sets: readonly PointSet[], options: OverlayOptions): OverlayChart {
  const { width, height, pad = LINE_PAD, logX = false, xUnits = "m" } = options;
  const x0 = pad.left;
  const y0 = pad.top;
  const x1 = Math.max(x0 + 1, width - pad.right);
  const y1 = Math.max(y0 + 1, height - pad.bottom);
  const usable = (px: number, py: number): boolean => Number.isFinite(px) && Number.isFinite(py) && (!logX || px > 0);
  const empty: OverlayChart = { x0, y0, x1, y1, d: "", xTicks: [], yTicks: [], unit: xUnits, points: sets.map(() => []) };
  let xLo = Infinity;
  let xHi = -Infinity;
  let yLo = Infinity;
  let yHi = -Infinity;
  for (const s of [{ x, y }, ...sets]) {
    s.x.forEach((px, i) => {
      const py = s.y[i] ?? Number.NaN;
      if (!usable(px, py)) return;
      xLo = Math.min(xLo, px);
      xHi = Math.max(xHi, px);
      yLo = Math.min(yLo, py);
      yHi = Math.max(yHi, py);
    });
  }
  if (!(xHi > xLo)) return empty;
  const { suffix, scale } = xUnits === "m" ? lengthUnitFor(Math.max(Math.abs(xLo), Math.abs(xHi))) : { suffix: xUnits, scale: 1 };
  const place = (v: number): number => (logX ? Math.log10(v / scale) : v / scale);
  const [lo, hi] = widen(yLo, yHi);
  const left = place(xLo);
  const right = place(xHi);
  const sx = (v: number): number => x0 + ((place(v) - left) / (right - left)) * (x1 - x0);
  const sy = (v: number): number => y1 - ((v - lo) / (hi - lo)) * (y1 - y0);
  let d = "";
  let pen = false;
  x.forEach((px, i) => {
    const py = y[i] ?? Number.NaN;
    if (!usable(px, py)) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${sx(px).toFixed(1)} ${sy(py).toFixed(1)}`;
    pen = true;
  });
  const points = sets.map((s) => s.x.flatMap((px, i) => (usable(px, s.y[i] ?? Number.NaN) ? [{ x: sx(px), y: sy(s.y[i]!) }] : [])));
  const xValues = logX ? logTicks(left, right) : niceTicks(left, right + (right - left) * 1e-6, Math.max(2, Math.floor((x1 - x0) / 60)));
  const xTicks = xValues.map((value) => ({ value, at: sx(value * scale), label: tickText(value) }));
  const yTicks = niceTicks(lo, hi, Math.max(2, Math.floor((y1 - y0) / 28))).map((value) => ({ value, at: sy(value), label: tickText(value) }));
  return { x0, y0, x1, y1, d, xTicks, yTicks, unit: suffix, points };
}

/** The x axis' label: `distance (mm)`, `y+`. */
export function axisLabel(name: string, unit: string): string {
  return unit === "" ? name : `${name} (${unit})`;
}

// ---------------------------------------------------------------------------------------------- the picture
export function escapeXml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** The ink of a plot on a page, whatever the window's theme. */
export const PAGE = { ink: "#111418", muted: "#4a5360", grid: "#d5dae1", font: "system-ui, Segoe UI, Arial, sans-serif" } as const;

export const FIGURE_WIDTH = 560;
export const FIGURE_HEIGHT = 340;

/** The plot as an SVG file's text, on a white page: title, axes, curve, points and, with points, a legend. */
export function figureSvg(figure: LineFigure, sets: readonly PointSet[], colour: string): string {
  const legendRow = sets.length > 0 ? 20 : 0;
  const chart = overlayChart(figure.x, figure.y, sets, { width: FIGURE_WIDTH, height: FIGURE_HEIGHT, pad: { left: 64, right: 18, top: 38 + legendRow, bottom: 48 }, logX: figure.logX, xUnits: figure.xUnits });
  const text = (x: number, y: number, anchor: string, size: number, fill: string, words: string, weight = 400): string =>
    `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${anchor}" font-size="${size}" font-weight="${weight}" fill="${fill}">${escapeXml(words)}</text>`;
  const out: string[] = [text(chart.x0, 22, "start", 13, PAGE.ink, figure.title, 600)];
  for (const t of chart.yTicks) {
    out.push(`<line x1="${chart.x0}" x2="${chart.x1}" y1="${t.at.toFixed(1)}" y2="${t.at.toFixed(1)}" stroke="${PAGE.grid}"/>`, text(chart.x0 - 6, t.at + 4, "end", 11, PAGE.muted, t.label));
  }
  for (const t of chart.xTicks) out.push(text(t.at, chart.y1 + 16, "middle", 11, PAGE.muted, t.label));
  out.push(`<path d="M${chart.x0} ${chart.y0}V${chart.y1}H${chart.x1}" fill="none" stroke="${PAGE.muted}"/>`);
  out.push(text((chart.x0 + chart.x1) / 2, FIGURE_HEIGHT - 10, "middle", 12, PAGE.ink, axisLabel(figure.xName, chart.unit)));
  out.push(`<path d="${chart.d}" fill="none" stroke="${escapeXml(colour)}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`);
  let at = chart.x0;
  const entry = (mark: string, words: string): void => {
    out.push(`<g transform="translate(${at.toFixed(0)} 40)">${mark}</g>`, text(at + 20, 44, "start", 11, PAGE.muted, words));
    at += 34 + words.length * 6.2;
  };
  if (sets.length > 0) entry(`<path d="M0 0H14" stroke="${escapeXml(colour)}" stroke-width="2"/>`, "Computed");
  sets.forEach((s, i) => {
    const c = PRINT_COLOURS[i % PRINT_COLOURS.length]!;
    for (const p of chart.points[i] ?? []) out.push(`<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3" fill="none" stroke="${c}" stroke-width="1.5"/>`);
    entry(`<circle cx="7" cy="0" r="3" fill="none" stroke="${c}" stroke-width="1.5"/>`, s.name);
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${FIGURE_WIDTH}" height="${FIGURE_HEIGHT}" viewBox="0 0 ${FIGURE_WIDTH} ${FIGURE_HEIGHT}" font-family="${PAGE.font}"><rect width="100%" height="100%" fill="#ffffff"/>${out.join("")}</svg>`;
}

// ---------------------------------------------------------------------------------------------- the difference
/** `results.reference_compare`'s answer. */
export interface Difference {
  points: number;
  outside: number;
  max: number | null;
  max_at: number | null;
  rms: number | null;
  mean: number | null;
  max_relative: number | null;
  rms_relative: number | null;
}

function short(v: number): string {
  return tickText(Number(v.toPrecision(3)));
}

/** `max 0.0088, RMS 0.0063 m/s` and the sentence behind it. */
export function differenceText(d: Difference, units: string): { text: string; tip: string } {
  const left = d.outside > 0 ? ` ${d.outside} point${d.outside === 1 ? " is" : "s are"} past the curve and left out.` : "";
  if (d.max === null || d.rms === null) return { text: "No point on the curve", tip: `No measured point lies within the computed curve.${left}` };
  const unit = units === "" ? "" : ` ${units}`;
  const share = d.max_relative === null || d.rms_relative === null ? "" : ` (${(100 * d.max_relative).toPrecision(2)} % and ${(100 * d.rms_relative).toPrecision(2)} % of the largest measured value)`;
  const bias = d.mean === null ? "" : ` On average the computed value is ${short(Math.abs(d.mean))}${unit} ${d.mean < 0 ? "below" : "above"}.`;
  return { text: `max ${short(d.max)}, RMS ${short(d.rms)}${unit}`, tip: `The largest and the root-mean-square difference, computed minus measured, at ${d.points} points${share}.${bias}${left}` };
}
