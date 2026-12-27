/**
 * The wire contract of the results (T-216 server, T-218 front end), in ONE module: the command, the routes,
 * the defensive reader of the command's reply and the byte fetch. When the server's contract changes this is
 * the only file that has to.
 *
 * * `run.fields {run?}` answers `{run, time, fields: [{name, units, min, max, p01, p99, kinematic?}], slice: bool,
 *   slice_skipped?: int, surfaces: "ok" | "missing", two_d: bool, density: number | null}` from the server's cache only (it never reads the solver's files);
 * * `GET /api/results/field/{run}/{target}?field=<name>`: one field on one surface, `target` a `mesh_patch`
 *   node id or the word `slice` (the codec is `state/fieldCodec.ts`); 404 for an unknown run, patch or no
 *   cache, 400 for an unknown field;
 * * `GET /api/results/slice/{run}`: the slice as transport version 2, the payload a mesh patch route serves
 *   (`parseGeometry` reads it); `GET /api/results/slice-edges/{run}`: its cell edges in the edge codec
 *   (`parseMeshEdges`); 404 when the run has no slice.
 * * the same three routes take an optional `?plane=ox,oy,oz,nx,ny,nz` (metres): the cut at any plane, on demand
 *   (`state/slicePlane.ts` builds the text); the field route then reads `?plane=...&field=<name>`, its header
 *   range is still the run's global one. A plane that misses the model is 404 `results.slice_empty`, a plane
 *   not cut before on a run whose host is gone is 404 `results.host_unavailable`, a malformed one 400.
 *
 * Import rule: no React, no store, no DOM beyond `fetch`. Everything read from the wire is data: a missing
 * or mistyped field gives a neutral value, never an exception.
 */

import { planeQuery, type Plane } from "../state/slicePlane";

export const RESULTS_COMMANDS = {
  fields: "run.fields",
} as const;

/** The target of the slice's field route. */
export const SLICE_TARGET = "slice";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** One field the run has: its name, unit and range over the whole case. */
export interface FieldInfo {
  name: string;
  units: string;
  min: number;
  max: number;
  /**
   * The 1st and 99th percentile of the field, measured by the agent; absent from a cache written before it
   * measured them, and auto range is then min..max.
   */
  p01?: number;
  p99?: number;
  /** An incompressible pressure given in Pa: the solver's own p/rho, for a tooltip. */
  kinematic?: { units: string; min: number; max: number };
  /**
   * The field's range over EVERY time a transient run wrote (`run.time_ranges`, ADR-0022 addendum 2026-11-24), once
   * the server has worked it out: the legend's default for a run with several times, so a playback's frames share
   * one scale. Absent for a steady run, before it is ready, and from an older server.
   */
  allTimes?: { min: number; max: number; p01?: number; p99?: number; times: number };
}

/** A rigid turn of some of the mesh's patches: the surfaces drawn are the mesh's, from before it turned. */
export interface Turn {
  origin: [number, number, number];
  axis: [number, number, number];
  angle: number;
  patches: string[];
}

function turnOf(raw: unknown): Turn | null {
  if (!isRecord(raw) || !Array.isArray(raw.origin) || !Array.isArray(raw.axis) || !Array.isArray(raw.patches)) return null;
  const numbers = [...raw.origin, ...raw.axis, raw.angle].map(num);
  if (numbers.length !== 7 || numbers.some((n) => n === null)) return null;
  const [x, y, z, a, b, c, angle] = numbers as number[];
  return { origin: [x, y, z], axis: [a, b, c], angle, patches: raw.patches.filter((p): p is string => typeof p === "string") };
}

/** The reply of `run.fields`, trimmed to what the front end uses. */
export interface RunFields {
  run: string;
  time: number;
  fields: FieldInfo[];
  /** The run has a mid-plane slice. */
  slice: boolean;
  /**
   * How many cells the mid-plane slice could not draw (`slice_skipped`: cells VTK would not contour even after
   * the agent's tetrahedral re-cut). Absent when none, or from an older server.
   */
  sliceSkipped?: number;
  /** The mesh surfaces the fields are drawn on exist on the server. */
  surfaces: "ok" | "missing";
  /**
   * The mesh is one cell thick (it has an `empty` patch): the case is 2-D. Absent only from an older server; the
   * front end then guesses from the model's box.
   */
  twoD?: boolean;
  /** kg/m3, the density the run was started with: what its pressure in Pa was made from. Absent when not known. */
  density?: number;
  /** How far a sliding mesh had turned by then (right-handed, radians, metres) and the patches that turned with it. */
  turn?: Turn;
  /** Every time the run wrote fields at, ascending (a transient run's steps); absent from an older server. */
  times?: number[];
  /** Whether the ranges over every written time are there (`ready`), being worked out (`computing`) or not asked (`none`). */
  timeRanges?: "ready" | "computing" | "none";
}

function kinematicOf(raw: unknown): Pick<FieldInfo, "kinematic"> {
  if (!isRecord(raw)) return {};
  const min = num(raw.min);
  const max = num(raw.max);
  return min === null || max === null ? {} : { kinematic: { units: text(raw.units), min, max } };
}

/** `run.fields`' reply, or null for a payload that is not one (no run id). */
export function readRunFields(payload: unknown): RunFields | null {
  if (!isRecord(payload)) return null;
  const run = text(payload.run);
  if (run === "") return null;
  const fields: FieldInfo[] = [];
  if (Array.isArray(payload.fields)) {
    for (const f of payload.fields) {
      if (!isRecord(f) || text(f.name) === "") continue;
      const min = num(f.min);
      const max = num(f.max);
      if (min === null || max === null) continue;
      const p01 = num(f.p01);
      const p99 = num(f.p99);
      const all = isRecord(f.all_times) ? f.all_times : null;
      const aMin = num(all?.min);
      const aMax = num(all?.max);
      const aLow = num(all?.p01);
      const aHigh = num(all?.p99);
      const allTimes =
        aMin !== null && aMax !== null && aMin <= aMax
          ? { allTimes: { min: aMin, max: aMax, times: Math.max(0, Math.round(num(all?.times) ?? 0)), ...(aLow !== null && aHigh !== null ? { p01: aLow, p99: aHigh } : {}) } }
          : {};
      fields.push({ name: text(f.name), units: text(f.units), min, max, ...(p01 !== null && p99 !== null ? { p01, p99 } : {}), ...kinematicOf(f.kinematic), ...allTimes });
    }
  }
  const turn = turnOf(payload.turn);
  return {
    run,
    time: num(payload.time) ?? 0,
    fields,
    ...(turn !== null ? { turn } : {}),
    slice: payload.slice === true,
    ...((num(payload.slice_skipped) ?? 0) >= 1 ? { sliceSkipped: Math.floor(num(payload.slice_skipped) ?? 0) } : {}),
    surfaces: payload.surfaces === "missing" ? "missing" : "ok",
    ...(typeof payload.two_d === "boolean" ? { twoD: payload.two_d } : {}),
    ...((num(payload.density) ?? 0) > 0 ? { density: num(payload.density) ?? 0 } : {}),
    ...(Array.isArray(payload.times) ? { times: payload.times.map(num).filter((t): t is number => t !== null) } : {}),
    ...(payload.time_ranges === "ready" || payload.time_ranges === "computing" || payload.time_ranges === "none" ? { timeRanges: payload.time_ranges } : {}),
  };
}

/** The message of a refusal: the server's own words, or a plain one when it said none. */
export function refusalText(code: string, message: string): string {
  if (code === "run.no_results" || code === "run.not_ready") return message !== "" ? message : "The run has no results to show yet.";
  return message !== "" ? message : "The results could not be read.";
}

// ---------------------------------------------------------------------------------------------- routes
const ROUTE = "/api/results";

/** The route of one field on one surface. The pieces are encoded: a run id or a node id is data. */
export function fieldRoute(run: string, target: string, field: string): string {
  return `${ROUTE}/field/${encodeURIComponent(run)}/${encodeURIComponent(target)}?field=${encodeURIComponent(field)}`;
}

/** `plane=ox,oy,oz,nx,ny,nz` (the commas stay as they are), or "" for no plane: the run's own mid-plane. */
function planeParameter(plane: Plane | null): string | null {
  if (plane === null) return "";
  const text = planeQuery(plane);
  return text === null ? null : `plane=${text.replace(/[^0-9a-zA-Z.,\-]/g, encodeURIComponent)}`;
}

/** The route of the slice cut at `plane`, or of the run's own mid-plane without one. Null for a plane the server refuses (not finite, no normal). */
export function sliceRoute(run: string): string;
export function sliceRoute(run: string, plane: Plane | null): string | null;
export function sliceRoute(run: string, plane: Plane | null = null): string | null {
  const parameter = planeParameter(plane);
  return parameter === null ? null : `${ROUTE}/slice/${encodeURIComponent(run)}${parameter === "" ? "" : `?${parameter}`}`;
}

export function sliceEdgesRoute(run: string): string;
export function sliceEdgesRoute(run: string, plane: Plane | null): string | null;
export function sliceEdgesRoute(run: string, plane: Plane | null = null): string | null {
  const parameter = planeParameter(plane);
  return parameter === null ? null : `${ROUTE}/slice-edges/${encodeURIComponent(run)}${parameter === "" ? "" : `?${parameter}`}`;
}

/** The route of a field on the cut at `plane` (`plane` first, then `field`); the mid-plane's own with no plane, as `fieldRoute(run, SLICE_TARGET, field)`. */
export function sliceFieldRoute(run: string, plane: Plane | null, field: string): string | null {
  const parameter = planeParameter(plane);
  if (parameter === null) return null;
  return `${ROUTE}/field/${encodeURIComponent(run)}/${SLICE_TARGET}?${parameter === "" ? "" : `${parameter}&`}field=${encodeURIComponent(field)}`;
}

/** The codes the server gives a cut it cannot make (404 `results.slice_empty`, 404 `results.host_unavailable`, 400 `results.plane`). */
export const SLICE_CODES = {
  empty: "results.slice_empty",
  host: "results.host_unavailable",
  plane: "results.plane",
} as const;

/** What a cut route answered: the bytes, or why there are none. */
export type CutAnswer =
  | { kind: "ok"; bytes: ArrayBuffer }
  /** The plane misses the mesh (404 `results.slice_empty`). */
  | { kind: "empty" }
  /** The plane was not cut before and the run's host is gone (404 `results.host_unavailable`). */
  | { kind: "host" }
  /** Any other 404 or 400: the route has nothing for this run (an older server, no slice). */
  | { kind: "missing" };

/** The text of a refusal's body, whatever its shape (`{"detail": ...}`, `{"code": ...}` or plain text); "" when it cannot be read. */
async function bodyText(res: { text?: () => Promise<string> }): Promise<string> {
  try {
    return typeof res.text === "function" ? await res.text() : "";
  } catch {
    return "";
  }
}

/**
 * A cut route's bytes, with the refusals told apart: a plane that misses the model is not a missing slice.
 * The code is looked for anywhere in the refusal's body, so the server may carry it as `detail` or as `code`.
 * Any failure other than a 400 or 404 throws.
 */
export async function fetchCut(client: { apiBase: string; token: string }, route: string, signal?: AbortSignal): Promise<CutAnswer> {
  const res = await fetch(client.apiBase.replace(/\/$/, "") + route, { headers: { "X-Stokes-Token": client.token }, cache: "no-store", signal });
  if (res.status === 404 || res.status === 400) {
    const body = await bodyText(res);
    if (body.includes(SLICE_CODES.empty)) return { kind: "empty" };
    if (body.includes(SLICE_CODES.host)) return { kind: "host" };
    return { kind: "missing" };
  }
  if (!res.ok) throw new Error(`results: HTTP ${res.status}`);
  return { kind: "ok", bytes: await res.arrayBuffer() };
}

/**
 * The bytes of one of the routes above, with the token the client holds. A 404 (unknown run or patch, no
 * cache, no slice) and a 400 (a field the server does not have) are `null`: the surface keeps its own
 * colour, never zeros. Any other failure throws.
 */
export async function fetchResultBytes(client: { apiBase: string; token: string }, route: string, signal?: AbortSignal): Promise<ArrayBuffer | null> {
  const res = await fetch(client.apiBase.replace(/\/$/, "") + route, { headers: { "X-Stokes-Token": client.token }, cache: "no-store", signal });
  if (res.status === 404 || res.status === 400) return null;
  if (!res.ok) throw new Error(`results: HTTP ${res.status}`);
  return res.arrayBuffer();
}
