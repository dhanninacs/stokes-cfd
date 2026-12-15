/**
 * Hiding a part or a tag in the VIEW, and nothing else.
 *
 * **One meaning for "Hide"** (claude-win2's 2000 review, item 2). The tree row's eye used to write the
 * model's `visible` property through `geometry.style`, while the viewport menu and the toolbar used
 * session-only state - the same label and the same icon doing two different things, one of them
 * saved, journalled and undoable. The owner's word for that is "they don't behave as we want them
 * to".
 *
 * Hide/Show is now a view filter everywhere: not saved, not journalled, gone on reload. `scene.ts`
 * already worked this way for a patch (`this.hidden.has(part.name)`), so this module is the join
 * between the two vocabularies rather than a new mechanism:
 *
 *   * the TREE holds nodes, and hides them by **id** - an id is stable across a rename;
 *   * the SCENE draws parts, and hides them by **name** - which is what it already had.
 *
 * The model keeps `visible`: `geometry.style` still accepts it, a headless caller may legitimately
 * set it, and a project saved with a part hidden must still draw it hidden. What changed is that no
 * WIDGET writes it - pressing the eye filters the view rather than editing the part.
 */
import type { NodeSummary } from "../api/types";
import { meshIdOfSource } from "../state/meshPatches";
import type { Picked } from "../state/pick";
import type { PatchMeta } from "./geometry";

/** The node types whose names the scene draws, and so the only ones hiding can affect. */
const DRAWABLE = new Set(["part", "tag"]);

/**
 * The names of the parts and tags a set of node ids refers to.
 *
 * **An id that is not in the tree is dropped.** A node deleted while hidden must not leave its name
 * in the set, where it would hide whatever later took that name - a part called `box` replacing a
 * deleted `box` is a plausible sequence, and the user would see a new part appear pre-hidden for no
 * reason they could discover.
 *
 * A region or boundary is deliberately NOT drawable here: its row's eye proxies its tag
 * (`rowControls`), so hiding one must move the tag, not the region - and the tree passes the tag's
 * own id in that case.
 */
export function hiddenNodeNames(tree: NodeSummary | null, ids: readonly string[]): string[] {
  if (tree === null || ids.length === 0) return [];
  const wanted = new Set(ids);
  const found: string[] = [];
  const walk = (node: NodeSummary): void => {
    if (wanted.has(node.id) && DRAWABLE.has(node.type)) found.push(node.name);
    for (const child of node.children ?? []) walk(child);
  };
  walk(tree);
  return found;
}

// ---------------------------------------------------------------------------------- rows, patches and the filter
/** What a set of tree rows stands for in 3D: bodies and mesh patches by node id, and the face tags. */
export interface ViewTargets {
  /** `part` and `mesh_patch` node ids. */
  bodies: Set<string>;
  /** Tags of faces, by node id: hiding one hides its faces on the bodies that hold them. */
  tags: Set<string>;
  /** The names of the named parts and tags: the sample part's patches carry names and no node id. */
  names: Set<string>;
}

/** The parts a tag's `members` parameter names (stored as a list, or as its JSON text). */
function memberParts(node: NodeSummary): string[] {
  let members: unknown = node.params?.members;
  if (typeof members === "string") {
    try {
      members = JSON.parse(members);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(members)) return [];
  return members.flatMap((m: unknown) => (typeof m === "object" && m !== null && typeof (m as { part?: unknown }).part === "string" ? [(m as { part: string }).part] : []));
}

/**
 * The bodies and tags a set of row ids stands for. A part and a mesh patch are themselves; a boundary or
 * a region is its tag; a tag of whole bodies (a region's) is those bodies; a group is what is under it.
 */
export function viewTargets(tree: NodeSummary | null, ids: readonly string[]): ViewTargets {
  const out: ViewTargets = { bodies: new Set(), tags: new Set(), names: new Set() };
  if (tree === null || ids.length === 0) return out;
  const wanted = new Set(ids);
  const byId = new Map<string, NodeSummary>();
  const chosen: NodeSummary[] = [];
  const index = (node: NodeSummary): void => {
    byId.set(node.id, node);
    if (wanted.has(node.id)) chosen.push(node);
    for (const child of node.children ?? []) index(child);
  };
  index(tree);
  const take = (node: NodeSummary): void => {
    if (node.type === "part" || node.type === "mesh_patch") {
      out.bodies.add(node.id);
      if (node.type === "part") out.names.add(node.name);
    } else if (node.type === "tag") {
      if (node.params?.kind === "region") for (const part of memberParts(node)) out.bodies.add(part);
      else {
        out.tags.add(node.id);
        out.names.add(node.name);
      }
    } else if (node.type === "boundary" || node.type === "region") {
      const tag = byId.get(String(node.params?.tag ?? ""));
      if (tag?.type === "tag") take(tag);
    } else {
      // A group stands for its bodies, never for the tags or boundaries listed under a folder.
      for (const child of node.children ?? []) if (child.type === "part" || child.type === "mesh_patch" || (child.children ?? []).length > 0) take(child);
    }
  };
  for (const node of chosen) take(node);
  return out;
}

/** The node id a drawn patch belongs to (a part's, or a mesh patch's), or null for the sample part. */
export function nodeIdOfPatch(meta: PatchMeta): string | null {
  return meshIdOfSource(meta.part) ?? meta.part;
}

/**
 * Every drawn patch the session filter hides, by the name the scene draws it under: the names hidden in the
 * viewport and the patches of the hidden rows. **Joined by node id, not by name**: two bodies called `box`
 * are drawn as `box` and `box_2`, so a join on the node's name hid the wrong one.
 */
export function hiddenPatchNames(tree: NodeSummary | null, hiddenNodes: readonly string[], hiddenPatches: readonly string[], geometry: readonly PatchMeta[]): string[] {
  if (hiddenNodes.length === 0) return [...hiddenPatches];
  const { bodies, names } = viewTargets(tree, hiddenNodes);
  const out = new Set(hiddenPatches);
  for (const meta of geometry) {
    const id = nodeIdOfPatch(meta);
    if (id === null ? names.has(meta.name) : bodies.has(id)) out.add(meta.name);
  }
  return [...out];
}

/** The drawn patches of a set of rows: what Isolate keeps. A tag of faces stands for the bodies holding them. */
export function patchesOfRows(tree: NodeSummary | null, ids: readonly string[], geometry: readonly PatchMeta[]): string[] {
  const { bodies, tags, names } = viewTargets(tree, ids);
  if (tags.size > 0) {
    const visit = (node: NodeSummary): void => {
      if (tags.has(node.id)) for (const part of memberParts(node)) bodies.add(part);
      for (const child of node.children ?? []) visit(child);
    };
    if (tree !== null) visit(tree);
  }
  return geometry
    .filter((meta) => {
      const id = nodeIdOfPatch(meta);
      return id === null ? names.has(meta.name) : bodies.has(id);
    })
    .map((meta) => meta.name);
}

/** What Isolate and Hide read of the store. */
export interface InPlay {
  picked: Picked;
  /** The rows chosen in the tree. */
  rows: readonly string[];
  selectedPatch: string | null;
  geometry: readonly PatchMeta[];
  tree: NodeSummary | null;
}

const SAMPLE = "@sample"; // `SAMPLE_SOURCE` of scene.ts, which this module cannot import

/**
 * The drawn patches Isolate and Hide act on: the bodies of the pick (the owners of picked faces, edges and
 * points too), with every other row chosen in the tree. One body with several patches and one of them
 * selected (the sample part) is that patch, as a single selection always was.
 */
export function patchesInPlay(s: InPlay): string[] {
  const owners = new Set<string>(s.picked.bodies);
  for (const held of [s.picked.faces, s.picked.edges, s.picked.vertices]) for (const part of Object.keys(held)) if (held[part]!.length > 0) owners.add(part);
  const several = owners.size > 1 || s.rows.length > 1;
  if (!several && s.selectedPatch !== null) return [s.selectedPatch];
  const names = new Set(owners.size === 0 || s.rows.length > 1 ? patchesOfRows(s.tree, s.rows, s.geometry) : []);
  if (owners.size > 0) for (const meta of s.geometry) if (owners.has(meta.part ?? SAMPLE)) names.add(meta.name);
  return [...names];
}

/** The two hidden lists after `names` are hidden or shown. */
export interface HiddenLists {
  hiddenPatches: string[];
  hiddenNodes: string[];
}

/**
 * Hide or show drawn patches. **A body hidden whole is hidden by its node**, so the tree's eye and the
 * viewport's Hide are one state; a patch of a body with several, and the sample part's, go by name.
 */
export function withHidden(names: readonly string[], hide: boolean, lists: { hiddenPatches: readonly string[]; hiddenNodes: readonly string[] }, geometry: readonly PatchMeta[], tree: NodeSummary | null = null): HiddenLists {
  const wanted = new Set(names);
  const patches = new Set(lists.hiddenPatches);
  const nodes = new Set(lists.hiddenNodes);
  const byNode = new Map<string, string[]>();
  const loose = new Set(wanted);
  for (const meta of geometry) {
    const id = nodeIdOfPatch(meta);
    if (id === null) continue;
    const own = byNode.get(id);
    if (own === undefined) byNode.set(id, [meta.name]);
    else own.push(meta.name);
  }
  if (!hide) openRows([...byNode].filter(([, own]) => own.some((name) => wanted.has(name))).map(([id]) => id), byNode, nodes, tree);
  for (const [id, own] of byNode) {
    const asked = own.filter((name) => wanted.has(name));
    if (asked.length === 0) continue;
    for (const name of asked) loose.delete(name);
    if (hide && asked.length === own.length) nodes.add(id);
    else if (hide) for (const name of asked) patches.add(name);
    else {
      // Showing one patch of a body hidden whole leaves its other patches hidden, by name.
      if (nodes.delete(id) && own.length > 1) for (const name of own) if (!wanted.has(name)) patches.add(name);
      for (const name of asked) patches.delete(name);
    }
  }
  for (const name of loose) {
    if (hide) patches.add(name);
    else patches.delete(name);
  }
  return { hiddenPatches: [...patches], hiddenNodes: [...nodes] };
}

/** Before bodies of a hidden folder (or region) are shown: the row lets go, and its other bodies stay hidden one by one. */
function openRows(shown: readonly string[], drawn: ReadonlyMap<string, unknown>, nodes: Set<string>, tree: NodeSummary | null): void {
  if (tree === null) return;
  for (const row of [...nodes]) {
    if (drawn.has(row)) continue; // a body's own row, which the caller handles
    const { bodies } = viewTargets(tree, [row]);
    if (!shown.some((id) => bodies.has(id))) continue;
    nodes.delete(row);
    for (const other of bodies) nodes.add(other);
  }
}

/** The store fields that say what is hidden. */
export interface HiddenState {
  hiddenPatches: readonly string[];
  hiddenNodes: readonly string[];
  geometry: readonly PatchMeta[];
  tree: NodeSummary | null;
}

let lastHidden: { key: HiddenState; names: ReadonlySet<string> } | null = null;

/**
 * The hidden patches of the store as it is, **one answer shared by every reader**: the same set until one of
 * the four fields changes, so a selector may return it (or ask it) on every camera frame for nothing.
 */
export function hiddenSet(s: HiddenState): ReadonlySet<string> {
  const key = lastHidden?.key;
  if (lastHidden !== null && key !== undefined && key.hiddenPatches === s.hiddenPatches && key.hiddenNodes === s.hiddenNodes && key.geometry === s.geometry && key.tree === s.tree) return lastHidden.names;
  const found = new Set(hiddenPatchNames(s.tree, s.hiddenNodes, s.hiddenPatches, s.geometry));
  // The same answer keeps its identity: an import changes the patch list on every mesh that arrives.
  const before = lastHidden?.names;
  const names = before !== undefined && before.size === found.size && [...found].every((name) => before.has(name)) ? before : found;
  lastHidden = { key: { hiddenPatches: s.hiddenPatches, hiddenNodes: s.hiddenNodes, geometry: s.geometry, tree: s.tree }, names };
  return names;
}

/** Whether a drawn patch is hidden by the session filter. */
export function isPatchHidden(name: string | null, s: HiddenState): boolean {
  return name !== null && hiddenSet(s).has(name);
}

/**
 * Whether the view filter draws a patch: with something isolated, exactly the isolated ones; else every
 * one that is not hidden. Both ways of drawing a body (its own mesh, or a batch) ask this.
 */
export function drawnInView(name: string, hidden: ReadonlySet<string>, isolated: ReadonlySet<string>, isolating: boolean): boolean {
  return isolating ? isolated.has(name) : !hidden.has(name);
}

/**
 * The ids in `ids` that the tree still holds, so a stale one can be forgotten.
 *
 * Called when the tree changes. Without it the list grows for the life of the session and, worse,
 * carries names that a future node could inherit - see `hiddenNodeNames`.
 */
export function livingIds(tree: NodeSummary | null, ids: readonly string[]): string[] {
  if (tree === null) return [];
  const alive = new Set<string>();
  const walk = (node: NodeSummary): void => {
    alive.add(node.id);
    for (const child of node.children ?? []) walk(child);
  };
  walk(tree);
  return ids.filter((id) => alive.has(id));
}

/** Whether a row's eye should show as hidden: the session filter, or the model's own flag. */
export function isNodeHidden(
  id: string,
  hidden: readonly string[],
  modelVisible: boolean | null,
): boolean {
  return hidden.includes(id) || modelVisible === false;
}
