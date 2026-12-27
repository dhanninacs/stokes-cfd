/**
 * Field colours looked up per PIXEL. A field used to be coloured per vertex and the colours blended over each
 * triangle, so on a coarse mesh the picture showed colours the map does not have (a blend of blue and yellow is
 * grey, not green) and flat bands had saw-tooth edges. Now a vertex carries its place in the range, the graphics
 * card interpolates that, and the fragment shader (viewport/materials.ts) reads the colour from the table here.
 *
 * **The tint attribute stays the carrier** (RGBA8 per vertex, as the tag colours use), so batches, hidden faces and
 * re-applied tints need nothing new. A field's word is `[place high byte, place low byte, table row, FIELD_ALPHA]`:
 * the two bytes interpolate apart and add up to the interpolated 16-bit place, because the sum is linear. Alpha is
 * the marker: a tag's strength never uses FIELD_ALPHA (`tagAlpha`). A NaN is all zeros, "no colour".
 *
 * The row holds everything else: the map, its direction, the bands, the clip and the zero-centring of a diverging
 * map. It is made with the functions the legend uses, so the bar and the surface cannot be different maps. The
 * table reaches half a range past each end, for the values the range cuts off.
 *
 * Import rule: no three.js, no React, no DOM; this loads in Node.
 */
import { bandColor, colorOfFraction, colormapOf, spansZero, type BandRange, type Colormap, type ColormapId } from "./colormap";

/** Alpha of a vertex that holds a field's place and not a colour. */
export const FIELD_ALPHA = 254;
/** Texels of a row: 2048 is the widest every WebGL 2 device takes. Half of them are the range itself. */
export const LUT_WIDTH = 2048;
const CLIP_GRACE = 3 / LUT_WIDTH;
/** Looks held at once. Far more than are on screen; the one unused for longest is replaced. */
export const LUT_ROWS = 128;

export interface FieldLook {
  map?: Colormap | ColormapId;
  reverse?: boolean;
  /** 0 is smooth. */
  bands?: number;
  /** Values outside the range draw no colour. */
  clip?: boolean;
}

/** A tag's strength as an alpha byte that is never the field marker. */
export function tagAlpha(alpha: number): number {
  return alpha === FIELD_ALPHA ? 255 : alpha;
}

/** The table's place, 0..1, of a value a fraction `u` of the way through the range; half a range of margin at each end. */
export function placeOf(u: number): number {
  return Math.min(1, Math.max(0, (u + 0.5) / 2));
}

/** One row of the table: sRGB bytes and an alpha of 0 where nothing is drawn. */
export function lutRow(range: BandRange, look: FieldLook): Uint8Array {
  const out = new Uint8Array(LUT_WIDTH * 4);
  const bands = look.bands !== undefined && look.bands > 0 ? Math.min(Math.trunc(look.bands), 32) : 0;
  const reverse = look.reverse === true;
  for (let i = 0; i < LUT_WIDTH; i++) {
    const u = ((i + 0.5) / LUT_WIDTH) * 2 - 0.5;
    // A texel and a half of grace, so a value exactly at an end is not blended with the clipped side of it.
    const cut = look.clip === true && (u < -CLIP_GRACE || u > 1 + CLIP_GRACE);
    const inside = Math.min(1, Math.max(0, u));
    const [r, g, b] = bands > 0 ? bandColor(Math.min(bands - 1, Math.floor(inside * bands)), bands, look.map, reverse, range) : colorOfFraction(inside, look.map, reverse, range);
    out.set([Math.round(r), Math.round(g), Math.round(b), cut ? 0 : 255], i * 4);
  }
  return out;
}

/** What makes two rows the same. A range matters only through where zero falls in it, and only on a diverging map. */
function rowKey(range: BandRange, look: FieldLook): string {
  const map = colormapOf(look.map);
  const zero = spansZero(map, range.min, range.max) ? (-range.min / (range.max - range.min)).toFixed(4) : "";
  return `${map.id}|${look.reverse === true}|${look.bands ?? 0}|${look.clip === true}|${zero}`;
}

/** The table of every look in use, as one RGBA8 image the viewport uploads when `version` changes. */
export class FieldLut {
  readonly pixels = new Uint8Array(LUT_WIDTH * LUT_ROWS * 4);
  version = 0;
  /** Key to row, least recently used first. */
  private readonly rows = new Map<string, number>();

  /** The row of a look, made on first use. */
  row(range: BandRange, look: FieldLook): number {
    const key = rowKey(range, look);
    let row = this.rows.get(key);
    if (row !== undefined) {
      this.rows.delete(key);
      this.rows.set(key, row);
      return row;
    }
    if (this.rows.size < LUT_ROWS) row = this.rows.size;
    else {
      const [oldest, freed] = this.rows.entries().next().value as [string, number];
      this.rows.delete(oldest);
      row = freed;
    }
    this.rows.set(key, row);
    this.pixels.set(lutRow(range, look), row * LUT_WIDTH * 4);
    this.version++;
    return row;
  }
}

/** The one table: every scene reads the same rows, so a tint means the same wherever it is drawn. */
export const FIELD_LUT = new FieldLut();

/** The tint words of a field: one per value (see the module doc). A range with no width puts every value in its middle. */
export function encodeField(values: ArrayLike<number>, range: BandRange, look: FieldLook, lut: FieldLut = FIELD_LUT): Uint8Array {
  const out = new Uint8Array(values.length * 4);
  const row = lut.row(range, look);
  const span = range.max - range.min;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (Number.isNaN(v)) continue;
    const place = Math.round(placeOf(span > 0 ? (v - range.min) / span : 0.5) * 65535);
    out[i * 4] = place >> 8;
    out[i * 4 + 1] = place & 255;
    out[i * 4 + 2] = row;
    out[i * 4 + 3] = FIELD_ALPHA;
  }
  return out;
}

/** The colour a tint word draws, as the shader reads it: RGBA bytes, or the word itself for a plain colour. For tests and readouts. */
export function decodeTint(rgba: Uint8Array, vertex: number, lut: FieldLut = FIELD_LUT): [number, number, number, number] {
  const at = vertex * 4;
  if (rgba[at + 3] !== FIELD_ALPHA) return [rgba[at], rgba[at + 1], rgba[at + 2], rgba[at + 3]];
  const place = (rgba[at] * 256 + rgba[at + 1]) / 65535;
  const texel = Math.min(LUT_WIDTH - 1, Math.floor(place * LUT_WIDTH));
  const from = (rgba[at + 2] * LUT_WIDTH + texel) * 4;
  return [lut.pixels[from], lut.pixels[from + 1], lut.pixels[from + 2], lut.pixels[from + 3]];
}
