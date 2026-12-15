import { describe, expect, it } from "vitest";
import { webm } from "./webm";

/** The elements of a file or of one element's content, as `[id, offset of the content, size]`. */
function read(data: Buffer, from = 0, to = data.length): { id: number; at: number; size: number; start: number }[] {
  const out = [];
  let at = from;
  while (at < to) {
    const start = at;
    const width = Math.clz32(data[at]!) - 23;
    const id = data.readUIntBE(at, width);
    at += width;
    expect(data[at]).toBe(1); // an eight-byte size
    const size = data.readUIntBE(at + 2, 6);
    at += 8;
    out.push({ id, at, size, start });
    at += size;
  }
  expect(at).toBe(to);
  return out;
}

const frame = (n: number, key = false) => ({ data: new Uint8Array([n, n, n]), key });

describe("the WebM container", () => {
  const frames = Array.from({ length: 25 }, (_, i) => frame(i, i % 10 === 0));
  const data = Buffer.concat(webm({ codec: "V_VP9", width: 1280, height: 720, rate: 10 }, frames));
  const [header, segment] = read(data);
  const parts = read(data, segment!.at, segment!.at + segment!.size);

  it("is a header and a segment with its info, track, index and clusters", () => {
    expect([header!.id, segment!.id]).toEqual([0x1a45dfa3, 0x18538067]);
    expect(parts.map((p) => p.id)).toEqual([0x1549a966, 0x1654ae6b, 0x1c53bb6b, 0x1f43b675, 0x1f43b675, 0x1f43b675]);
    const duration = read(data, parts[0]!.at, parts[0]!.at + parts[0]!.size).find((e) => e.id === 0x4489)!;
    expect(data.readDoubleBE(duration.at)).toBe(2500);
  });

  it("holds every frame once, in order, at its time", () => {
    const seen: [number, number][] = [];
    for (const cluster of parts.slice(3)) {
      const [time, ...blocks] = read(data, cluster.at, cluster.at + cluster.size);
      const start = data.readUInt32BE(time!.at);
      for (const [i, b] of blocks.entries()) {
        expect(data[b.at]).toBe(0x81);
        expect(data[b.at + 3]).toBe(i === 0 ? 0x80 : 0);
        seen.push([data[b.at + 4]!, start + data.readInt16BE(b.at + 1)]);
      }
    }
    expect(seen).toEqual(frames.map((_, i) => [i, i * 100]));
  });

  it("indexes each cluster where it is", () => {
    const places = read(data, parts[2]!.at, parts[2]!.at + parts[2]!.size).map((cue) => {
      const track = read(data, cue.at, cue.at + cue.size)[1]!;
      return Number(data.readBigUInt64BE(read(data, track.at, track.at + track.size)[1]!.at));
    });
    expect(places.map((p) => p + segment!.at)).toEqual(parts.slice(3).map((c) => c.start));
  });

  it("starts a new cluster before a block's 16-bit time runs out, and refuses a start that is not a key frame", () => {
    const slow = webm({ codec: "V_VP8", width: 2, height: 2, rate: 0.1 }, [frame(0, true), frame(1), frame(2), frame(3), frame(4)]);
    const all = Buffer.concat(slow);
    const seg = read(all)[1]!;
    expect(read(all, seg.at, seg.at + seg.size).filter((p) => p.id === 0x1f43b675)).toHaveLength(2);
    expect(() => webm({ codec: "V_VP9", width: 2, height: 2, rate: 1 }, [frame(0)])).toThrow();
  });
});
