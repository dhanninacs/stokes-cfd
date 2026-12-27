import { describe, expect, it } from "vitest";
import { leafName, shortPath } from "./FolderBrowser";

describe("a folder's path", () => {
  it("names the folder on either system", () => {
    expect(leafName("/srv/work/cases/")).toBe("cases");
    expect(leafName("D:\\runs\\cavity")).toBe("cavity");
    expect(leafName("C:\\")).toBe("C:");
  });
  it("keeps the end when it is shortened", () => {
    expect(shortPath("D:\\WSL\\stokes\\projects\\cavity")).toBe("…/projects/cavity");
    expect(shortPath("/srv/work")).toBe("/srv/work");
  });
});
