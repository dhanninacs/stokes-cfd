/**
 * The loop that makes an animation, apart from the stores, the camera and the DOM, so the order, Cancel and the
 * putting back are tested in Node. `animationControl.ts` hands in the real ones.
 *
 * Each frame is put on screen, waited for and drawn before the next is touched. **The view is put back whatever
 * happens** - the end, a cancel or a failure - and only then is the video encoded, which needs the frames and not the
 * scene. A video that cannot be made does not lose the frames: they are saved as PNGs and the answer says why.
 */
import type { AnimationOutput, Frame } from "./animationModel";

export interface AnimationDeps<Picture> {
  frames: readonly Frame[];
  output: AnimationOutput;
  /** Put a frame on screen and wait until it is drawn; rejects when it cannot be. */
  show(frame: Frame): Promise<void>;
  draw(frame: Frame): Promise<Picture>;
  /** Put the view back as it was before the first frame. */
  restore(): Promise<void>;
  /** Make and save the video; rejects when this window cannot. */
  record(pictures: readonly Picture[], onFrame: (done: number) => void): Promise<void>;
  saveFrames(pictures: readonly Picture[]): Promise<void>;
  cancelled(): boolean;
  onProgress(p: AnimationProgress): void;
}

export interface AnimationProgress {
  step: "drawing" | "recording" | "saving";
  done: number;
  total: number;
}

export interface AnimationResult {
  state: "done" | "cancelled";
  saved: { frames: boolean; video: boolean };
  /** Why there is no video though one was asked for, or "". */
  videoProblem: string;
}

const NOTHING: AnimationResult = { state: "cancelled", saved: { frames: false, video: false }, videoProblem: "" };

/** Make the animation. A cancel resolves with nothing saved; a frame that cannot be made rejects, with the view put back. */
export async function makeAnimation<Picture>(deps: AnimationDeps<Picture>): Promise<AnimationResult> {
  const total = deps.frames.length;
  const pictures: Picture[] = [];
  try {
    for (const frame of deps.frames) {
      if (deps.cancelled()) return NOTHING;
      deps.onProgress({ step: "drawing", done: pictures.length, total });
      await deps.show(frame);
      if (deps.cancelled()) return NOTHING;
      pictures.push(await deps.draw(frame));
    }
  } finally {
    await deps.restore();
  }
  const saved = { frames: false, video: false };
  let videoProblem = "";
  if (deps.output !== "frames") {
    deps.onProgress({ step: "recording", done: 0, total });
    try {
      await deps.record(pictures, (done) => deps.onProgress({ step: "recording", done, total }));
      saved.video = !deps.cancelled();
    } catch (err) {
      videoProblem = err instanceof Error ? err.message : "The video could not be made";
    }
  }
  if (deps.cancelled()) return NOTHING;
  if (deps.output !== "video" || !saved.video) {
    deps.onProgress({ step: "saving", done: total, total });
    await deps.saveFrames(pictures);
    saved.frames = true;
  }
  return { state: "done", saved, videoProblem };
}
