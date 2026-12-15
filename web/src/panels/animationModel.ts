/**
 * An animation of the results as a list of frames, decided before any is drawn: the times a transient run wrote, or
 * for any run a camera orbit, a slice sweeping through the model or an iso-surface whose value moves. Pure, so every
 * rule is tested in Node; `animationRun.ts` is the loop, `animationControl.ts` puts each frame on screen, and the
 * dialog only edits the settings.
 *
 * A time frame is always one the run wrote (nothing is made up between two), and an orbit of a whole turn leaves out
 * the last frame, which is the first again, so a looping player does not stutter.
 *
 * Import rule: no React, no store, no DOM.
 */
import { safeNamePart } from "./exportModel";
import { tickText } from "./lineModel";
import { formatMm } from "./sliceModel";
import { timeText } from "../guided/timeModel";

export type AnimationKind = "time" | "orbit" | "slice" | "iso";
export type AnimationOutput = "frames" | "video" | "both";
export type Axis = "x" | "y" | "z";

/** What the run and the scene offer. */
export interface AnimationSource {
  /** The written times of a transient run; empty for a steady one. */
  times: readonly number[];
  /** The model's box, or null before it is drawn. */
  bounds: { min: readonly [number, number, number]; max: readonly [number, number, number] } | null;
  /** The fields an iso-surface can be cut through, with their ranges. */
  isoFields: readonly { name: string; units: string; min: number; max: number }[];
}

export interface AnimationSettings {
  kind: AnimationKind;
  /** Frames a second of the video; the PNGs are numbered and have no rate. */
  rate: number;
  output: AnimationOutput;
  size: { w: number; h: number };
  background: "viewport" | "white";
  title: string;
  /** Time: the first and last written time by index, and every n-th between them. */
  fromIndex: number;
  toIndex: number;
  every: number;
  /** Orbit, slice and iso: how many frames. */
  count: number;
  degrees: number;
  axis: Axis;
  /** Slice: the ends of the sweep, as shares of the model's extent along the axis. */
  from: number;
  to: number;
  isoField: string;
  isoFrom: number;
  isoTo: number;
}

export type Frame =
  | { kind: "time"; time: number; label: string }
  | { kind: "orbit"; angle: number; label: string }
  | { kind: "slice"; axis: Axis; position: number; label: string }
  | { kind: "iso"; field: string; value: number; label: string };

export const RATES: readonly number[] = [5, 10, 15, 24, 30];
/** Even sides: a video encoder takes no odd ones. */
export const SIZES: readonly { w: number; h: number; label: string }[] = [
  { w: 1280, h: 720, label: "1280 × 720" },
  { w: 1920, h: 1080, label: "1920 × 1080" },
  { w: 1080, h: 1080, label: "1080 × 1080" },
];
export const MIN_FRAMES = 2;
/** More than this is minutes of drawing and gigabytes of pictures held until they are saved. */
export const MAX_FRAMES = 600;
/** A cut or a contour is made on the run's host, one a frame. */
export const MAX_CUT_FRAMES = 200;

export const KIND_WORDS: Record<AnimationKind, string> = { time: "Time", orbit: "Orbit", slice: "Slice", iso: "Iso" };

/** Why a kind cannot be made from this run, or null. */
export function kindBlocker(kind: AnimationKind, source: AnimationSource): string | null {
  if (kind === "time") return source.times.length < 2 ? "The run wrote its fields at one time only" : null;
  if (source.bounds === null) return "The model is not drawn yet";
  return kind === "iso" && source.isoFields.length === 0 ? "This run has no field to contour" : null;
}

/** What the dialog opens with: the times of a transient run, else an orbit. */
export function defaultSettings(source: AnimationSource): AnimationSettings {
  const field = source.isoFields.find((f) => f.name === "U_mag") ?? source.isoFields[0];
  const inset = field === undefined ? 0 : (field.max - field.min) * 0.1;
  return {
    kind: kindBlocker("time", source) === null ? "time" : "orbit",
    rate: 15,
    output: "both",
    size: { w: SIZES[0]!.w, h: SIZES[0]!.h },
    background: "white",
    title: "",
    fromIndex: 0,
    toIndex: Math.max(0, source.times.length - 1),
    every: 1,
    count: 60,
    degrees: 360,
    axis: longestAxis(source.bounds),
    from: 0.02,
    to: 0.98,
    isoField: field?.name ?? "",
    isoFrom: field === undefined ? 0 : field.min + inset,
    isoTo: field === undefined ? 0 : field.max - inset,
  };
}

function longestAxis(bounds: AnimationSource["bounds"]): Axis {
  if (bounds === null) return "x";
  const extents = [0, 1, 2].map((i) => bounds.max[i]! - bounds.min[i]!);
  return (["x", "y", "z"] as const)[extents.indexOf(Math.max(...extents))]!;
}

function spread(from: number, to: number, count: number): number[] {
  return Array.from({ length: count }, (_, i) => from + ((to - from) * i) / (count - 1));
}

/** The frames the settings ask for, or why they cannot be made. */
export function planFrames(settings: AnimationSettings, source: AnimationSource): { frames: Frame[] } | { error: string } {
  const blocked = kindBlocker(settings.kind, source);
  if (blocked !== null) return { error: blocked };
  if (settings.kind === "time") {
    const lo = Math.max(0, Math.min(settings.fromIndex, settings.toIndex));
    const hi = Math.min(source.times.length - 1, Math.max(settings.fromIndex, settings.toIndex));
    const every = Math.max(1, Math.round(settings.every));
    const times = source.times.slice(lo, hi + 1).filter((_, i) => i % every === 0);
    if (times.length < MIN_FRAMES) return { error: "Choose at least two times" };
    if (times.length > MAX_FRAMES) return { error: `${times.length} times; at most ${MAX_FRAMES}. Take every ${Math.ceil(times.length / MAX_FRAMES)}th` };
    return { frames: times.map((time) => ({ kind: "time", time, label: `t = ${timeText(time, false)}` })) };
  }
  const most = settings.kind === "orbit" ? MAX_FRAMES : MAX_CUT_FRAMES;
  const count = Math.round(settings.count);
  if (!(count >= MIN_FRAMES && count <= most)) return { error: `Frames: ${MIN_FRAMES} to ${most}` };
  if (settings.kind === "orbit") {
    if (!Number.isFinite(settings.degrees) || settings.degrees === 0) return { error: "Give an angle to turn through" };
    const whole = Math.abs(settings.degrees) % 360 === 0;
    return { frames: Array.from({ length: count }, (_, i) => ({ kind: "orbit", angle: (settings.degrees * i) / (whole ? count : count - 1), label: "" })) };
  }
  if (settings.kind === "slice") {
    const i = ["x", "y", "z"].indexOf(settings.axis);
    const lo = source.bounds!.min[i]!;
    const extent = source.bounds!.max[i]! - lo;
    if (!(extent > 0) || settings.from === settings.to) return { error: "The sweep has no length" };
    return { frames: spread(settings.from, settings.to, count).map((s) => ({ kind: "slice", axis: settings.axis, position: lo + s * extent, label: `${settings.axis} = ${formatMm(lo + s * extent)}` })) };
  }
  const field = source.isoFields.find((f) => f.name === settings.isoField);
  if (field === undefined) return { error: "Choose a field to contour" };
  const ends = [settings.isoFrom, settings.isoTo];
  if (!ends.every((v) => v >= field.min && v <= field.max) || ends[0] === ends[1]) return { error: `Two values from ${tickText(field.min)} to ${tickText(field.max)}` };
  return { frames: spread(settings.isoFrom, settings.isoTo, count).map((value) => ({ kind: "iso", field: field.name, value, label: `${field.name} = ${tickText(value)}${field.units === "" ? "" : ` ${field.units}`}` })) };
}

/** What a frame prints above the picture: the user's title and what the frame is of. */
export function frameTitle(title: string, label: string): string {
  return [title.trim(), label].filter((t) => t !== "").join("   ");
}

/** `<project>-<run>-orbit`: the files' common name. */
export function animationName(parts: { project: string; run: string }, kind: AnimationKind): string {
  return [safeNamePart(parts.project) || "stokes", safeNamePart(parts.run), kind === "time" ? "times" : kind].filter((p) => p !== "").join("-");
}

/** `name-0007.png`, with the digits the last frame needs (four at least), so a folder sorts in order. */
export function frameName(name: string, index: number, count: number): string {
  return `${name}-${String(index + 1).padStart(Math.max(4, String(count).length), "0")}.png`;
}

/** `60 frames, 4 s`: what the settings come to. */
export function lengthText(frames: number, rate: number): string {
  return `${frames} frames, ${Number((frames / rate).toPrecision(2))} s`;
}

export type V3 = readonly [number, number, number];

/** `v` turned about the unit vector `axis` by `degrees` (Rodrigues' rotation formula). */
export function turned(v: V3, axis: V3, degrees: number): [number, number, number] {
  const a = (degrees * Math.PI) / 180;
  const cos = Math.cos(a);
  const sin = Math.sin(a);
  const dot = (axis[0] * v[0] + axis[1] * v[1] + axis[2] * v[2]) * (1 - cos);
  const cross = [axis[1] * v[2] - axis[2] * v[1], axis[2] * v[0] - axis[0] * v[2], axis[0] * v[1] - axis[1] * v[0]] as const;
  return [0, 1, 2].map((i) => v[i]! * cos + cross[i]! * sin + axis[i]! * dot) as [number, number, number];
}
