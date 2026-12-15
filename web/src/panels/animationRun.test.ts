import { describe, expect, it } from "vitest";
import type { AnimationOutput, Frame } from "./animationModel";
import { makeAnimation, type AnimationDeps } from "./animationRun";

const FRAMES: Frame[] = [0, 90, 180].map((angle) => ({ kind: "orbit", angle, label: "" }));

function harness(output: AnimationOutput, over: Partial<AnimationDeps<string>> = {}) {
  const log: string[] = [];
  const deps: AnimationDeps<string> = {
    frames: FRAMES,
    output,
    show: (f) => {
      log.push(`show ${f.kind === "orbit" ? f.angle : ""}`);
      return Promise.resolve();
    },
    draw: (f) => Promise.resolve(`p${f.kind === "orbit" ? f.angle : ""}`),
    restore: () => {
      log.push("restore");
      return Promise.resolve();
    },
    record: (pictures) => {
      log.push(`record ${pictures.join()}`);
      return Promise.resolve();
    },
    saveFrames: (pictures) => {
      log.push(`save ${pictures.join()}`);
      return Promise.resolve();
    },
    cancelled: () => false,
    onProgress: () => undefined,
    ...over,
  };
  return { log, run: () => makeAnimation(deps) };
}

describe("making an animation", () => {
  it("draws the frames in order, puts the view back, then records and saves", async () => {
    const { log, run } = harness("both");
    expect(await run()).toEqual({ state: "done", saved: { frames: true, video: true }, videoProblem: "" });
    expect(log).toEqual(["show 0", "show 90", "show 180", "restore", "record p0,p90,p180", "save p0,p90,p180"]);
  });

  it("saves only what was asked for", async () => {
    const video = harness("video");
    await video.run();
    expect(video.log.some((l) => l.startsWith("save"))).toBe(false);
    const pngs = harness("frames");
    await pngs.run();
    expect(pngs.log.some((l) => l.startsWith("record"))).toBe(false);
  });

  it("keeps the frames when the video cannot be made, and says why", async () => {
    const { log, run } = harness("video", { record: () => Promise.reject(new Error("no encoder")) });
    expect(await run()).toEqual({ state: "done", saved: { frames: true, video: false }, videoProblem: "no encoder" });
    expect(log.at(-1)).toBe("save p0,p90,p180");
  });

  it("puts the view back after a cancel and after a failure, and saves nothing", async () => {
    let asked = 0;
    const stopped = harness("both", { cancelled: () => ++asked > 3 });
    expect((await stopped.run()).state).toBe("cancelled");
    expect(stopped.log).toEqual(["show 0", "show 90", "restore"]);
    const failed = harness("both", { draw: () => Promise.reject(new Error("out of memory")) });
    await expect(failed.run()).rejects.toThrow("out of memory");
    expect(failed.log).toEqual(["show 0", "restore"]);
  });

  it("does not save frames when the recording is cancelled", async () => {
    let recording = false;
    const { log, run } = harness("both", {
      record: () => {
        recording = true;
        return Promise.resolve();
      },
      cancelled: () => recording,
    });
    expect((await run()).state).toBe("cancelled");
    expect(log.some((l) => l.startsWith("save"))).toBe(false);
  });
});
