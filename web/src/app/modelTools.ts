/**
 * The tools the ribbon, the Create menu and the palette offer, by mode and pick (ADR-0065). Both modes have every
 * tool that works on both kinds of body; they differ in what a new shape or sketch is made as, and in which
 * group's tools are at hand. Pure: no store, so the tests run in Node.
 */
import type { NodeSummary } from "../api/types";
import type { StokesState } from "../state/store";
import { pickAsMembers } from "../state/tagMembers";
import { createEntries, type CreateEntry } from "./createEntries";
import { solidEntries } from "./solidEntries";

export type ModelMode = "solid" | "implicit";

/** The parameters of node `id`, or undefined when the tree has none. */
function paramsOf(tree: NodeSummary | null, id: string): NodeSummary["params"] | undefined {
  const stack = tree === null ? [] : [tree];
  while (stack.length > 0) {
    const node = stack.pop()!;
    if (node.id === id) return node.params;
    if (node.children) stack.push(...node.children);
  }
  return undefined;
}

type PickState = Pick<StokesState, "picked" | "pickMode" | "tree" | "operationTypes">;

/** How many ids the picked faces or edges are. */
function idsOf(members: readonly object[], key: "faces" | "edges"): number {
  let count = 0;
  for (const member of members) {
    const ranges = (member as Record<string, unknown>)[key];
    if (!Array.isArray(ranges)) continue;
    for (const r of ranges) count += Array.isArray(r) ? Number(r[1]) - Number(r[0]) + 1 : 1;
  }
  return count;
}

/** The tools of `mode` for the pick in `s`. */
export function modelEntries(mode: ModelMode, s: PickState): CreateEntry[] {
  const built: Record<string, boolean> = {};
  for (const [type, info] of Object.entries(s.operationTypes)) built[type] = info.built;
  const faces = s.pickMode === "face" ? (pickAsMembers(s.picked, "face")?.members ?? []) : [];
  const edges = s.pickMode === "edge" ? (pickAsMembers(s.picked, "edge")?.members ?? []) : [];
  const owners = new Set([...faces, ...edges].map((m) => m.part));
  const parts = new Set([...s.picked.bodies, ...owners]);
  let implicitBodies = 0;
  let meshBodies = 0;
  let modelled = 0;
  for (const id of parts) {
    const params = paramsOf(s.tree, id);
    if (params?.family === "implicit") implicitBodies++;
    else if (params?.family === "mesh") meshBodies++;
    else if (typeof params?.derived === "string" && params.derived !== "") modelled++;
  }
  const isImplicit = (part: string) => paramsOf(s.tree, part)?.family === "implicit";
  // A pick on an implicit body is not one on its solid: the tool converts the body first (`askForPick`).
  const onSolid = (members: ReadonlyArray<{ part: string }>) => members.filter((m) => !isImplicit(m.part));
  const solid = solidEntries({
    bodies: parts.size - meshBodies,
    foreign: meshBodies,
    faces: idsOf(onSolid(faces), "faces"),
    edges: idsOf(onSolid(edges), "edges"),
    owners: owners.size,
    implicit: implicitBodies,
    built,
  });
  if (mode === "solid") return solid;
  // A solid made here is read by the implicit tools as its field; an imported one has none.
  const readable = implicitBodies + modelled;
  return both(createEntries({ implicitBodies: readable, meshBodies, otherBodies: parts.size - readable, built }), solid);
}

/** The shapes that are made one way for both modes, and the groups the implicit mode takes from the solid tools. */
const SHARED_SHAPES: ReadonlySet<string> = new Set(["solid-wing", "solid-pipe", "solid-coil", "solid-transition"]);

/** The implicit tools with the solid ones that work on implicit bodies too: features, fluid, the grid. */
function both(implicit: CreateEntry[], solid: readonly CreateEntry[]): CreateEntry[] {
  const of = (id: string): readonly CreateEntry[] => solid.find((g) => g.id === id)?.entries ?? [];
  const added = (id: string, more: readonly CreateEntry[]): CreateEntry => {
    const entries = more.filter((e) => id !== "" && !SKIPPED.has(e.id));
    return { ...solid.find((g) => g.id === id)!, entries, enabled: entries.some((e) => e.enabled) };
  };
  return implicit.flatMap((group) => {
    if (group.id === "shape") return [{ ...group, entries: [...(group.entries ?? []), ...of("shape").filter((e) => SHARED_SHAPES.has(e.id))] }, { ...added("modify", of("modify")), id: "feature" }, added("fluid", of("fluid"))];
    if (group.id === "pattern") return [{ ...group, entries: [...(group.entries ?? []), ...of("pattern").filter((e) => e.id === "pattern-grid")] }];
    if (group.id === "modify") return [{ ...group, entries: [...(group.entries ?? []), ...of("field").filter((e) => e.id === "field-solid")] }];
    return [group];
  });
}
/** The implicit mode has a shell of its own, and no sheets. */
const SKIPPED: ReadonlySet<string> = new Set(["solid-shell", "solid-thicken"]);
