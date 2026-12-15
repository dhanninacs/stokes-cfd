/**
 * The min/max marks' hands: the toggle, and the ask that keeps them true. While the toggle is on, one subscription
 * watches what is on screen (the field, the results read, the boundaries drawn, the slices) and asks
 * `results.extrema` again a moment after it changes; turning it off drops the subscription and the marks.
 *
 * Marks are never left over a picture they were not read from: a change clears them at once, and an answer to an
 * older question is dropped. View state only: no command is journaled and nothing is saved.
 */
import { create } from "zustand";
import { meshPatchName, meshPatchesOf } from "../state/meshPatches";
import { planeQuery } from "../state/slicePlane";
import { useStore, type StokesState } from "../state/store";
import { drawnInView, hiddenSet } from "../viewport/hiddenNodes";
import { NO_EXTREMES, askKey, extremesAsk, readExtremes, type ExtremesAsk, type ExtremesState } from "./extremesModel";
import { NO_FIELD } from "./fieldsModel";
import { visibleSlices } from "./sliceModel";

export const useExtremes = create<ExtremesState>(() => NO_EXTREMES);

/** A dragged slice moves many times a second; the ask waits for it to rest. */
const REST_MS = 350;

let stop: (() => void) | null = null;
let timer = 0;
/** The question on screen: an answer to any other is dropped. */
let current = "";

/** What is on screen in the Results stage, as the command takes it. */
export function askNow(s: StokesState): ExtremesAsk | null {
  const { data, view } = s.results;
  if (s.stage !== "Results" || data === null || view.field === NO_FIELD) return null;
  const hidden = hiddenSet(s);
  const entries = meshPatchesOf(s.tree);
  const names = new Set(entries.map(meshPatchName));
  const isolated = new Set(s.isolatedPatches);
  const isolating = s.isolatedPatches.some((name) => names.has(name));
  const patches = entries.filter((p) => p.visible && drawnInView(meshPatchName(p), hidden, isolated, isolating)).map((p) => p.id);
  const slices = visibleSlices(s.slices);
  const planes = slices.map((slice) => planeQuery(slice.plane)).filter((p): p is string => p !== null);
  return extremesAsk(data.run ?? null, view.field, patches, planes, slices.length === 0 && view.slice && data.slice === true);
}

async function ask(question: ExtremesAsk, key: string): Promise<void> {
  const client = useStore.getState().client;
  if (client === null) return;
  try {
    const data = readExtremes(await client.call("results.extrema", { ...question }));
    if (key !== current) return;
    useExtremes.setState(data === null ? { phase: "failed", data: null, message: "The answer could not be read" } : { phase: "ready", data, message: "" });
  } catch (err) {
    if (key === current) useExtremes.setState({ phase: "failed", data: null, message: (err as Error).message });
  }
}

function follow(s: StokesState): void {
  const question = askNow(s);
  const key = askKey(question, s.results.seq);
  if (key === current) return;
  current = key;
  window.clearTimeout(timer);
  useExtremes.setState({ phase: question === null ? "idle" : "loading", data: null, message: "" });
  if (question !== null) timer = window.setTimeout(() => void ask(question, key), REST_MS);
}

/** Mark the minimum and the maximum of the shown field, or take the marks away. */
export function setExtremes(on: boolean): void {
  if (on === useExtremes.getState().on) return;
  stop?.();
  stop = null;
  window.clearTimeout(timer);
  current = "";
  useExtremes.setState({ ...NO_EXTREMES, on });
  if (!on) return;
  stop = useStore.subscribe((s, before) => {
    // The store changes on every camera frame: only what the question reads is worth working it out again.
    const same = s.stage === before.stage && s.results === before.results && s.slices === before.slices && s.tree === before.tree && s.geometry === before.geometry && s.hiddenNodes === before.hiddenNodes && s.hiddenPatches === before.hiddenPatches && s.isolatedPatches === before.isolatedPatches;
    if (!same) follow(s);
  });
  follow(useStore.getState());
}

export function toggleExtremes(): void {
  setExtremes(!useExtremes.getState().on);
}
