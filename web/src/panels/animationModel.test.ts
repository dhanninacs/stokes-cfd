import { describe, expect, it } from "vitest";
import { MAX_CUT_FRAMES, MAX_FRAMES, animationName, defaultSettings, frameName, frameTitle, kindBlocker, lengthText, planFrames, turned, type AnimationSettings, type AnimationSource, type Frame } from "./animationModel";

const SOURCE: AnimationSource = {
  times: [0.1, 0.2, 0.3, 0.4, 0.5],
  bounds: { min: [0, -0.01, 0], max: [0.2, 0.01, 0.01] },
  isoFields: [{ name: "p", units: "Pa", min: 0, max: 10 }, { name: "U_mag", units: "m/s", min: 0, max: 2 }],
};
const STEADY: AnimationSource = { ...SOURCE, times: [] };

function frames(over: Partial<AnimationSettings>, source = SOURCE): Frame[] {
  const plan = planFrames({ ...defaultSettings(source), ...over }, source);
  if ("error" in plan) throw new Error(plan.error);
  return plan.frames;
}

function refusal(over: Partial<AnimationSettings>, source = SOURCE): string {
  const plan = planFrames({ ...defaultSettings(source), ...over }, source);
  return "error" in plan ? plan.error : "";
}

describe("what an animation is made of", () => {
  it("opens on the times of a transient run and on an orbit of a steady one", () => {
    expect(defaultSettings(SOURCE).kind).toBe("time");
    const steady = defaultSettings(STEADY);
    expect(steady).toMatchObject({ kind: "orbit", axis: "x", isoField: "U_mag" });
    expect(steady.isoFrom).toBeCloseTo(0.2);
  });

  it("takes the written times in the range chosen, and none between them", () => {
    expect(frames({ kind: "time" }).map((f) => f.kind === "time" && f.time)).toEqual(SOURCE.times);
    expect(frames({ kind: "time", fromIndex: 4, toIndex: 0, every: 2 }).map((f) => f.label)).toEqual(["t = 0.1 s", "t = 0.3 s", "t = 0.5 s"]);
    expect(refusal({ kind: "time", fromIndex: 2, toIndex: 2 })).toContain("two times");
    const many = { ...SOURCE, times: Array.from({ length: 1500 }, (_, i) => (i + 1) / 10) };
    expect(refusal({ kind: "time", toIndex: 1499 }, many)).toContain("every 3th");
    expect(frames({ kind: "time", toIndex: 1499, every: 3 }, many)).toHaveLength(500);
  });

  it("leaves the first view out of the end of a whole turn, and ends on the angle of a part of one", () => {
    const whole = frames({ kind: "orbit", count: 4, degrees: 360 }).map((f) => f.kind === "orbit" && f.angle);
    expect(whole).toEqual([0, 90, 180, 270]);
    const part = frames({ kind: "orbit", count: 3, degrees: -90 }).map((f) => f.kind === "orbit" && f.angle);
    expect(part).toEqual([-0, -45, -90]);
    expect(refusal({ kind: "orbit", degrees: 0 })).not.toBe("");
  });

  it("sweeps a slice between two shares of the model and names where each is", () => {
    const made = frames({ kind: "slice", axis: "x", from: 0, to: 1, count: 3 });
    expect(made.map((f) => f.label)).toEqual(["x = 0 mm", "x = 100 mm", "x = 200 mm"]);
    expect(refusal({ kind: "slice", from: 0.5, to: 0.5 })).not.toBe("");
    expect(kindBlocker("slice", { ...SOURCE, bounds: null })).not.toBeNull();
  });

  it("moves an iso value inside the field's range only", () => {
    const made = frames({ kind: "iso", isoField: "p", isoFrom: 2, isoTo: 8, count: 3 });
    expect(made.map((f) => f.label)).toEqual(["p = 2 Pa", "p = 5 Pa", "p = 8 Pa"]);
    expect(refusal({ kind: "iso", isoField: "p", isoFrom: 2, isoTo: 11 })).toContain("0 to 10");
    expect(refusal({ kind: "iso" }, { ...SOURCE, isoFields: [] })).not.toBe("");
  });

  it("caps the frames, lower where each is a cut on the host", () => {
    expect(refusal({ kind: "orbit", count: MAX_FRAMES + 1 })).toContain(String(MAX_FRAMES));
    expect(refusal({ kind: "slice", count: MAX_CUT_FRAMES + 1 })).toContain(String(MAX_CUT_FRAMES));
    expect(refusal({ kind: "orbit", count: Number.NaN })).not.toBe("");
  });
});

describe("the files and the words", () => {
  it("numbers the frames so a folder sorts them", () => {
    const name = animationName({ project: "my duct", run: "run 1" }, "time");
    expect(name).toBe("my-duct-run-1-times");
    expect(frameName(name, 0, 60)).toBe("my-duct-run-1-times-0001.png");
    expect(frameName("a", 9999, 12345)).toBe("a-10000.png");
    expect(lengthText(60, 15)).toBe("60 frames, 4 s");
    expect(frameTitle(" Start-up ", "t = 1 s")).toBe("Start-up   t = 1 s");
    expect(frameTitle("", "")).toBe("");
  });

  it("turns a direction about an axis", () => {
    const quarter = turned([1, 0, 0], [0, 1, 0], 90);
    expect(quarter[0]).toBeCloseTo(0);
    expect(quarter[2]).toBeCloseTo(-1);
    const along = turned([0, 2, 0], [0, 1, 0], 33);
    expect(along[1]).toBeCloseTo(2);
  });
});
