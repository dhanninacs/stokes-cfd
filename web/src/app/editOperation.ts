/**
 * "Edit sketch" and "Edit <operation>" for a body (review finding B3, first step): the way back from
 * a body in the viewport to the operation that made it. Double-clicking a body, the top entry of its
 * context menu and the first button of its context toolbar all go through `editBody`.
 *
 * A drawn sketch opens in the sketcher; any other operation is selected, so its page opens in
 * Details with the fields that drive the body, where a change rebuilds it.
 */
import type { NodeSummary } from "../api/types";
import { findNode, useStore, type Combine } from "../state/store";
import { pickAsMembers } from "../state/tagMembers";
import { useModelMode } from "./modelMode";
import { implicitTitle, isSketchOperation } from "../state/implicitFields";
import { operationOf } from "../panels/bodySteps";
import { mapEntries } from "../panels/compoundValues";
import { isDrawnSketch } from "../sketch/drawnSketch";
import { parseStored } from "../sketch/bindings";
import { originOf, planeOfFace } from "../direct/plane";
import type { SketchTool } from "./createEntries";

/** What editing a body opens: its operation and the words for the entry. */
export interface BodyEdit {
  op: NodeSummary;
  /** "Edit sketch", "Edit cylinder", "Edit move". */
  label: string;
  /** True when it opens the sketcher. */
  sketch: boolean;
}

/** The edit a body offers, or null for an imported body (or one whose operation is gone). */
export function bodyEdit(tree: NodeSummary | null, partId: string): BodyEdit | null {
  const op = operationOf(tree, partId);
  if (op === null) return null;
  if (isDrawnSketch(op)) return { op, label: "Edit sketch", sketch: true };
  // A named profile (a rectangle pulled from the card) is edited on its page, where its sizes are.
  if (isSketchOperation(op.type) && implicitTitle(op.type, op.params as Record<string, unknown>)?.startsWith("Sketch") !== false) return { op, label: "Edit sketch", sketch: false };
  // "Edit schwarz P lattice" ran out of the card beside its own title: the pattern is on the page.
  if (op.type === "implicit_lattice") return { op, label: "Edit lattice", sketch: false };
  const title = implicitTitle(op.type, op.params as Record<string, unknown>);
  const word = title ?? op.name;
  return { op, label: `Edit ${word.charAt(0).toLowerCase()}${word.slice(1)}`, sketch: false };
}

const PLANES = new Set(["xy", "yz", "zx"]);

/** Opens what made the body: the sketcher on its drawn sketch, else the operation's page. False when there is none. */
export function editBody(partId: string): boolean {
  const s = useStore.getState();
  const edit = bodyEdit(s.tree, partId);
  if (edit === null) return false;
  if (edit.sketch) {
    const params = edit.op.params as Record<string, unknown>;
    const plane = typeof params.plane === "string" && PLANES.has(params.plane) ? (params.plane as "xy" | "yz" | "zx") : "xy";
    const { entities, bindings } = parseStored(params.entities);
    const dimensions = Object.fromEntries(mapEntries(params, undefined, "dimensions").map((e) => [e.name, e.text]));
    s.openSketch({ opId: edit.op.id, plane, entities, bindings, dimensions, tool: "select", origin: originOf(params.origin) });
    return true;
  }
  s.select(edit.op.id);
  return true;
}

/**
 * Opens the sketcher on a new sketch, with `tool` chosen when the ribbon's Line, Rectangle… asked for one.
 * In Solid mode it is drawn on the picked flat face, and knows the picked bodies so Finish can join or cut;
 * `combine` is what Finish starts out set to.
 */
export function startSketch(tool?: SketchTool, combine?: Combine): void {
  const s = useStore.getState();
  const chosen = tool === undefined ? {} : { tool };
  const wanted = combine === undefined ? {} : { combine };
  if (useModelMode.getState().mode === "implicit") {
    s.openSketch({ opId: null, plane: "xy", entities: [], ...chosen });
    return;
  }
  const faces = s.pickMode === "face" ? (pickAsMembers(s.picked, "face")?.members ?? []) : [];
  const parts = [...new Set([...faces.map((m) => m.part), ...s.picked.bodies])];
  const bodies = parts.filter((id) => {
    const node = findNode(s.tree, id);
    return node?.type === "part" && node.params.family !== "implicit" && node.params.family !== "mesh";
  });
  // The display mesh is in single precision: the origin is rounded to 0.01 µm so it reads as it was typed.
  const face = faces.length === 1 ? oneFace(faces[0]!) : null;
  if (face === null || !bodies.includes(face.part)) {
    s.openSketch({ opId: null, plane: "xy", entities: [], solid: { bodies, outward: 0, ...wanted }, ...chosen });
    return;
  }
  void s
    .execute("geometry.faces", { part: face.part, offset: face.id, limit: 1 })
    .then((reply) => {
      const at = (reply as { faces?: Array<{ centroid: [number, number, number]; normal: number[] }> }).faces?.[0];
      const found = at === undefined ? null : planeOfFace(at.normal);
      if (at === undefined || found === null) {
        s.pushToast("info", "A sketch lies on a flat face square to an axis; this one is not, so choose a plane");
        s.openSketch({ opId: null, plane: "xy", entities: [], solid: { bodies, outward: 0, ...wanted }, ...chosen });
        return;
      }
      s.openSketch({ opId: null, plane: found.plane, entities: [], origin: at.centroid.map((v) => Math.round(v * 1e8) / 1e8) as [number, number, number], solid: { bodies, outward: found.outward, ...wanted }, ...chosen });
    })
    .catch(() => undefined); // `execute` raised the toast
}

/** The one face a member names, or null when it names several. */
function oneFace(member: object): { part: string; id: number } | null {
  const { part, faces } = member as { part: string; faces?: unknown };
  if (!Array.isArray(faces) || faces.length !== 1) return null;
  const range: unknown = faces[0];
  if (typeof range === "number") return { part, id: range };
  return Array.isArray(range) && range[0] === range[1] ? { part, id: Number(range[0]) } : null;
}
