/**
 * A ZIP file of already-compressed entries (PNGs), as bytes. The entries are stored, not deflated: a PNG does not
 * shrink, and storing needs no compressor. The layout is the ZIP application note's (PKWARE APPNOTE.TXT, sections
 * 4.3.7, 4.3.12 and 4.3.16): each entry's local header and data, then the central directory, then its end record. No
 * ZIP64, so the archive stays under 4 GB and 65,535 entries, which `zipStore` checks.
 *
 * Import rule: nothing. This loads in Node.
 */

export interface ZipEntry {
  /** A plain file name in ASCII; no folders. */
  name: string;
  data: Uint8Array;
}

const TABLE: Uint32Array = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

/** The CRC-32 of the ZIP and PNG formats. */
export function crc32(data: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < data.length; i++) c = TABLE[(c ^ data[i]!) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const LOCAL = 30;
const CENTRAL = 46;
const END = 22;

/** A date as the format keeps it: two-second steps from 1980. */
function dosTime(date: Date): { time: number; day: number } {
  const year = Math.min(2107, Math.max(1980, date.getFullYear()));
  return { time: (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1), day: ((year - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate() };
}

/** The archive in pieces, to hand to a `Blob` without one more copy of every picture. */
export function zipStore(entries: readonly ZipEntry[], date = new Date()): Uint8Array[] {
  const total = entries.reduce((n, e) => n + e.data.length + e.name.length * 2 + LOCAL + CENTRAL, END);
  if (entries.length > 0xffff || total > 0xffffffff) throw new Error("The frames are over 4 GB together. Choose fewer or smaller ones.");
  const { time, day } = dosTime(date);
  const out: Uint8Array[] = [];
  const directory: Uint8Array[] = [];
  let offset = 0;
  for (const entry of entries) {
    const name = new TextEncoder().encode(entry.name);
    const crc = crc32(entry.data);
    const local = new Uint8Array(LOCAL + name.length);
    const l = new DataView(local.buffer);
    l.setUint32(0, 0x04034b50, true);
    l.setUint16(4, 20, true); // the version needed: 2.0
    l.setUint16(10, time, true);
    l.setUint16(12, day, true);
    l.setUint32(14, crc, true);
    l.setUint32(18, entry.data.length, true);
    l.setUint32(22, entry.data.length, true);
    l.setUint16(26, name.length, true);
    local.set(name, LOCAL);
    const central = new Uint8Array(CENTRAL + name.length);
    const c = new DataView(central.buffer);
    c.setUint32(0, 0x02014b50, true);
    c.setUint16(4, 20, true);
    // From "version needed" to the name's length the two headers hold the same fields.
    central.set(local.subarray(4, LOCAL), 6);
    c.setUint32(42, offset, true);
    central.set(name, CENTRAL);
    out.push(local, entry.data);
    directory.push(central);
    offset += local.length + entry.data.length;
  }
  const end = new Uint8Array(END);
  const e = new DataView(end.buffer);
  e.setUint32(0, 0x06054b50, true);
  e.setUint16(8, entries.length, true);
  e.setUint16(10, entries.length, true);
  e.setUint32(12, directory.reduce((n, d) => n + d.length, 0), true);
  e.setUint32(16, offset, true);
  return [...out, ...directory, end];
}
