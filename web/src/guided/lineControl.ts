/**
 * The plot over a line, the impure half (R5): the Line button, the two clicks, the `run.probe` ask with its retry,
 * and saving the CSV. The rules (what a click does to the line, the ask's params, the files' names) are
 * `panels/lineModel.ts`, pure and tested; this reads the stores, the scene and the server.
 *
 * **The clicks ride the probe's point pick** (`scene.setProbePick`, answered by `Viewport`'s `onProbe`): while a line
 * pick is armed (`line.phase` is `pickA` or `pickB`) `Viewport` hands the click here instead of running the
 * probe's own reading, so the two cannot both answer one press.
 *
 * **One ask at a time.** Every ask, clear and restart bumps `seq`, and an answer that finds its number out of date
 * is dropped, so a slow answer never draws over a line that was cleared or re-made.
 */
import { NO_FIELD, fieldLabel, fieldUnits } from "../panels/fieldsModel";
import {
  carryToPlane,
  curveColour,
  lineAsk,
  lineCsv,
  lineErrorPhase,
  lineFileName,
  lineStale,
  pickPoint,
  pressLine,
  pressWall,
  rayOnPlane,
  readLineReply,
  readWallReply,
  wallAsk,
  NO_LINE,
  type AxisPlane,
  type LineState,
} from "../panels/lineModel";
import { legendOf } from "../panels/legendModel";
import { figureSvg, lineFigure, wallCsv, type LineFigure, type PointSet } from "../panels/overlayChart";
import { useStore } from "../state/store";
import { download } from "../viewport/exportImage";
import { saveText, svgPng } from "../viewport/plotImage";
import type { PointHit } from "../viewport/scene";
import { lookContext } from "./looksControl";

/** How often a "preparing" answer is asked again, and how long for: the same bound as the single probe. */
const RETRIES = 40;
const RETRY_MS = 100;

let seq = 0;

function store() {
  return useStore.getState();
}

/** The plane the line lies in while the run's mid-plane slice is on, or null (the line is read on a patch). */
export function lineSlicePlane(): AxisPlane | null {
  const s = store();
  if (!s.results.view.slice || s.results.data?.slice !== true) return null;
  return lookContext().midPlane;
}

/** The Line button: starts a pick, or cancels the one waiting. Either way the probe's own pick is put away first. */
export function pressLineButton(): void {
  startPick(pressLine);
}

/** The Wall profile button, in the same way: one click on a wall. */
export function pressWallButton(): void {
  startPick(pressWall);
}

function startPick(press: (line: LineState) => LineState): void {
  const s = store();
  seq++;
  if (s.probePick) s.setProbePick(false);
  s.setMeasureMode(false);
  s.setLine(press(s.line));
}

/** A wall profile asked again to another length, metres; null for half way across. */
export function setWallLength(length: number | null): void {
  const { line } = store();
  if (line.kind !== "wall" || line.a === null || line.length === length) return;
  store().setLine({ ...line, length });
  void askLine();
}

/** Clear: the line, its plot and its markers go; the count stays. */
export function clearLine(): void {
  seq++;
  store().setLine({ ...NO_LINE, n: store().line.n });
}

/**
 * A click while a line pick is armed. `patchId` is the mesh patch the click met (null off the model). With the
 * mid-plane slice on, the click is carried to that plane along the camera ray and the line is read on the slice;
 * otherwise it is read on the patch under the FIRST click. A click that meets no meshed surface when one is needed
 * leaves the pick waiting, with a word.
 */
export function takeLinePick(hit: PointHit, patchId: string | null): void {
  const s = store();
  const line = s.line;
  if (line.phase === "pickWall") {
    if (patchId === null) {
      s.setLine({ ...line, message: "Click a wall of the mesh" });
      return;
    }
    s.setLine(pickPoint(line, [hit.point.x, hit.point.y, hit.point.z], patchId));
    void askLine();
    return;
  }
  if (line.phase !== "pickA" && line.phase !== "pickB") return;
  const plane = line.phase === "pickA" || line.patch === "slice" ? lineSlicePlane() : null;
  const raw = { point: [hit.point.x, hit.point.y, hit.point.z] as const, ray: hit.ray === undefined ? undefined : { origin: [hit.ray.origin.x, hit.ray.origin.y, hit.ray.origin.z] as const, direction: [hit.ray.direction.x, hit.ray.direction.y, hit.ray.direction.z] as const } };
  let point: readonly [number, number, number] = raw.point;
  let patch: string;
  if (line.phase === "pickA") {
    if (plane !== null) {
      patch = "slice";
      point = rayOnPlane(raw, plane);
    } else if (patchId !== null) {
      patch = patchId;
    } else {
      s.setLine({ ...line, message: "Click the meshed model" });
      return;
    }
  } else {
    patch = line.patch ?? "";
    if (patch === "slice" && plane !== null) point = rayOnPlane(raw, plane);
  }
  const next = pickPoint(line, point, patch);
  s.setLine(next);
  if (next.phase === "preparing") void askLine();
}

/** Asks `run.probe` for the line now on the store, retrying while the surface is prepared. */
export async function askLine(): Promise<void> {
  const mine = ++seq;
  const s = store();
  const field = s.results.view.field;
  const resultsSeq = s.results.seq;
  const line = s.line;
  const base = { ...line, field, seq: resultsSeq, along: [], values: [] };
  if (line.kind === "wall") {
    await askWall(mine, base, field);
    return;
  }
  const ask = field === NO_FIELD ? null : lineAsk(line, field);
  if (ask === null) {
    if (line.a !== null && line.b !== null) s.setLine({ ...base, phase: "failed", message: field === NO_FIELD ? "Pick a field first" : "No line" });
    return;
  }
  s.setLine({ ...base, phase: "preparing", message: "" });
  for (let attempt = 0; attempt < RETRIES; attempt++) {
    try {
      const reply = await store().execute("run.probe", ask);
      if (mine !== seq) return;
      const read = readLineReply(reply, ask.n);
      if (read === null) {
        store().setLine({ ...base, phase: "failed", message: "The answer was not about this line" });
        return;
      }
      store().setLine({ ...base, phase: "ready", along: read.along, values: read.values, message: "" });
      return;
    } catch (err) {
      if (mine !== seq) return;
      const raw = err as { code?: string; message?: string };
      // **The code may be nested** in the message, as the single probe finds: `post.triangulation_preparing` still means wait.
      const code = raw.code ?? (raw.message?.includes("post.triangulation_preparing") === true ? "post.triangulation_preparing" : null);
      const phase = lineErrorPhase(code);
      if (phase !== "preparing") {
        store().setLine({ ...base, phase, message: String(raw.message ?? err) });
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
    }
  }
  if (mine === seq) store().setLine({ ...base, phase: "failed", message: "The surface did not finish preparing" });
}

/** Asks `results.wall_profile`: one ask, since the host's cut is waited for by the command itself. */
async function askWall(mine: number, base: LineState, field: string): Promise<void> {
  const ask = field === NO_FIELD ? null : wallAsk(base, field);
  if (ask === null) {
    if (base.a !== null) store().setLine({ ...base, phase: "failed", message: "Pick a field first" });
    return;
  }
  store().setLine({ ...base, phase: "preparing", message: "" });
  try {
    const read = readWallReply(await store().execute("results.wall_profile", ask, { silent: true }));
    if (mine !== seq) return;
    store().setLine(read === null ? { ...base, phase: "failed", message: "The answer was not a profile" } : { ...store().line, ...read, field: base.field, seq: base.seq, phase: "ready", message: "" });
  } catch (err) {
    if (mine === seq) store().setLine({ ...base, phase: "failed", message: String((err as { message?: string }).message ?? err) });
  }
}

/**
 * The line follows what is on screen: a new field, or new results (another run, another time), asks again along the
 * same line; and with the line on the slice, a moved slice carries both ends to the new plane first. Called when
 * those change; does nothing for a line that is waiting on an answer.
 */
export function reconcileLine(): void {
  const s = store();
  let line: LineState = s.line;
  if (line.patch === "slice") {
    const plane = lineSlicePlane();
    if (plane !== null) {
      const carried = carryToPlane(line, plane);
      if (carried !== line) {
        s.setLine(carried);
        void askLine();
        return;
      }
    }
  }
  line = s.line;
  if (lineStale(line, s.results.view.field, s.results.seq)) void askLine();
}

// ---------------------------------------------------------------------------------------------- saving
function names(): { project: string; run: string; field: string } {
  const s = store();
  const run = s.run.runs.find((r) => r.id === s.results.run);
  return { project: s.project?.name ?? "", run: run?.name ?? s.results.run ?? "", field: s.line.field ?? s.results.view.field };
}

/** What the plot shows now and the curve's colour, or null while there is none. The report draws the same. */
export function currentFigure(): { figure: LineFigure; colour: string } | null {
  const s = store();
  const field = s.line.field;
  if (field === null) return null;
  const units = fieldUnits(s.results.data, field);
  const figure = lineFigure(s.line, fieldLabel(field, units), units);
  const legend = legendOf(s.results.view);
  return figure === null ? null : { figure, colour: curveColour(legend.map, legend.reverse) };
}

function fileName(extension: "csv" | "png" | "svg"): string {
  return lineFileName(names(), extension, store().line.kind === "wall" ? "wall-profile" : "line");
}

/** The line's CSV, through the host's save dialog when it has one, else a browser download. False when cancelled or refused. */
export async function saveLineCsv(): Promise<boolean> {
  const s = store();
  const { line } = s;
  if (line.phase !== "ready" || line.field === null) return false;
  const units = fieldUnits(s.results.data, line.field);
  return saveText(line.kind === "wall" ? wallCsv(line, units) : lineCsv(line.field, units, line.along, line.values), fileName("csv"), "Save the line's values");
}

/** The plot with its measured points as a PNG at 2x, a download (the host's writer takes text, not bytes). */
export async function saveLinePng(sets: readonly PointSet[]): Promise<boolean> {
  const now = currentFigure();
  if (now === null) return false;
  download(await svgPng(figureSvg(now.figure, sets, now.colour)), fileName("png"));
  return true;
}

/** The same plot as an SVG file. */
export async function saveLineSvg(sets: readonly PointSet[]): Promise<boolean> {
  const now = currentFigure();
  return now === null ? false : saveText(figureSvg(now.figure, sets, now.colour), fileName("svg"), "Save the plot", "svg");
}
