/**
 * What several chosen boundaries have in common, and the calls that change them together.
 *
 * Both modes use it: the Guided card's chosen rows and the Details pane's multi-selection. One edit is one
 * `boundary.set_many` and one copy one `boundary.copy`, so each is a single undo step and a single refusal
 * that names the boundary that cannot take the value.
 *
 * Import rule: no React, no store, no DOM.
 */
import { meshOptionLabel } from "./meshControls";
import type { ConditionKind, NodeSummary, PropertySchema } from "../api/types";
import { hiddenByPhysics, inUseParams, type PhysicsContext } from "./conditions";

/** A command and its parameters. */
export interface BoundaryCall {
  command: "boundary.set" | "boundary.set_many" | "boundary.copy";
  params: Record<string, unknown>;
}

/** A choice as words: `heat_flux` reads "heat flux". */
export function optionWords(name: string, value: string): string {
  if (name === "thin_places" || name === "sharp_edges" || name === "align_cells" || name === "auto_sizes") return meshOptionLabel(name, value);
  return value.replaceAll("_", " ");
}

/** The call that gives one value to these boundaries. */
export function setCall(ids: readonly string[], name: string, value: unknown): BoundaryCall {
  const values = { [name]: value };
  return ids.length === 1
    ? { command: "boundary.set", params: { boundary: ids[0], values } }
    : { command: "boundary.set_many", params: { boundaries: [...ids], values } };
}

/** The call that copies one boundary's kind and values to others. */
export function copyCall(source: string, to: readonly string[]): BoundaryCall {
  return { command: "boundary.copy", params: { source, to: to.filter((id) => id !== source) } };
}

/** The parameters that name another boundary or the faces, which no two boundaries share. */
const OWN: ReadonlySet<string> = new Set(["partner"]);

/**
 * The kind's parameters every one of these boundaries uses with its own switches, as `SchemaFields` takes
 * them: a wall at a temperature and an adiabatic one share the shear and thermal choices, not the value.
 */
export function sharedFields(kind: ConditionKind, nodes: readonly NodeSummary[], physics?: PhysicsContext): Record<string, PropertySchema> {
  const out: Record<string, PropertySchema> = {};
  const used = nodes.map((node) => new Set(inUseParams(kind, node.params).map((p) => p.name)));
  for (const param of kind.params) {
    if (OWN.has(param.name) || hiddenByPhysics(param.name, physics)) continue;
    if (used.every((names) => names.has(param.name))) out[param.name] = param.schema as PropertySchema;
  }
  return out;
}

/** The values of a boundary its row does not show, as fields, in the catalogue's order. */
export function moreRowFields(kind: ConditionKind, node: NodeSummary, inRow: readonly string[], physics: PhysicsContext): Record<string, PropertySchema> {
  const shown = new Set(inRow);
  const out: Record<string, PropertySchema> = {};
  for (const param of inUseParams(kind, node.params)) {
    if (shown.has(param.name) || hiddenByPhysics(param.name, physics)) continue;
    out[param.name] = param.schema as PropertySchema;
  }
  return out;
}

/** The values these boundaries agree on, their displays, and the names they differ in ("mixed"). */
export function sharedValues(nodes: readonly NodeSummary[], names: readonly string[]): { values: Record<string, unknown>; displays: Record<string, string>; mixed: Set<string> } {
  const values: Record<string, unknown> = {};
  const displays: Record<string, string> = {};
  const mixed = new Set<string>();
  const first = nodes[0];
  if (first === undefined) return { values, displays, mixed };
  for (const name of names) {
    const key = JSON.stringify(first.params[name] ?? null);
    if (nodes.some((node) => JSON.stringify(node.params[name] ?? null) !== key)) {
      mixed.add(name);
      continue;
    }
    values[name] = first.params[name];
    const display = first.displays?.[name];
    if (typeof display === "string") displays[name] = display;
  }
  return { values, displays, mixed };
}

/** Every `boundary` node of the project, in tree order. */
export function boundaryNodes(tree: NodeSummary | null): NodeSummary[] {
  const out: NodeSummary[] = [];
  const walk = (node: NodeSummary) => {
    if (node.type === "boundary") out.push(node);
    for (const child of node.children ?? []) walk(child);
  };
  if (tree !== null) walk(tree);
  return out;
}

/** One entry of a "Copy to…" list: a boundary, or every other one of its kind. */
export interface CopyChoice {
  label: string;
  to: string[];
}

/** Where a boundary can be copied to: all of its kind first (when there are two or more), then each other one. */
export function copyChoices(source: NodeSummary, all: readonly NodeSummary[], word: string): CopyChoice[] {
  const others = all.filter((node) => node.id !== source.id);
  const alike = others.filter((node) => node.params.kind === source.params.kind);
  const out: CopyChoice[] = [];
  if (alike.length > 1) out.push({ label: `Every other ${word.toLowerCase()} (${alike.length})`, to: alike.map((node) => node.id) });
  for (const node of others) out.push({ label: node.name, to: [node.id] });
  return out;
}
