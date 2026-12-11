import { describe, expect, it } from "vitest";
import { viscosityText } from "./words";

describe("viscosityText", () => {
  it("writes a liquid in millipascal-seconds and a gas in micropascal-seconds", () => {
    expect(viscosityText(0.000854)).toBe("0.854 mPa·s");
    expect(viscosityText(1.846e-5)).toBe("18.5 µPa·s");
  });

  it("keeps pascal-seconds for a thick fluid and for zero", () => {
    expect(viscosityText(1.41)).toBe("1.41 Pa·s");
    expect(viscosityText(0.25)).toBe("0.25 Pa·s");
    expect(viscosityText(0)).toBe("0 Pa·s");
  });

  it("switches prefix at 0.1 and 1e-4 Pa·s", () => {
    expect(viscosityText(0.0999)).toBe("99.9 mPa·s");
    expect(viscosityText(1e-4)).toBe("0.1 mPa·s");
    expect(viscosityText(9.99e-5)).toBe("99.9 µPa·s");
  });
});
