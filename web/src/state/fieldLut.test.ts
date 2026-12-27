import { describe, expect, it } from "vitest";
import { bandColor, colorAtIn, steppedGradientCssFor, tintFor } from "./colormap";
import { FIELD_ALPHA, FieldLut, LUT_ROWS, decodeTint, encodeField, tagAlpha } from "./fieldLut";

const near = (a: readonly number[], b: readonly number[], within: number) => a.every((v, i) => Math.abs(v - b[i]) <= within);

/** The colour half way between two vertices, as the card interpolates the words and reads the table. */
function between(rgba: Uint8Array, lut: FieldLut, t: number): number[] {
  const place = (i: number) => rgba[i * 4] * 256 + rgba[i * 4 + 1];
  const mid = Math.round(place(0) * (1 - t) + place(1) * t);
  return decodeTint(new Uint8Array([mid >> 8, mid & 255, rgba[2], FIELD_ALPHA]), 0, lut).slice(0, 3);
}

describe("a field's tint words", () => {
  it("draw the colour the per-vertex tint gave, for smooth, reversed, banded and centred looks", () => {
    const values = [-1.8, -0.4, 0, 0.7, 2.9, 4];
    const range = { min: -2, max: 4 };
    for (const look of [{}, { map: "magma", reverse: true }, { map: "coolwarm" }, { map: "turbo", bands: 8 }, { map: "coolwarm", bands: 5 }] as const) {
      const lut = new FieldLut();
      const words = encodeField(values, range, look, lut);
      const { map, reverse, bands } = look as { map?: "magma"; reverse?: boolean; bands?: number };
      const old = tintFor(values, range.min, range.max, bands ?? 0, map, reverse ?? false);
      values.forEach((v, i) => expect(near(decodeTint(words, i, lut), Array.from(old.subarray(i * 4, i * 4 + 4)), 2), `${JSON.stringify(look)} at ${v}`).toBe(true));
    }
  });

  it("show the map's own colour between two vertices, not a blend of their colours", () => {
    const lut = new FieldLut();
    const mid = between(encodeField([0, 1], { min: 0, max: 1 }, { map: "turbo" }, lut), lut, 0.5);
    expect(near(mid, colorAtIn("turbo", 0.5), 2)).toBe(true);
    const ends = [colorAtIn("turbo", 0), colorAtIn("turbo", 1)];
    expect(near(mid, ends[0].map((v, k) => (v + ends[1][k]) / 2), 40)).toBe(false);
  });

  it("change band exactly at the band's edge inside a triangle", () => {
    const lut = new FieldLut();
    const words = encodeField([0, 1], { min: 0, max: 1 }, { bands: 4 }, lut);
    expect(near(between(words, lut, 0.49), bandColor(1, 4), 1)).toBe(true);
    expect(near(between(words, lut, 0.51), bandColor(2, 4), 1)).toBe(true);
  });

  it("clip draws nothing past an end and everything up to it; without clip the ends hold", () => {
    const lut = new FieldLut();
    const alpha = (clip: boolean) => [-1, 0, 0.5, 1, 9].map((_, i) => decodeTint(encodeField([-1, 0, 0.5, 1, 9], { min: 0, max: 1 }, { clip }, lut), i, lut)[3]);
    expect(alpha(true)).toEqual([0, 255, 255, 255, 0]);
    expect(alpha(false)).toEqual([255, 255, 255, 255, 255]);
  });

  it("a NaN has no word, and a range with no width is the middle of the map", () => {
    const lut = new FieldLut();
    const words = encodeField([Number.NaN, 3], { min: 3, max: 3 }, {}, lut);
    expect(Array.from(words.subarray(0, 4))).toEqual([0, 0, 0, 0]);
    expect(near(decodeTint(words, 1, lut).slice(0, 3), colorAtIn("viridis", 0.5), 2)).toBe(true);
  });
});

describe("the table", () => {
  it("keeps a look in one row, and a range only matters where a diverging map centres it", () => {
    const lut = new FieldLut();
    expect(lut.row({ min: 0, max: 1 }, { map: "magma" })).toBe(lut.row({ min: 5, max: 90 }, { map: "magma" }));
    expect(lut.row({ min: -1, max: 1 }, { map: "coolwarm" })).not.toBe(lut.row({ min: -1, max: 3 }, { map: "coolwarm" }));
    expect(lut.version).toBe(3);
  });

  it("gives up the row unused for longest when it is full", () => {
    const lut = new FieldLut();
    // Zero at another place of the range is another look of a diverging map.
    const look = (i: number) => lut.row({ min: -(i + 1), max: 199 - i }, { map: "coolwarm" });
    const first = look(0);
    const kept = lut.row({ min: 0, max: 1 }, {});
    for (let i = 1; i < LUT_ROWS - 1; i++) {
      look(i);
      expect(lut.row({ min: 0, max: 1 }, {})).toBe(kept);
    }
    expect(look(LUT_ROWS)).toBe(first);
    expect(lut.row({ min: 0, max: 1 }, {})).toBe(kept);
  });

  it("agrees with the legend's stepped bar", () => {
    const lut = new FieldLut();
    const [r, g, b] = decodeTint(encodeField([0.1], { min: 0, max: 1 }, { map: "plasma", bands: 6 }, lut), 0, lut);
    expect(steppedGradientCssFor("plasma", 6)).toContain(`rgb(${r} ${g} ${b})`);
  });
});

it("a tag's strength never reads as a field", () => {
  expect(tagAlpha(FIELD_ALPHA)).toBe(255);
  expect(tagAlpha(128)).toBe(128);
});
