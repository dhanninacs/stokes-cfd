import { describe, expect, it } from "vitest";
import { NO_LINE, pickPoint, pressLine, pressWall, readWallReply, wallAsk, lineStale, carryToPlane, lineFileName, type LineState } from "./lineModel";
import { differenceText, figureSvg, lineFigure, logTicks, overlayChart, wallCsv, type PointSet } from "./overlayChart";
import { lineSpecOf, lineSpecOfRaw, lineStateOf } from "./viewsModel";

const SET: PointSet = { id: "n_1", name: "PIV <1>", x: [0, 0.005, 0.02], y: [0, 1.2, 3] };
const PLUS = { yPlus: [0, 2, 20], uPlus: [0, 2, 12], frictionVelocity: 0.02 };
const WALL: LineState = { ...NO_LINE, kind: "wall", phase: "ready", a: [0, 0, 0], b: [0, 0.01, 0], patch: "n_9", field: "U_mag", along: [0, 0.005, 0.01], values: [0, 1, 2], plus: PLUS };

describe("the axes of a plot with measured points", () => {
  it("holds the points past the curve too", () => {
    const alone = overlayChart([0, 0.01], [0, 2], [], { width: 280, height: 132 });
    const both = overlayChart([0, 0.01], [0, 2], [SET], { width: 280, height: 132 });
    expect(alone.d.endsWith(`L${alone.x1.toFixed(1)} ${alone.d.split(" ").at(-1)}`)).toBe(true);
    expect(both.points[0]).toHaveLength(3);
    expect(both.points[0]![2]!.x).toBeCloseTo(both.x1);
    for (const p of both.points[0]!) expect(p.y >= both.y0 && p.y <= both.y1).toBe(true);
    expect(both.unit).toBe("mm");
  });

  it("has no place for the wall itself on a logarithmic axis", () => {
    const chart = overlayChart([0, 0.0001, 0.01], [0, 1, 2], [SET], { width: 280, height: 132, logX: true });
    expect(chart.d.startsWith(`M${chart.x0.toFixed(1)}`)).toBe(true);
    expect(chart.points[0]).toHaveLength(2);
    const at = chart.xTicks.map((t) => t.at);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    expect(logTicks(0, 3)).toEqual([1, 10, 100, 1000]);
    expect(logTicks(0, 1)).toEqual([1, 2, 5, 10]);
  });

  it("breaks the curve at a gap and draws nothing from nothing", () => {
    expect(overlayChart([0, 1, 2], [1, Number.NaN, 2], [], { width: 280, height: 132 }).d.match(/M/g)).toHaveLength(2);
    expect(overlayChart([], [], [], { width: 280, height: 132 }).d).toBe("");
  });

  it("writes a picture that stands alone, with the names escaped", () => {
    const svg = figureSvg(lineFigure(WALL, "|U|", "m/s")!, [SET], "rgb(1, 2, 3)");
    expect(svg).toContain("PIV &#60;1&#62;");
    expect(svg).toContain("from the wall (mm)");
    expect(svg).not.toContain("var(");
    expect(svg.match(/<circle/g)).toHaveLength(4); // three points and the legend's mark
  });
});

describe("a wall profile", () => {
  it("waits for one click on a wall and asks for the profile from there", () => {
    const picking = pressWall({ ...NO_LINE, logX: true });
    expect(picking).toMatchObject({ phase: "pickWall", kind: "wall", logX: true });
    expect(pressWall(picking).phase).toBe("idle");
    expect(pressLine(picking).phase).toBe("idle");
    const asked = pickPoint(picking, [1, 2, 3], "n_9");
    expect(asked.phase).toBe("preparing");
    expect(wallAsk(asked, "p")).toEqual({ patch: "n_9", field: "p", point: [1, 2, 3] });
    expect(wallAsk({ ...asked, length: 0.01 }, "p")).toMatchObject({ length: 0.01 });
    expect(lineStale({ ...asked, phase: "failed", field: "p" }, "U_mag", 0)).toBe(true);
    expect(carryToPlane(WALL, { axis: "y", offset: 5 })).toBe(WALL);
  });

  it("reads the answer, a missing value as a gap and no wall units with their reason", () => {
    const reply = { along: [0, 0.1], values: [1, null], point: [0, 0, 0], end: [0, 0.1, 0], plus: null, plus_why: "none here" };
    expect(readWallReply(reply)).toMatchObject({ values: [1, Number.NaN], plus: null, plusWhy: "none here", b: [0, 0.1, 0] });
    expect(readWallReply({ ...reply, plus: { y_plus: [0, 1], u_plus: [0, 1], friction_velocity: 0.1 } })?.plus?.yPlus).toEqual([0, 1]);
    for (const bad of [null, {}, { ...reply, end: [1] }, { ...reply, values: [1] }, { ...reply, along: ["a", 1] }]) expect(readWallReply(bad)).toBeNull();
  });

  it("plots the distance or the wall units, each with its own measured data", () => {
    expect(lineFigure(WALL, "|U|", "m/s")).toMatchObject({ plot: "wall", field: "U_mag", units: "m/s" });
    expect(lineFigure({ ...WALL, wallUnits: true }, "|U|", "m/s")).toMatchObject({ plot: "wall_plus", field: "u_plus", units: "", x: PLUS.yPlus });
    expect(lineFigure({ ...WALL, wallUnits: true, plus: null }, "|U|", "m/s")?.plot).toBe("wall");
    expect(lineFigure({ ...WALL, phase: "preparing" }, "|U|", "m/s")).toBeNull();
    expect(wallCsv(WALL, "m/s").split("\n").slice(0, 3)).toEqual(["distance_from_wall_m,U_mag[m/s],y_plus,u_plus", "0,0,0,0", "0.005,1,2,2"]);
    expect(lineFileName({ project: "d", run: "r", field: "p" }, "svg", "wall-profile")).toBe("d-r-p-wall-profile.svg");
  });

  it("is kept by a saved view and asked again to the same length", () => {
    const spec = lineSpecOf({ ...WALL, logX: true });
    expect(spec?.wall).toEqual({ logX: true, wallUnits: false });
    const back = lineStateOf(lineSpecOfRaw(JSON.parse(JSON.stringify(spec)))!);
    expect(back).toMatchObject({ kind: "wall", logX: true, length: 0.01, phase: "preparing" });
    expect(lineSpecOf({ ...WALL, kind: "line" })).not.toHaveProperty("wall");
  });
});

describe("the words of a difference", () => {
  it("gives the largest and the RMS with their unit, and the rest in the tooltip", () => {
    const said = differenceText({ points: 3, outside: 1, max: 0.00879, max_at: 0.009, rms: 0.00632, mean: -0.0059, max_relative: 0.056, rms_relative: 0.04 }, "m/s");
    expect(said.text).toBe("max 0.00879, RMS 0.00632 m/s");
    expect(said.tip).toContain("5.6 % and 4.0 %");
    expect(said.tip).toContain("below");
    expect(said.tip).toContain("1 point is past");
    expect(differenceText({ points: 0, outside: 2, max: null, max_at: null, rms: null, mean: null, max_relative: null, rms_relative: null }, "").text).toBe("No point on the curve");
  });
});
