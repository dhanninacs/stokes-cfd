/**
 * Where the shown field is lowest and highest, as pure rules: which surfaces are asked about, when the answer is
 * out of date, and the words of the marks and the readout. The server finds the points (`results.extrema`, from the
 * run's cached point values); nothing is computed here. The asks are `extremesControl.ts`.
 *
 * **The answer is for the surfaces on screen**, the boundaries drawn and every slice shown. The run's own range can be
 * wider, because the fluid between them is not looked at, and `rangeNote` says so when it is.
 *
 * Import rule: no React, no store, no three.js.
 */
import { formatLength } from "../viewport/scale";
import { formatTick } from "./fieldsModel";
import { prettyUnits } from "./variablesModel";

/** One end as the server answers it. */
export interface ExtremeEnd {
  value: number;
  position: readonly [number, number, number];
  surface: string;
  surface_id: string;
  /** How many points share the value: above one, the place is the first of them. */
  points: number;
}

export interface ExtremesReply {
  run: string;
  field: string;
  units: string;
  surfaces: number;
  min: ExtremeEnd;
  max: ExtremeEnd;
}

export interface ExtremesState {
  /** The toggle. */
  on: boolean;
  phase: "idle" | "loading" | "ready" | "failed";
  data: ExtremesReply | null;
  /** Why there are no marks, in words, when `phase` is `failed`. */
  message: string;
}

export const NO_EXTREMES: ExtremesState = { on: false, phase: "idle", data: null, message: "" };

/** What is on screen, as `results.extrema` takes it; null when there is nothing to look at. */
export interface ExtremesAsk {
  run: string;
  field: string;
  surfaces: string[];
  planes: string[];
}

export function extremesAsk(run: string | null, field: string | null, patches: readonly string[], planes: readonly string[], midPlane: boolean): ExtremesAsk | null {
  if (run === null || field === null) return null;
  const surfaces = [...patches, ...(midPlane ? ["slice"] : [])];
  return surfaces.length === 0 && planes.length === 0 ? null : { run, field, surfaces, planes: [...planes] };
}

/** One text per question: the same one is not asked twice, and `seq` (a new read of the results) makes a new one. */
export function askKey(ask: ExtremesAsk | null, seq: number): string {
  return ask === null ? "" : JSON.stringify([ask.run, ask.field, ask.surfaces, ask.planes, seq]);
}

/** The reply, or null when it is not one. */
export function readExtremes(raw: unknown): ExtremesReply | null {
  const reply = raw as Partial<ExtremesReply> | null;
  const good = (end: ExtremeEnd | undefined): boolean => end !== undefined && Number.isFinite(end.value) && Array.isArray(end.position) && end.position.length === 3 && end.position.every((v) => Number.isFinite(v));
  return reply !== null && typeof reply === "object" && good(reply.min) && good(reply.max) ? (reply as ExtremesReply) : null;
}

/** "2.14 m/s", in the run's own units. */
export function valueText(value: number, units: string): string {
  const shown = prettyUnits(units);
  return shown === "" ? formatTick(value) : `${formatTick(value)} ${shown}`;
}

/** "x 12 mm, y 0, z -3 mm". */
export function placeText(position: readonly number[]): string {
  return ["x", "y", "z"].map((axis, i) => {
    const v = position[i] ?? 0;
    return `${axis} ${v === 0 ? "0" : `${v < 0 ? "-" : ""}${formatLength(Math.abs(v))}`}`;
  }).join(", ");
}

/** Where an end is, for the readout: the surface, and how many points share the value when several do. */
export function surfaceText(end: ExtremeEnd): string {
  const name = end.surface_id === "slice" ? "slice" : end.surface;
  return end.points > 1 ? `${name}, first of ${end.points}` : name;
}

/** A mark the viewport draws. */
export interface ExtremeMark {
  id: "min" | "max";
  label: string;
  caption: string;
  point: readonly [number, number, number];
}

export function marksOf(state: ExtremesState): ExtremeMark[] {
  if (!state.on || state.phase !== "ready" || state.data === null) return [];
  const { min, max, units } = state.data;
  return [
    { id: "min", label: valueText(min.value, units), caption: "Min", point: min.position },
    { id: "max", label: valueText(max.value, units), caption: "Max", point: max.position },
  ];
}

/** Said when the run's own range is wider than what the surfaces hold by more than a thousandth of it. */
export function rangeNote(data: ExtremesReply, run: { min: number; max: number } | null): string | null {
  if (run === null || !(run.max > run.min)) return null;
  const slack = 1e-3 * (run.max - run.min);
  if (run.min >= data.min.value - slack && run.max <= data.max.value + slack) return null;
  return `The whole run spans ${valueText(run.min, data.units)} to ${valueText(run.max, data.units)}: the rest is inside the fluid or on a hidden surface. Add a slice through it to mark it.`;
}
