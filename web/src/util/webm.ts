/**
 * A WebM file around frames a browser has encoded (VP9 or VP8), as bytes. WebCodecs gives encoded frames and no file;
 * this writes the container: the Matroska elements of RFC 9559 that WebM allows (the WebM Project's container
 * guidelines), one video track, a cluster from each key frame, and an index so a player can seek.
 *
 * Every element is written with its size known, since all the frames are in memory. Times are whole milliseconds, the
 * format's usual scale.
 *
 * Import rule: nothing. This loads in Node.
 */
export interface EncodedFrame {
  data: Uint8Array;
  key: boolean;
}

export interface WebmTrack {
  codec: "V_VP9" | "V_VP8";
  width: number;
  height: number;
  /** Frames a second. */
  rate: number;
}

type Part = Uint8Array | Part[];

function flat(part: Part): Uint8Array[] {
  return part instanceof Uint8Array ? [part] : part.flatMap(flat);
}

function length(part: Part): number {
  return flat(part).reduce((n, p) => n + p.length, 0);
}

/** `value` in `width` bytes, the highest first. */
function unsigned(value: number, width: number): Uint8Array {
  const out = new Uint8Array(width);
  let rest = value;
  for (let i = width - 1; i >= 0; i--) {
    out[i] = rest % 256;
    rest = Math.floor(rest / 256);
  }
  return out;
}

/** An element: its id as written, its size in eight bytes (always allowed, and it needs no second pass), its content. */
function element(id: number, content: Part): Part {
  const ids = unsigned(id, id > 0xffffff ? 4 : id > 0xffff ? 3 : id > 0xff ? 2 : 1);
  const size = unsigned(length(content), 8);
  size[0] = 0x01;
  return [ids, size, content];
}

const uint = (id: number, value: number, width = 4): Part => element(id, unsigned(value, width));
const text = (id: number, value: string): Part => element(id, new TextEncoder().encode(value));

function float(id: number, value: number): Part {
  const out = new Uint8Array(8);
  new DataView(out.buffer).setFloat64(0, value);
  return element(id, out);
}

/** A block's time counts from its cluster's in 16 bits: 32 s at most, kept well under. */
const MAX_CLUSTER_MS = 30_000;

/** The file in pieces, to hand to a `Blob`. The first frame must be a key frame. */
export function webm(track: WebmTrack, frames: readonly EncodedFrame[]): Uint8Array[] {
  if (frames.length === 0 || !frames[0]!.key) throw new Error("A video starts with a key frame");
  const at = (i: number): number => Math.round((i * 1000) / track.rate);
  const header = element(0x1a45dfa3, [uint(0x4286, 1), uint(0x42f7, 1), uint(0x42f2, 4), uint(0x42f3, 8), text(0x4282, "webm"), uint(0x4287, 4), uint(0x4285, 2)]);
  const info = element(0x1549a966, [uint(0x2ad7b1, 1_000_000), float(0x4489, (frames.length * 1000) / track.rate), text(0x4d80, "Stokes"), text(0x5741, "Stokes")]);
  const video = element(0xe0, [uint(0xb0, track.width), uint(0xba, track.height)]);
  const tracks = element(0x1654ae6b, element(0xae, [uint(0xd7, 1), uint(0x73c5, 1), uint(0x83, 1), uint(0x9c, 0), text(0x86, track.codec), video]));

  const clusters: { start: number; blocks: Part[] }[] = [];
  frames.forEach((frame, i) => {
    const time = at(i);
    const open = clusters[clusters.length - 1];
    if (open === undefined || frame.key || time - open.start > MAX_CLUSTER_MS) clusters.push({ start: time, blocks: [] });
    const cluster = clusters[clusters.length - 1]!;
    // A simple block: the track (1, as a one-byte number), the time from the cluster's, and whether it is a key frame.
    const head = new Uint8Array([0x81, 0, 0, frame.key ? 0x80 : 0]);
    new DataView(head.buffer).setInt16(1, time - cluster.start);
    cluster.blocks.push(element(0xa3, [head, frame.data]));
  });
  const written = clusters.map((c) => element(0x1f43b675, [uint(0xe7, c.start), ...c.blocks]));
  // The index names each cluster's place from the segment's start, and comes before them: its own length does not
  // depend on the places, because every number in it has a fixed width.
  const index = (places: readonly number[]): Part => element(0x1c53bb6b, clusters.map((c, i) => element(0xbb, [uint(0xb3, c.start), element(0xb7, [uint(0xf7, 1), uint(0xf1, places[i]!, 8)])])));
  let place = length([info, tracks, index(clusters.map(() => 0))]);
  const places = written.map((c) => {
    const here = place;
    place += length(c);
    return here;
  });
  return flat([header, element(0x18538067, [info, tracks, index(places), written])]);
}
