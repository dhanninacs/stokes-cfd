import { describe, expect, it } from "vitest";
import { hostCheckLine, readHostCheck, readUsage, usageLine } from "./hostCheckModel";

describe("host.check and host.usage readers", () => {
  it("says a host without a GPU is ready for OpenFOAM, with what is missing", () => {
    const check = readHostCheck({
      host: "local",
      ready: true,
      gpu_ready: false,
      engines: [],
      gpus: [],
      missing: [{ id: "gpu", what: "no NVIDIA GPU was reported", fix: "Install the driver." }, { id: "x" }],
    });
    expect(check?.missing).toHaveLength(1);
    expect(hostCheckLine(check!)).toBe("Ready for OpenFOAM · no GPU engines");
  });

  it("names the GPU of a ready GPU host, and the first problem of one that is not ready", () => {
    expect(hostCheckLine(readHostCheck({ ready: true, gpu_ready: true, gpus: [{ name: "NVIDIA L4" }] })!)).toBe("Ready for OpenFOAM · GPU ready (L4)");
    expect(hostCheckLine(readHostCheck({ ready: false, missing: [{ id: "agent", what: "the agent did not answer" }] })!)).toBe("Not ready: the agent did not answer");
  });

  it("puts a host's usage in one line", () => {
    expect(usageLine(readUsage({ jobs_counted: 0 })!)).toBe("No jobs recorded");
    expect(usageLine(readUsage({ jobs_counted: 3, wall_hours: 2.25, gpu_hours: 0.05 })!)).toBe("3 jobs · 2.3 h · GPU 3 min");
  });
});
