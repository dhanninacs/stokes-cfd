import { describe, expect, it } from "vitest";
import { hardwareChoices, readCheck, readStatus } from "./fastModel";

const NVIDIA = { id: "Vulkan:NVIDIA RTX", name: "NVIDIA RTX", kind: "DiscreteGPU", software: false };
const INTEL = { id: "Vulkan:Intel UHD", name: "Intel UHD", kind: "IntegratedGPU", software: false };
const WARP = { id: "D3D12:Microsoft Basic Render Driver", name: "Microsoft Basic Render Driver", kind: "CPU", software: true };

describe("Fast mode's hardware", () => {
  it("offers the default GPU first, the other GPUs by id, then the CPU", () => {
    const check = readCheck({ available: true, adapter: NVIDIA, devices: [NVIDIA, INTEL, WARP], default: "gpu" });
    expect(check.preferred).toBe("gpu");
    expect(hardwareChoices(check)).toEqual([
      { value: "gpu", label: "GPU · NVIDIA RTX" },
      { value: "Vulkan:Intel UHD", label: "Integrated GPU · Intel UHD" },
      { value: "cpu", label: "CPU · slower, keep the fidelity low" },
    ]);
  });

  it("offers the CPU alone, first, on a computer without a usable GPU", () => {
    const check = readCheck({ available: true, devices: [WARP], default: "cpu", gpu_error: { message: "this computer has no GPU" } });
    expect(check.ok).toBe(true);
    expect(check.gpu).toBeNull();
    expect(check.preferred).toBe("cpu");
    expect(check.gpuWhy).toBe("this computer has no GPU");
    expect(hardwareChoices(check)).toEqual([{ value: "cpu", label: "CPU · slower, keep the fidelity low" }]);
  });

  it("offers nothing when Fast mode cannot run, and reads an old server's answer", () => {
    const none = readCheck({ available: false, error: { message: "Fast mode is switched off" } });
    expect(none.ok).toBe(false);
    expect(none.why).toBe("Fast mode is switched off");
    expect(hardwareChoices(none)).toEqual([]);
    // A server from before the choice: its GPU, no list.
    const old = readCheck({ available: true, adapter: { name: "NVIDIA RTX" } });
    expect(hardwareChoices(old)).toEqual([{ value: "gpu", label: "GPU · NVIDIA RTX" }]);
    expect(old.preferred).toBe("gpu");
  });

  it("reads the device a run asked for and whether it runs on the CPU", () => {
    const onCpu = readStatus({ state: "running", device: "cpu", adapter: { ...WARP } });
    expect(onCpu.device).toBe("cpu");
    expect(onCpu.software).toBe(true);
    const plain = readStatus({ state: "running", adapter: { name: "NVIDIA RTX" } });
    expect(plain.device).toBe("gpu");
    expect(plain.software).toBe(false);
  });
});
