import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { droppedProject, locatedPaths, projectDigest, type DroppedFolder } from "./projectDrop";

const folder = (name: string, isDirectory = true): DroppedFolder => ({
  name,
  isDirectory,
  getFile: (path, _options, ok, failed) =>
    path === "project.json" && isDirectory ? ok({ file: (done: (f: unknown) => void) => done({ arrayBuffer: () => Promise.resolve(new TextEncoder().encode("{}").buffer) }) }) : failed(new Error("no file")),
});
const drop = (...entries: DroppedFolder[]): DataTransfer => ({ items: entries.map((e) => ({ webkitGetAsEntry: () => e })) }) as unknown as DataTransfer;

describe("a dropped project", () => {
  it("is one .stokes folder and nothing else", () => {
    expect(droppedProject(drop(folder("duct.stokes")))?.name).toBe("duct.stokes");
    expect(droppedProject(drop(folder("part.step", false)))).toBeNull();
    expect(droppedProject(drop(folder("cad")))).toBeNull();
    expect(droppedProject(drop(folder("a.stokes"), folder("b.stokes")))).toBeNull();
    expect(droppedProject(null)).toBeNull();
  });

  it("is told apart by the contents of its project file", async () => {
    expect(await projectDigest(folder("duct.stokes"))).toBe(createHash("sha256").update("{}").digest("hex"));
  });

  it("reads only paths from the answer", () => {
    expect(locatedPaths({ paths: ["/a", 3] })).toEqual(["/a"]);
    expect(locatedPaths(null)).toEqual([]);
  });
});
