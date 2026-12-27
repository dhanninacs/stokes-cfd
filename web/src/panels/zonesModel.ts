/**
 * The body zones (heat, porous, rotating) as the pages show them: `zone.list`'s reply read into rows, what the Add
 * menu offers, and the text of a pressure-drop curve. Pure; the fits, the walls and the problems are the server's.
 */
import type { NodeSummary } from "../api/types";
import { outlineOf } from "./refineModel";

export type ZoneKind = "heat_source" | "porous_zone" | "rotating_zone" | "heat_exchanger";

export const ZONE_KINDS: readonly { kind: ZoneKind; label: string; tip: string }[] = [
  { kind: "heat_source", label: "Heat", tip: "Heat made in the body: a chip, a heater, a battery" },
  { kind: "porous_zone", label: "Porous", tip: "A resistance to the flow: a filter, a core, a bed" },
  { kind: "heat_exchanger", label: "Exchanger", tip: "A core that heats or cools the flow: a radiator, a condenser" },
  { kind: "rotating_zone", label: "Rotating", tip: "The flow solved turning with the walls inside: a fan, a pump" },
];

const KIND_LABEL: Readonly<Record<ZoneKind, string>> = { heat_source: "Heat", porous_zone: "Porous", rotating_zone: "Rotating", heat_exchanger: "Exchanger" };

export function isZoneType(type: string): type is ZoneKind {
  return type in KIND_LABEL;
}

export interface ZoneWall {
  patch: string;
  /** The boundary's id, or the word the server takes for faces in no boundary. */
  ref: string;
  state: "turns" | "still" | "partly";
}

/** A porous zone's coefficients worked out from its curve or plate. */
export interface ZoneFit {
  darcy: number;
  forchheimer: number;
  /** Velocity, pressure drop given, pressure drop fitted (SI). */
  points: [number, number, number][];
  maxError: number;
}

export interface Zone {
  id: string;
  name: string;
  kind: ZoneKind;
  bodyName: string;
  /** Laid inside another body's flow, rather than a whole region. */
  inside: boolean;
  /** The parameters its form shows, in order. */
  uses: string[];
  fit: ZoneFit | null;
  walls: ZoneWall[];
  problem: string;
  /** The segments that outline its body, six numbers each (metres). */
  outline: number[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readFit(value: unknown): ZoneFit | null {
  if (!isRecord(value) || typeof value.darcy !== "number" || typeof value.forchheimer !== "number") return null;
  const points = Array.isArray(value.points) ? value.points.filter((p): p is [number, number, number] => Array.isArray(p) && p.length === 3 && p.every((v) => typeof v === "number")) : [];
  return { darcy: value.darcy, forchheimer: value.forchheimer, points, maxError: typeof value.max_error === "number" ? value.max_error : 0 };
}

function readWalls(value: unknown): ZoneWall[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((wall): ZoneWall[] => {
    if (!isRecord(wall) || typeof wall.patch !== "string") return [];
    const state = wall.state === "turns" || wall.state === "partly" ? wall.state : "still";
    return [{ patch: wall.patch, ref: typeof wall.boundary === "string" ? wall.boundary : wall.patch, state }];
  });
}

/** `zone.list`'s reply as rows; anything that is not one is left out. */
export function readZones(reply: unknown): Zone[] {
  const list = isRecord(reply) && Array.isArray(reply.zones) ? reply.zones : [];
  return list.flatMap((entry): Zone[] => {
    if (!isRecord(entry) || typeof entry.id !== "string" || typeof entry.kind !== "string" || !isZoneType(entry.kind)) return [];
    const box = Array.isArray(entry.box) && entry.box.length === 6 ? entry.box : null;
    return [
      {
        id: entry.id,
        name: String(entry.name ?? ""),
        kind: entry.kind,
        bodyName: isRecord(entry.body) ? String(entry.body.name ?? "") : "",
        inside: entry.placement === "inside",
        uses: Array.isArray(entry.uses) ? entry.uses.filter((u): u is string => typeof u === "string") : [],
        fit: readFit(entry.fit),
        walls: readWalls(entry.walls),
        problem: String(entry.problem ?? ""),
        outline: box !== null ? outlineOf({ shape: "box", min: box.slice(0, 3), max: box.slice(3) }) : [],
      },
    ];
  });
}

/** A row's few words: what it is and where. */
export function zoneSummary(zone: Zone): string {
  return `${KIND_LABEL[zone.kind]} · ${zone.bodyName || "no body"}`;
}

/** A coefficient as a reader wants it: three figures. */
export function figure(value: number): string {
  if (value === 0) return "0";
  return Math.abs(value) >= 1e5 || Math.abs(value) < 1e-2 ? value.toExponential(2) : String(Number(value.toPrecision(3)));
}

/** The stored curve as the text it is edited in: a point a line. */
export function curveText(stored: unknown): string {
  if (!Array.isArray(stored)) return "";
  return stored.flatMap((p) => (Array.isArray(p) && p.length === 2 ? [`${p[0]}, ${p[1]}`] : [])).join("\n");
}

/** The typed curve as points, or what is wrong with a line. Commas, semicolons, tabs and spaces part the two numbers. */
export function parseCurve(text: string): { points: [number, number][]; error: string } {
  const points: [number, number][] = [];
  for (const [at, line] of text.split(/\r?\n/).entries()) {
    const cells = line.trim().split(/[\s,;]+/).filter((c) => c !== "");
    if (cells.length === 0) continue;
    const pair = cells.map(Number);
    if (pair.length !== 2 || !pair.every(Number.isFinite)) return { points: [], error: `Line ${at + 1} is not two numbers` };
    points.push([pair[0], pair[1]]);
  }
  return { points, error: "" };
}

/** The bodies a zone can be added to: every one in the simulation, the picked ones first. */
export function zoneBodies(bodies: readonly { id: string; name: string; role: string }[], picked: readonly string[]): { id: string; name: string }[] {
  const usable = bodies.filter((b) => b.role !== "left_out" && b.role !== "hole");
  const first = usable.filter((b) => picked.includes(b.id));
  return [...first, ...usable.filter((b) => !first.includes(b))].map(({ id, name }) => ({ id, name }));
}

/** The zone nodes under a region, for the tree's rows. */
export function zoneNodesOf(region: NodeSummary): NodeSummary[] {
  return region.children?.find((c) => c.name === "zones" && c.type === "group")?.children?.filter((c) => isZoneType(c.type)) ?? [];
}

/** The ids of the bodies zones name. One no region holds marks a volume inside the flow. */
export function zoneBodyIds(tree: NodeSummary | null): Set<string> {
  const regions = tree?.children?.find((c) => c.path === "/regions")?.children ?? [];
  return new Set(regions.flatMap((region) => zoneNodesOf(region).map((zone) => String(zone.params.body ?? ""))));
}
