import type { NodeSummary } from "../api/types";

/** The changes to the finished mesh as `mesh.edit_list` answers them (`stokes/mesh/edits.py`). */

export type EditKind = "plate" | "repeat" | "mirror" | "extrude" | "shift" | "reassign" | "mend" | "join" | "collapse" | "nudge" | "place" | "split" | "mark" | "open";

export const EDIT_LABELS: Record<EditKind, string> = {
  plate: "Thin plate",
  repeat: "Copies",
  mirror: "Other half",
  extrude: "Extended boundary",
  shift: "Moved boundary",
  reassign: "Reassigned faces",
  mend: "Mended place",
  join: "Joined cell",
  collapse: "Closed edge",
  nudge: "Moved point",
  place: "Placed body",
  split: "Split cells",
  mark: "Marked faces",
  open: "Opened faces",
};

export interface MeshEdit {
  id: string;
  name: string;
  kind: EditKind;
  /** The parameters this kind reads, in the order the form shows them. */
  uses: string[];
}

/** The rows of a reply; one that is not a change is left out. */
export function readEdits(reply: unknown): MeshEdit[] {
  const list = typeof reply === "object" && reply !== null ? (reply as { edits?: unknown }).edits : undefined;
  if (!Array.isArray(list)) return [];
  return list.flatMap((item: unknown): MeshEdit[] => {
    if (typeof item !== "object" || item === null) return [];
    const { id, name, kind, uses } = item as Record<string, unknown>;
    if (typeof id !== "string" || typeof name !== "string" || typeof kind !== "string" || !(kind in EDIT_LABELS)) return [];
    return [{ id, name, kind: kind as EditKind, uses: Array.isArray(uses) ? uses.filter((u): u is string => typeof u === "string") : [] }];
  });
}

/** The bodies that can be put into the mesh: those that are simulated and are not the one meshed. */
export function placeable(tree: NodeSummary | null): { id: string; name: string }[] {
  const parts: NodeSummary[] = [];
  let domain: unknown = null;
  const visit = (node: NodeSummary): void => {
    if (node.type === "mesh_settings") domain = node.params.domain_part;
    if (node.type === "part" && node.params.simulate !== false) parts.push(node);
    for (const child of node.children ?? []) visit(child);
  };
  if (tree !== null) visit(tree);
  if (typeof domain !== "string" || domain === "") return [];
  return parts.filter((part) => part.id !== domain).map(({ id, name }) => ({ id, name }));
}
