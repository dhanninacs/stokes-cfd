import { describe, expect, it } from "vitest";
import { crc32, zipStore } from "./zip";

const bytes = (text: string): Uint8Array => new TextEncoder().encode(text);

describe("the stored ZIP", () => {
  it("has the check value every CRC-32 gives", () => {
    expect(crc32(bytes("123456789"))).toBe(0xcbf43926);
    expect(crc32(new Uint8Array(0))).toBe(0);
  });

  it("reads back from its own directory, entry by entry", () => {
    const parts = zipStore([{ name: "a-0001.png", data: bytes("first") }, { name: "a-0002.png", data: bytes("second one") }], new Date(2026, 11, 15, 10, 30, 8));
    const all = Buffer.concat(parts);
    const end = all.length - 22;
    expect(all.readUInt32LE(end)).toBe(0x06054b50);
    expect(all.readUInt16LE(end + 10)).toBe(2);
    let at = all.readUInt32LE(end + 16);
    expect(at + all.readUInt32LE(end + 12)).toBe(end);
    const read: [string, string][] = [];
    for (let i = 0; i < 2; i++) {
      expect(all.readUInt32LE(at)).toBe(0x02014b50);
      const size = all.readUInt32LE(at + 20);
      const name = all.subarray(at + 46, at + 46 + all.readUInt16LE(at + 28)).toString();
      const local = all.readUInt32LE(at + 42);
      expect(all.readUInt32LE(local)).toBe(0x04034b50);
      const data = all.subarray(local + 30 + name.length, local + 30 + name.length + size);
      expect(all.readUInt32LE(at + 16)).toBe(crc32(data));
      expect(all.readUInt16LE(at + 10)).toBe(0); // stored
      read.push([name, data.toString()]);
      at += 46 + name.length;
    }
    expect(read).toEqual([["a-0001.png", "first"], ["a-0002.png", "second one"]]);
  });
});
