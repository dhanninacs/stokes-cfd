import { describe, expect, it } from "vitest";
import { isQueueEvent, readQueue, rowsOf } from "./runQueueModel";

const entry = (id: string, state: string, kind = "run") => ({ id, label: id, kind, state, run: null, error: "" });

describe("the run queue's list", () => {
  it("shows nothing for a single run, which the card above already shows", () => {
    expect(rowsOf(readQueue({ running: [entry("a", "running")], waiting: [], done: [] }))).toEqual([]);
    expect(rowsOf(readQueue(null))).toEqual([]);
  });
  it("lists what solves, what waits with its place, and the last that ended", () => {
    const done = ["e", "f", "g", "h", "i"].map((id) => entry(id, "done_unconverged"));
    const rows = rowsOf(readQueue({ running: [entry("a", "running")], waiting: [entry("b", "waiting"), entry("c", "waiting"), {}], done }));
    expect(rows.map((r) => [r.id, r.place])).toEqual([["a", -1], ["b", 0], ["c", 1], ["e", -1], ["f", -1], ["g", -1], ["h", -1]]);
    expect(rows.at(-1)?.word).toBe("not converged");
  });
  it("shows a study that has the machine", () => {
    expect(rowsOf(readQueue({ running: [entry("s", "running", "study")], waiting: [], done: [] }))).toHaveLength(1);
  });
  it("is asked for again when a run starts, ends or moves", () => {
    expect(["run.queue_changed", "run.finished", "run.residual"].map(isQueueEvent)).toEqual([true, true, false]);
  });
});
