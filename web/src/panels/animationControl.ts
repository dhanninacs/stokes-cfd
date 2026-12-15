/**
 * An animation's hands: put each frame on screen through the stores the Results controls write, wait for the layers,
 * draw it with the image export (legend, title and scale bar in every frame) and put everything back. The frames are
 * `animationModel.ts`, the loop `animationRun.ts`, the encoder `viewport/encodeVideo.ts`.
 *
 * **What is put back is the stores' own values**, taken before the first frame, not a saved view: the same slice list,
 * the same iso-surface and the same time come back, with the camera where it was.
 */
import { Vector3 } from "three";
import { runLooks } from "../guided/looksControl";
import { fixRangeForPlay, showTime } from "../guided/timeControl";
import { looksSteady, writtenTimes } from "../guided/timeModel";
import { anyLoading } from "../state/loadingState";
import { axisPlane } from "../state/slicePlane";
import { useStore } from "../state/store";
import { ExportMemoryError, download, exportImage } from "../viewport/exportImage";
import { encodeVideo } from "../viewport/encodeVideo";
import { currentScene, type SceneManager } from "../viewport/scene";
import { zipStore } from "../util/zip";
import { animationName, frameName, frameTitle, turned, type AnimationSettings, type AnimationSource, type Frame, type V3 } from "./animationModel";
import { makeAnimation, type AnimationProgress, type AnimationResult } from "./animationRun";
import { isoFields, isoKey } from "./isoModel";
import { SLICE_DEBOUNCE_MS, addAxisSlice, moveSlice, statusText, updateSlice, visibleSlices } from "./sliceModel";

const sleep = (ms: number): Promise<void> => new Promise((resolve) => window.setTimeout(resolve, ms));
/** A frame of the window, or a moment when the window is hidden and draws none. */
const frame = (): Promise<void> => Promise.race([new Promise<void>((resolve) => requestAnimationFrame(() => resolve())), sleep(250)]);

const POLL_MS = 40;
/** A cut on a busy host can wait its turn; past this the frame would be drawn without it, so the export stops instead. */
const FRAME_WAIT_MS = 120_000;

/** What this run and this window offer. */
export function animationSource(): AnimationSource {
  const { data } = useStore.getState().results;
  const times = writtenTimes(data?.times);
  return { times: looksSteady(times) ? [] : times, bounds: currentScene()?.modelBounds() ?? null, isoFields: isoFields(data) };
}

/** Wait until `there` holds and nothing is on its way, twice in a row, then for the picture to be drawn. */
async function settled(there: () => boolean, cancelled: () => boolean, what: string): Promise<void> {
  const started = Date.now();
  let quiet = 0;
  while (quiet < 2) {
    if (cancelled()) return;
    if (Date.now() - started > FRAME_WAIT_MS) throw new Error(`${what} did not arrive`);
    await sleep(POLL_MS);
    const s = useStore.getState();
    const loading = s.results.status === "loading" || anyLoading(s.loading) || s.streamlines.phase === "computing" || visibleSlices(s.slices).some((v) => s.slices.status[v.id]?.status === "loading");
    quiet = !loading && there() ? quiet + 1 : 0;
  }
  await frame();
  await frame();
}

/** Everything a frame may change, as it was; the function puts it back. */
function remember(scene: SceneManager, settings: AnimationSettings): () => Promise<void> {
  const s = useStore.getState();
  const before = { view: s.results.view, slices: s.slices, section: s.section, iso: s.iso };
  const time = s.results.data?.time ?? null;
  const run = s.results.data?.run ?? null;
  const camera = scene.rig.getState();
  return async () => {
    if (settings.kind === "iso") useStore.getState().setIso(before.iso);
    useStore.setState((live) => ({
      results: { ...live.results, view: before.view },
      ...(settings.kind === "slice" ? { slices: { ...before.slices, counter: live.slices.counter }, section: before.section } : {}),
    }));
    if (settings.kind === "time" && run !== null && time !== null && useStore.getState().results.data?.time !== time) {
      await showTime(run, time).catch((e: unknown) => useStore.getState().pushToast("error", `The time shown before could not be read again: ${e instanceof Error ? e.message : String(e)}`));
    }
    if (settings.kind !== "orbit") await settled(() => true, () => false, "The view").catch(() => undefined);
    scene.rig.restore(camera);
  };
}

/** A slice of the sweep's own, with the look of the first slice on screen when there is one; the others wait until the end (`remember`). */
function startSweep(settings: AnimationSettings, position: number): string {
  const { slices: before } = useStore.getState();
  const like = visibleSlices(before)[0];
  let slices = addAxisSlice({ ...before, list: [], status: {} }, settings.axis, position);
  const id = slices.list[0]!.id;
  if (like !== undefined) slices = updateSlice(slices, id, { field: like.field, fill: like.fill, edges: like.edges, lines: like.lines, bands: like.bands, levels: like.levels, lineColour: like.lineColour });
  useStore.setState((s) => ({ slices, results: { ...s.results, view: { ...s.results.view, slice: false } } }));
  return id;
}

/** Whether an iso-surface is on screen. */
function isoShown(): boolean {
  const { iso } = useStore.getState();
  return iso.visible && iso.surface !== null;
}

export interface AnimationHandle {
  result: Promise<AnimationResult>;
  cancel(): void;
}

/** Start the export; the handle cancels it. The result rejects with words for the user when a frame cannot be made. */
export function exportAnimation(settings: AnimationSettings, frames: readonly Frame[], onProgress: (p: AnimationProgress) => void): AnimationHandle {
  const scene = currentScene();
  if (scene === null) return { result: Promise.reject(new Error("Open the results first")), cancel: () => undefined };
  let stop = false;
  const cancelled = () => stop;
  const restore = remember(scene, settings);
  const start = scene.rig.getState();
  const up = (start.up ?? new Vector3(0, 1, 0)).clone().normalize();
  const s = useStore.getState();
  const run = s.results.data?.run ?? "";
  const name = animationName({ project: s.project?.name ?? "", run: s.run.runs.find((r) => r.id === run)?.name ?? run }, settings.kind);
  const picture = { scale: 1 as const, size: settings.size, background: settings.background, legend: true, scaleBar: true };
  let sweep = "";
  if (settings.kind === "time") fixRangeForPlay();

  const show = async (f: Frame): Promise<void> => {
    if (f.kind === "orbit") {
      scene.rig.restore({ ...start, dir: new Vector3(...turned(start.dir.toArray() as unknown as V3, up.toArray() as unknown as V3, f.angle)).normalize(), up });
      return;
    }
    // The camera is held: a time or a cut that arrives must not frame the model again.
    scene.rig.restore(start);
    if (f.kind === "time") {
      if (useStore.getState().results.data?.time !== f.time) await showTime(run, f.time);
      // An iso-surface on screen (the free surface) is cut again at the new time; a time without one draws none.
      if (isoShown()) await settled(() => useStore.getState().isoDrawn.state !== "loading", cancelled, "The surface at that time");
      await settled(() => true, cancelled, "The fields at that time");
    } else if (f.kind === "slice") {
      if (sweep === "") sweep = startSweep(settings, f.position);
      else useStore.setState((live) => ({ slices: moveSlice(live.slices, sweep, axisPlane(f.axis, f.position)) }));
      await sleep(SLICE_DEBOUNCE_MS + POLL_MS);
      await settled(
        () => {
          const cut = useStore.getState().slices.status[sweep];
          if (cut?.status === "error" || cut?.status === "host") throw new Error(`${f.label}: ${statusText(cut)}`);
          return cut?.status === "ready" || cut?.status === "empty";
        },
        cancelled,
        "A cut",
      );
    } else {
      let refused = "";
      runLooks([{ kind: "askIso", field: f.field, value: f.value }], (text, busy, tip) => {
        if (!busy && text !== "") refused = tip ?? text;
      });
      await settled(
        () => {
          if (refused !== "") throw new Error(refused);
          const { iso, isoDrawn } = useStore.getState();
          const surface = iso.surface;
          return surface !== null && surface.state === "ready" && Math.abs(surface.value - f.value) <= 1e-5 * Math.max(Math.abs(f.value), 1e-12) && isoDrawn.state === "shown" && isoDrawn.key === isoKey(surface);
        },
        cancelled,
        "An iso-surface",
      );
    }
  };

  const result = makeAnimation<Blob>({
    frames,
    output: settings.output,
    show,
    draw: async (f) => {
      const made = await exportImage(scene, { ...picture, title: frameTitle(settings.title, f.label) });
      return made.blob;
    },
    restore,
    record: async (pictures, onFrame) => {
      const video = await encodeVideo(pictures, settings.rate, cancelled, onFrame);
      if (video !== null) download(video, `${name}.webm`);
    },
    saveFrames: async (pictures) => {
      const entries = [];
      for (const [i, p] of pictures.entries()) entries.push({ name: frameName(name, i, pictures.length), data: new Uint8Array(await p.arrayBuffer()) });
      download(new Blob(zipStore(entries) as BlobPart[], { type: "application/zip" }), `${name}-frames.zip`);
    },
    cancelled,
    onProgress,
  });
  return { result, cancel: () => (stop = true) };
}

/** A failure in words. */
export function animationError(err: unknown): string {
  return err instanceof ExportMemoryError || err instanceof Error ? err.message : "The animation could not be made";
}
