/** The min/max marks' rules: what is asked, when it is out of date, and the words, with units. */
import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { placeMarks } from "../viewport/markLayer";
import { NO_EXTREMES, askKey, extremesAsk, marksOf, placeText, rangeNote, readExtremes, surfaceText, valueText, type ExtremesReply } from "./extremesModel";

const REPLY: ExtremesReply = {
  run: "r_1",
  field: "U_mag",
  units: "m/s",
  surfaces: 2,
  min: { value: 0, position: [0, 0, 0], surface: "wall", surface_id: "n_1", points: 40 },
  max: { value: 2.14, position: [0.012, 0, -0.003], surface: "slice", surface_id: "slice", points: 1 },
};

describe("what is asked", () => {
  it("names the boundaries drawn, every slice, and the mid-plane by its word", () => {
    expect(extremesAsk("r", "p", ["n_1"], ["0,0,0,1,0,0"], false)).toEqual({ run: "r", field: "p", surfaces: ["n_1"], planes: ["0,0,0,1,0,0"] });
    expect(extremesAsk("r", "p", [], [], true)?.surfaces).toEqual(["slice"]);
  });

  it("asks nothing with no run, no field or nothing on screen", () => {
    expect(extremesAsk(null, "p", ["n"], [], false)).toBeNull();
    expect(extremesAsk("r", null, ["n"], [], false)).toBeNull();
    expect(extremesAsk("r", "p", [], [], true)).not.toBeNull();
    expect(extremesAsk("r", "p", [], [], false)).toBeNull();
  });

  it("is a new question for a new read of the results: another time of the same run", () => {
    const ask = extremesAsk("r", "p", ["n"], [], false);
    expect(askKey(ask, 1)).toBe(askKey(ask, 1));
    expect(askKey(ask, 1)).not.toBe(askKey(ask, 2));
    expect(askKey(null, 1)).toBe("");
  });
});

describe("the words", () => {
  it("gives the value its units and the place its lengths", () => {
    expect(valueText(2.14, "m2/s2")).toBe("2.14 m²/s²");
    expect(valueText(0.5, "")).toBe("0.5");
    expect(placeText([0.012, 0, -0.003])).toBe("x 12 mm, y 0, z -3 mm");
  });

  it("says when the place is one of many", () => {
    expect(surfaceText(REPLY.min)).toBe("wall, first of 40");
    expect(surfaceText(REPLY.max)).toBe("slice");
  });

  it("says when the run goes further than the surfaces on screen", () => {
    expect(rangeNote(REPLY, { min: 0, max: 3 })).toMatch(/whole run spans 0 m\/s to 3 m\/s/);
    expect(rangeNote(REPLY, { min: 0, max: 2.1401 })).toBeNull();
    expect(rangeNote(REPLY, null)).toBeNull();
  });
});

describe("the marks", () => {
  it("are the two ends while on and answered, and none otherwise", () => {
    expect(marksOf({ on: true, phase: "ready", data: REPLY, message: "" }).map((m) => [m.id, m.label, m.caption])).toEqual([["min", "0 m/s", "Min"], ["max", "2.14 m/s", "Max"]]);
    expect(marksOf({ on: false, phase: "ready", data: REPLY, message: "" })).toEqual([]);
    expect(marksOf({ ...NO_EXTREMES, on: true, phase: "loading" })).toEqual([]);
  });

  it("refuses a reply with no finite place", () => {
    expect(readExtremes(REPLY)).toBe(REPLY);
    expect(readExtremes({ ...REPLY, min: { ...REPLY.min, position: [0, Number.NaN, 0] } })).toBeNull();
    expect(readExtremes(null)).toBeNull();
  });

  it("puts a label above its dot, and none on a point behind the camera or off the view", () => {
    const camera = new THREE.PerspectiveCamera(50, 2, 0.1, 100);
    camera.position.set(0, 0, 5);
    camera.updateMatrixWorld();
    const mark = (id: string, point: [number, number, number]) => ({ id, label: "1", caption: "Max", point });
    const placed = placeMarks([mark("a", [0, 0, 0]), mark("b", [0, 0, 10]), mark("c", [50, 0, 0])], camera, 800, 400);
    expect(placed.map((p) => p.id)).toEqual(["a"]);
    expect(placed[0]!.x).toBeCloseTo(400);
    expect(placed[0]!.y).toBeCloseTo(174);
  });
});
