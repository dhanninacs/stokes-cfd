/**
 * The colour maps of the results (T-218, R1): a registry of sequential and diverging maps, each a table of
 * sRGB stops. They are DATA palettes, like the selection palette: the one place in the interface where
 * colours are not theme tokens, because a field's colours mean values and must not change with the theme.
 * No dependency, no texture: the tint is an RGBA8 value per vertex and the legend is a CSS gradient built
 * from the same table, so the legend, the walls, the slice and the iso-surface can never be different maps.
 *
 * `viridis` is the default and the one that has always shipped: 32 samples of the polynomial fit of viridis by
 * M. Zucker (public domain), rounded to bytes; the ends land within 4 of 255 of viridis's own (68, 1, 84) and
 * (253, 231, 37). It is also exported under its old name `COLORMAP`, with `colorAt`, `gradientCss` and
 * `steppedGradientCss` meaning "the viridis one", so every reader written before the registry keeps working.
 * `magma`, `turbo` and `coolwarm` are short samples of the published maps (matplotlib / Google / Moreland), a
 * few more stops than the eye can tell from the originals when interpolated linearly; `greys` is ColorBrewer's.
 * `aurora`, `ember`, `ocean`, `iceburn` and `eclipse` are Stokes' own (rebuilt 2026-12-22 at even perceived steps).
 * Added 2026-11-25: the rest of matplotlib's uniform family (`inferno`, `plasma`), `cividis`, seaborn's `mako` and
 * `rocket`, and ColorBrewer's `bluered` (RdBu) and `spectral`, sampled the same way; `cvdSafe` marks the ones that
 * hold up under colour-vision deficiency.
 *
 * **A DIVERGING map is centred on zero when the range spans it** (`fractionIn`): a pressure of -20..+80 Pa
 * must not paint 0 Pa in the cool half just because the map's middle is at 30. The three-way split
 * min..0..max onto 0..0.5..1 keeps the neutral colour on the value that means "no difference", at the price
 * of a different colour-per-unit on each side - which the legend bar shows, because it is built the same way.
 *
 * Import rule: no React, no store, no DOM. This loads in Node.
 */

export type Rgb = readonly [number, number, number];

export type ColormapId =
  | "viridis"
  | "inferno"
  | "plasma"
  | "magma"
  | "cividis"
  | "mako"
  | "rocket"
  | "turbo"
  | "greys"
  | "aurora"
  | "ember"
  | "ocean"
  | "coolwarm"
  | "bluered"
  | "spectral"
  | "iceburn"
  | "eclipse";

export interface Colormap {
  id: ColormapId;
  /** One or two words, for a menu. */
  label: string;
  /** sRGB bytes, low to high, evenly spaced along the map. At least 5. */
  stops: readonly Rgb[];
  /** Has a neutral middle; centred on zero when a range spans it. */
  diverging: boolean;
  /** Reads the same to the common colour-vision deficiencies (the picker marks it). */
  cvdSafe?: boolean;
}

/** 32 sRGB stops, low to high, viridis-like. */
export const COLORMAP: readonly Rgb[] = [
  [71, 1, 85],
  [72, 13, 96],
  [72, 24, 107],
  [72, 36, 116],
  [71, 46, 124],
  [69, 56, 130],
  [67, 66, 135],
  [64, 76, 138],
  [60, 84, 140],
  [56, 93, 141],
  [51, 101, 142],
  [46, 109, 142],
  [42, 117, 142],
  [37, 125, 141],
  [34, 133, 141],
  [32, 140, 140],
  [31, 148, 138],
  [32, 156, 136],
  [34, 163, 134],
  [39, 171, 130],
  [47, 178, 125],
  [57, 185, 118],
  [70, 192, 110],
  [86, 199, 100],
  [104, 205, 89],
  [124, 210, 76],
  [146, 215, 62],
  [169, 219, 49],
  [192, 223, 38],
  [215, 226, 30],
  [235, 229, 27],
  [252, 231, 33],
];

/** `#rrggbb` stops as bytes: the tables below are written the way their sources publish them. */
function hexStops(hex: readonly string[]): Rgb[] {
  return hex.map((h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)] as const);
}

/** The registry, in the order a menu lists it: the default first, then the other sequential maps, then the diverging ones. */
export const COLORMAPS: Record<ColormapId, Colormap> = {
  viridis: { id: "viridis", label: "Viridis", stops: COLORMAP, diverging: false, cvdSafe: true },
  // The rest of matplotlib's perceptually uniform family (van der Walt and Smith, CC0), ten samples each.
  inferno: {
    id: "inferno",
    label: "Inferno",
    stops: hexStops(["#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925", "#fb9b06", "#f7d13d", "#fcffa4"]),
    diverging: false,
    cvdSafe: true,
  },
  plasma: {
    id: "plasma",
    label: "Plasma",
    stops: hexStops(["#0d0887", "#46039f", "#7201a8", "#9c179e", "#bd3786", "#d8576b", "#ed7953", "#fb9f3a", "#fdca26", "#f0f921"]),
    diverging: false,
    cvdSafe: true,
  },
  magma: {
    id: "magma",
    label: "Magma",
    stops: hexStops(["#000004", "#180f3d", "#440f76", "#721f81", "#9e2f7f", "#cd4071", "#f1605d", "#fd9567", "#fec98d", "#fcfdbf"]),
    diverging: false,
    cvdSafe: true,
  },
  // Cividis (Nuñez, Anderton and Renslow, 2018): built to look the same to viewers with and without red-green
  // colour-vision deficiency.
  cividis: {
    id: "cividis",
    label: "Cividis",
    stops: hexStops(["#00224e", "#123570", "#3b496c", "#575d6d", "#707173", "#8a8779", "#a69d75", "#c4b56c", "#e4cf5b", "#fee838"]),
    diverging: false,
    cvdSafe: true,
  },
  // Seaborn's mako and rocket (Waskom): uniform, and dark enough at the low end to stay apart from the light
  // grid of a figure.
  mako: {
    id: "mako",
    label: "Mako",
    stops: hexStops(["#0b0405", "#2e1e3b", "#413d7b", "#37659e", "#348fa7", "#40b7ad", "#8ad9b1", "#def5e5"]),
    diverging: false,
    cvdSafe: true,
  },
  rocket: {
    id: "rocket",
    label: "Rocket",
    stops: hexStops(["#03051a", "#36193e", "#701f57", "#ae1759", "#e13342", "#f37651", "#f6b48f", "#faebdd"]),
    diverging: false,
    cvdSafe: true,
  },
  turbo: {
    id: "turbo",
    label: "Turbo",
    stops: hexStops([
      "#30123b", "#4145ab", "#4675ed", "#39a2fc", "#1bcfd4", "#24eca6", "#61fc6c", "#a4fc3b",
      "#d1e834", "#f3c63a", "#fe9b2d", "#f36315", "#d93806", "#b11901", "#7a0403",
    ]),
    diverging: false,
  },
  greys: {
    id: "greys",
    label: "Greys",
    // ColorBrewer Greys, light to dark, without the pure white and pure black ends: a white low value vanishes
    // on a white figure and a black high value on the dark viewport.
    stops: hexStops(["#f0f0f0", "#d9d9d9", "#bdbdbd", "#969696", "#737373", "#525252", "#252525"]),
    diverging: false,
  },
  // The house maps. Each runs through a few chosen colours and is then sampled at equal steps of perceived
  // difference (arc length in OKLab), so one step of value looks the same size anywhere on the bar; the sequential
  // ones only ever get lighter. `colormap.test.ts` holds them to it.
  aurora: {
    id: "aurora",
    label: "Aurora",
    stops: hexStops([
      "#1a1446", "#1f205c", "#232d74", "#253a8b", "#264b9f", "#225ea9", "#1b71ab", "#1382a8", "#0c93a5",
      "#07a49e", "#19b395", "#3ac187", "#61cc72", "#8ad457", "#b4da48", "#dbde48", "#ffe04a",
    ]),
    diverging: false,
    cvdSafe: true,
  },
  ember: {
    id: "ember",
    label: "Ember",
    stops: hexStops([
      "#150c26", "#26103c", "#371254", "#4c1668", "#661b6d", "#7f1d69", "#991e62", "#b12659", "#c6324b",
      "#d94239", "#e7592b", "#ef7423", "#f38d2b", "#f7a743", "#fabf65", "#fbd787", "#fbeea6",
    ]),
    diverging: false,
    cvdSafe: true,
  },
  ocean: {
    id: "ocean",
    label: "Ocean",
    stops: hexStops([
      "#081c38", "#0b2b4f", "#0d3c68", "#0e4e7f", "#0e6292", "#1377a3", "#238cb3", "#37a1bf", "#52b5ca",
      "#75c8d5", "#9bd9e0", "#c0e8e9", "#e4f8f3",
    ]),
    diverging: false,
    cvdSafe: true,
  },
  coolwarm: {
    id: "coolwarm",
    label: "Cool-warm",
    // Moreland's cool-warm: blue, a light-grey middle, red.
    stops: hexStops(["#3b4cc0", "#5977e3", "#7b9ff9", "#9ebeff", "#c0d4f5", "#dddcdc", "#f2cbb7", "#f7ac8e", "#ee8468", "#d65244", "#b40426"]),
    diverging: true,
  },
  // ColorBrewer's RdBu and Spectral (Brewer), blue for the low end as a CFD reader expects.
  bluered: {
    id: "bluered",
    label: "Blue-red",
    stops: hexStops(["#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f7f7f7", "#fddbc7", "#f4a582", "#d6604d", "#b2182b"]),
    diverging: true,
    cvdSafe: true,
  },
  spectral: {
    id: "spectral",
    label: "Spectral",
    stops: hexStops(["#5e4fa2", "#3288bd", "#66c2a5", "#abdda4", "#e6f598", "#ffffbf", "#fee08b", "#fdae61", "#f46d43", "#d53e4f", "#9e0142"]),
    diverging: true,
  },
  iceburn: {
    id: "iceburn",
    label: "Ice-burn",
    stops: hexStops([
      "#134a72", "#17608c", "#1e77a6", "#368eba", "#55a5c8", "#76bbd2", "#9cd0db", "#c7e1e2", "#f3f1e8",
      "#f5dbad", "#f6c370", "#f4a346", "#f18136", "#e3602f", "#c8462d", "#ab322e", "#8e1b2c",
    ]),
    diverging: true,
    cvdSafe: true,
  },
  // Dark in the middle: on the dark viewport nothing happening recedes and both directions light up.
  eclipse: {
    id: "eclipse",
    label: "Eclipse",
    stops: hexStops([
      "#a6e3ff", "#7dc9f8", "#53afef", "#3392dc", "#2676c2", "#235ba0", "#224677", "#21334d", "#1d2026",
      "#47292a", "#722e2b", "#9c382d", "#c24b2f", "#e46739", "#f98c53", "#ffb578", "#ffdc9c",
    ]),
    diverging: true,
    cvdSafe: true,
  },
};

/** Every id, in menu order. */
export const COLORMAP_IDS: readonly ColormapId[] = [
  "viridis",
  "inferno",
  "plasma",
  "magma",
  "cividis",
  "mako",
  "rocket",
  "turbo",
  "greys",
  "aurora",
  "ember",
  "ocean",
  "coolwarm",
  "bluered",
  "spectral",
  "iceburn",
  "eclipse",
];

export const DEFAULT_COLORMAP: ColormapId = "viridis";

const VIRIDIS = COLORMAPS.viridis;

/**
 * The map a field gets when the user has chosen none, so a change of field changes the look and a picture says
 * what kind of quantity it shows. A signed quantity (a pressure, a component) gets a diverging map; anything
 * unknown gets viridis, as everything did before.
 */
export function autoMap(field: string | null | undefined): ColormapId {
  const name = field ?? "";
  if (/^(U|UMean)([_.]?[xyzXYZ])$|^vorticity[_.]?[xyzXYZ]$|^wallShearStress[_.]?[xyzXYZ]$/.test(name)) return "iceburn";
  if (/^(U|UMean)(_?mag)?$|^speed$|^velocity$/i.test(name)) return "aurora";
  if (/^p(_rgh|Mean|_static|_total)?$|pressure/i.test(name)) return "iceburn";
  if (/^T(Mean)?$|temperature/i.test(name)) return "ember";
  if (/^(k|epsilon|omega|nut|nuTilda|alphat)$/.test(name)) return "plasma";
  if (/^alpha\./.test(name)) return "ocean";
  if (/^wallShearStress/.test(name)) return "rocket";
  if (/^(vorticity|Q$)/.test(name)) return "magma";
  return DEFAULT_COLORMAP;
}

export function isColormapId(value: unknown): value is ColormapId {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(COLORMAPS, value);
}

/**
 * The map for an id, a map itself, or nothing. **Anything unknown is viridis**, not an error: the id comes from
 * view state that a saved view or a crafted document can fill with anything, and a figure in the default map is
 * a better answer than none.
 */
export function colormapOf(map?: Colormap | ColormapId | string | null): Colormap {
  if (map === undefined || map === null) return VIRIDIS;
  if (typeof map === "object") return map;
  return isColormapId(map) ? COLORMAPS[map] : VIRIDIS;
}

/** The map at `t` in 0..1 (clamped; NaN reads as 0), linear between the stops, as 0..255 floats; `reverse` reads it from the other end. */
export function colorAtIn(map: Colormap | ColormapId, t: number, reverse = false): [number, number, number] {
  const stops = colormapOf(map).stops;
  const clamped = Number.isFinite(t) ? Math.min(1, Math.max(0, t)) : 0;
  const x = reverse ? 1 - clamped : clamped;
  const scaled = x * (stops.length - 1);
  const low = Math.min(stops.length - 2, Math.floor(scaled));
  const f = scaled - low;
  const a = stops[low];
  const b = stops[low + 1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

/** The viridis map at `t` in 0..1: `colorAtIn` with the default map. */
export function colorAt(t: number): [number, number, number] {
  return colorAtIn(VIRIDIS, t);
}

/**
 * Where a value falls in a range, 0..1. A range with no width (every value the same) puts every value in the
 * middle instead of dividing by zero; a value outside the range is clamped to its end.
 */
export function fraction(value: number, min: number, max: number): number {
  if (!(max > min)) return 0.5;
  return Math.min(1, Math.max(0, (value - min) / (max - min)));
}

/** Whether a range is drawn centred on zero: a diverging map and a range with negative and positive values. */
export function spansZero(map: Colormap | ColormapId, min: number, max: number): boolean {
  return colormapOf(map).diverging && min < 0 && max > 0;
}

/**
 * Where a value falls ON THE MAP, 0..1. The same as `fraction` for a sequential map; for a diverging map
 * over a range that spans zero, `min..0..max` lands on `0..0.5..1`, so zero is the neutral colour whatever the
 * asymmetry of the range.
 */
export function fractionIn(map: Colormap | ColormapId, value: number, min: number, max: number): number {
  if (!spansZero(map, min, max)) return fraction(value, min, max);
  if (Number.isNaN(value)) return 0.5;
  if (value <= 0) return Math.max(0, 0.5 * (1 - value / min));
  return Math.min(1, 0.5 + (0.5 * value) / max);
}

/** The range the bands and levels are cut in, when the caller has one: it decides whether a diverging map is centred. */
export interface BandRange {
  min: number;
  max: number;
}

/**
 * Where on the map the value at `u` (0..1 of the way through the RANGE, linearly) is coloured: `u` itself, or
 * - for a diverging map over a range that spans zero - `u` carried through the zero-centring.
 */
function mapPosition(map: Colormap, u: number, range?: BandRange): number {
  if (range === undefined || !spansZero(map, range.min, range.max)) return u;
  return fractionIn(map, range.min + u * (range.max - range.min), range.min, range.max);
}

/** The colour of the value a fraction `u` (0..1) of the way through the range, smooth: 0..255 floats. */
export function colorOfFraction(u: number, map?: Colormap | ColormapId, reverse = false, range?: BandRange): [number, number, number] {
  const m = colormapOf(map);
  return colorAtIn(m, mapPosition(m, u, range), reverse);
}

function rounded(c: readonly number[]): [number, number, number] {
  return [Math.round(c[0]), Math.round(c[1]), Math.round(c[2])];
}

/**
 * The colour of band `band` of `bands` equal bands of the RANGE (its middle), as sRGB bytes: the fill of a
 * banded contour. **Bands are equal in value, not in map position**, to agree with `bandEdges` and the legend's
 * ticks; for a sequential map the two are the same thing.
 */
export function bandColor(band: number, bands: number, map?: Colormap | ColormapId, reverse = false, range?: BandRange): [number, number, number] {
  const m = colormapOf(map);
  return rounded(colorAtIn(m, mapPosition(m, (band + 0.5) / Math.max(1, bands), range), reverse));
}

/** The colour of contour line `level` (0-based) of the `bands - 1` lines between `bands` bands: the map at the boundary it draws, as sRGB bytes. */
export function levelColor(level: number, bands: number, map?: Colormap | ColormapId, reverse = false, range?: BandRange): [number, number, number] {
  const m = colormapOf(map);
  return rounded(colorAtIn(m, mapPosition(m, (level + 1) / Math.max(1, bands), range), reverse));
}

/** The band count a caller asked for, as one drawable: 0 (smooth) or 1..32. */
function bandsOf(bands: number): number {
  return Number.isFinite(bands) && bands > 0 ? Math.min(Math.trunc(bands), 32) : 0;
}

/**
 * The per-vertex tint for a field: RGBA8, one word per value, alpha 255. A `NaN` value gets alpha 0, so the
 * patch's own colour shows there and nothing is invented. The scene reads it as sRGB colour and strength
 * (`SceneManager.setSourceVertexTint`).
 *
 * `map` is the colour map (viridis when omitted) and `reverse` reads it from the other end. **A diverging map
 * over a range that spans zero is centred on zero** (`fractionIn`).
 */
export function tintFor(values: ArrayLike<number>, min: number, max: number, bands = 0, map?: Colormap | ColormapId, reverse = false, clip = false): Uint8Array {
  const out = new Uint8Array(values.length * 4);
  const m = colormapOf(map);
  /*
    **`bands` above zero draws FLAT steps instead of the smooth map** (claude-win2's results item 3),
    with each value coloured by the MIDDLE of the band it falls in - the same convention `bandColor`
    uses for a banded slice fill, so the walls and a cut agree. The band is found in VALUE space (equal
    value steps, like the legend's edges) and its middle is then put on the map, centred for a diverging one.
  */
  const n = bandsOf(bands);
  // Whether the map is centred on zero is a property of the map and the range, not of a value: decided once here,
  // not by `fractionIn`/`mapPosition` for each of a few hundred thousand vertices (the review of R1). `place` is
  // `fractionIn` with that decision made, so the result of every value is the one `fractionIn` gives.
  const centred = spansZero(m, min, max);
  const place = centred
    ? (v: number): number => (v <= 0 ? Math.max(0, 0.5 * (1 - v / min)) : Math.min(1, 0.5 + (0.5 * v) / max))
    : (v: number): number => fraction(v, min, max);
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (Number.isNaN(v)) continue; // the array is zeros: alpha 0
    // Clipped to the range: a value past an end keeps the surface's own colour (alpha 0), as a NaN does.
    if (clip && (v < min || v > max)) continue;
    let at: number;
    if (n === 0) at = place(v);
    else {
      const u = (Math.min(n - 1, Math.floor(fraction(v, min, max) * n)) + 0.5) / n;
      at = centred ? place(min + u * (max - min)) : u;
    }
    const [r, g, b] = colorAtIn(m, at, reverse);
    out[i * 4] = Math.round(r);
    out[i * 4 + 1] = Math.round(g);
    out[i * 4 + 2] = Math.round(b);
    out[i * 4 + 3] = 255;
  }
  return out;
}

/**
 * A CSS `linear-gradient` of the whole map from `from` (`"to top"`, `"to right"`), for the legend's bar.
 *
 * With a `range` that spans zero and a diverging map the stops are moved so the neutral colour sits where the
 * VALUE zero is on the bar (the bar is linear in value): the same centring the tint uses, or the legend would
 * disagree with the surface about which colour is zero.
 */
export function gradientCssFor(map?: Colormap | ColormapId, reverse = false, from = "to top", range?: BandRange): string {
  const m = colormapOf(map);
  const n = m.stops.length;
  const entries: string[] = [];
  if (range === undefined || !spansZero(m, range.min, range.max)) {
    for (let i = 0; i < n; i++) {
      const c = m.stops[reverse ? n - 1 - i : i];
      entries.push(`rgb(${c[0]} ${c[1]} ${c[2]}) ${((i / (n - 1)) * 100).toFixed(2)}%`);
    }
  } else {
    // The bar position of the value zero, 0..1 from the low end.
    const z = -range.min / (range.max - range.min);
    const ts = new Set<number>(m.stops.map((_, i) => i / (n - 1)));
    ts.add(0.5);
    for (const t of [...ts].sort((a, b) => a - b)) {
      const position = t <= 0.5 ? z * (t / 0.5) : z + (1 - z) * ((t - 0.5) / 0.5);
      const [r, g, b] = rounded(colorAtIn(m, t, reverse));
      entries.push(`rgb(${r} ${g} ${b}) ${(position * 100).toFixed(2)}%`);
    }
  }
  return `linear-gradient(${from}, ${entries.join(", ")})`;
}

/**
 * A CSS `linear-gradient` of `bands` FLAT steps - the legend's bar when the map is banded.
 *
 * **Hard stops, not a smooth ramp**: the bar must show what the model shows, and a gradient beside a
 * banded surface would be a legend that lies about its own colours. Each step is the band's middle colour,
 * the same one `bandColor` gives a banded slice fill.
 */
export function steppedGradientCssFor(map?: Colormap | ColormapId, bands = 0, reverse = false, from = "to top", range?: BandRange): string {
  const n = bandsOf(bands);
  if (n === 0) return gradientCssFor(map, reverse, from, range);
  const stops: string[] = [];
  for (let i = 0; i < n; i++) {
    // **`to top` means step 0 is at the BOTTOM**, which is where the range's minimum is drawn.
    const [r, g, b] = bandColor(i, n, map, reverse, range);
    const colour = `rgb(${r} ${g} ${b})`;
    const low = ((i / n) * 100).toFixed(3);
    const high = (((i + 1) / n) * 100).toFixed(3);
    stops.push(`${colour} ${low}%`, `${colour} ${high}%`);
  }
  return `linear-gradient(${from}, ${stops.join(", ")})`;
}

/** A CSS `linear-gradient` of the whole viridis map: `gradientCssFor` with the default map. */
export function gradientCss(from: string): string {
  return gradientCssFor(VIRIDIS, false, from);
}

/** A CSS `linear-gradient` of `bands` flat steps of the viridis map: `steppedGradientCssFor` with the default map. */
export function steppedGradientCss(from: string, bands: number): string {
  return steppedGradientCssFor(VIRIDIS, bands, false, from);
}
