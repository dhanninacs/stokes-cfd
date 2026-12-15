/**
 * A video from pictures with the browser's own encoder (WebCodecs' `VideoEncoder`, VP9 or VP8) in a WebM file
 * (`util/webm.ts`): no library, and no codec of our own.
 *
 * **Not `MediaRecorder`**: it records a canvas against the clock and drops what its encoder is not ready for, without
 * a word. Measured in Chrome 2026-12-15, 8 frames of 1280 x 720 at 15 a second gave a file with none of them. Here every
 * frame is encoded with the time it stands for, the count is checked at the end, and a window that is hidden or a
 * slow machine only takes longer.
 */
import { webm, type EncodedFrame, type WebmTrack } from "../util/webm";

interface Format {
  codec: string;
  name: WebmTrack["codec"];
}

/** VP9 profile 0, 8 bits, at a level that holds 1920 x 1080 at 30 a second; VP8 where there is no VP9. */
const FORMATS: readonly Format[] = [
  { codec: "vp09.00.40.08", name: "V_VP9" },
  { codec: "vp8", name: "V_VP8" },
];

/** Bits for each pixel of each frame: flat colours and thin lines smear at a camera's rate. */
const BITS_PER_PIXEL = 0.2;
const MAX_BITS = 40_000_000;
/** A key frame this often, seconds: where a player can jump to. */
const KEY_EVERY = 2;

function configOf(format: Format, size: { w: number; h: number }, rate: number): VideoEncoderConfig {
  return { codec: format.codec, width: size.w, height: size.h, framerate: rate, bitrate: Math.min(MAX_BITS, Math.max(2_000_000, Math.round(size.w * size.h * rate * BITS_PER_PIXEL))) };
}

async function formatFor(size: { w: number; h: number }, rate: number): Promise<Format | null> {
  if (typeof VideoEncoder === "undefined") return null;
  for (const format of FORMATS) {
    const answer = await VideoEncoder.isConfigSupported(configOf(format, size, rate)).catch(() => null);
    if (answer?.supported === true) return format;
  }
  return null;
}

/** Whether this window can encode a video of this size. */
export async function canEncodeVideo(size: { w: number; h: number }, rate: number): Promise<boolean> {
  return (await formatFor(size, rate)) !== null;
}

/** The pictures (all of one size) as a WebM at `rate` frames a second. Rejects with words when it cannot be made; null after a cancel. */
export async function encodeVideo(pictures: readonly Blob[], rate: number, cancelled: () => boolean, onFrame: (done: number) => void): Promise<Blob | null> {
  const first = await createImageBitmap(pictures[0]!);
  const size = { w: first.width, h: first.height };
  first.close();
  const format = await formatFor(size, rate);
  if (format === null) throw new Error("This window has no video encoder");
  const frames: EncodedFrame[] = [];
  let failure: Error | null = null;
  const encoder = new VideoEncoder({
    output: (chunk) => {
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      frames.push({ data, key: chunk.type === "key" });
      onFrame(frames.length);
    },
    error: (e) => (failure = e),
  });
  try {
    encoder.configure(configOf(format, size, rate));
    for (const [i, picture] of pictures.entries()) {
      if (cancelled()) return null;
      if (failure !== null) break;
      const image = await createImageBitmap(picture);
      const frame = new VideoFrame(image, { timestamp: Math.round((i * 1e6) / rate), duration: Math.round(1e6 / rate), alpha: "discard" });
      encoder.encode(frame, { keyFrame: i % Math.max(1, Math.round(rate * KEY_EVERY)) === 0 });
      frame.close();
      image.close();
      // The encoder holds the pictures it has not reached: a few at a time.
      while (encoder.encodeQueueSize > 4 && failure === null) await new Promise((resolve) => window.setTimeout(resolve, 5));
    }
    if (failure === null) await encoder.flush();
  } catch (e) {
    failure ??= e instanceof Error ? e : new Error(String(e));
  } finally {
    if (encoder.state !== "closed") encoder.close();
  }
  if (failure !== null) throw new Error(`The video encoder failed (${(failure as Error).message})`);
  if (frames.length !== pictures.length) throw new Error(`The video encoder gave ${frames.length} of ${pictures.length} frames`);
  return new Blob(webm({ codec: format.name, width: size.w, height: size.h, rate }, frames) as BlobPart[], { type: "video/webm" });
}
