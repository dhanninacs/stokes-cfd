/**
 * Changes to the finished mesh (ADR-0070): a thin plate, copies, the other half, a boundary carried outwards or moved.
 * One list for the Quality page and the Guided Mesh card, in the order they are made.
 *
 * **Everything shown is `mesh.edit_list`'s answer**, asked again when the tree changes; an add sends the kind (and the
 * boundary, to extend one) and the server places the rest on the part.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, ChevronRight, Plus, X } from "lucide-react";
import type { PropertySchema } from "../api/types";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { Button, IconButton } from "../components/ui";
import { findNode, useStore } from "../state/store";
import SchemaFields from "./SchemaFields.tsx";
import { EDIT_LABELS, placeable, readEdits, type MeshEdit } from "./meshEditModel";

const NONE: MeshEdit[] = [];

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function MeshEdits({ disabled }: { disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const connected = useStore((s) => s.connected);
  const tree = useStore((s) => s.tree);
  const [rows, setRows] = useState<MeshEdit[]>(NONE);
  const [openId, setOpenId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!connected) return;
    let live = true;
    void execute("mesh.edit_list", {}, { silent: true })
      .then((reply) => live && setRows(readEdits(reply)))
      .catch((err: unknown) => live && setError(messageOf(err)));
    return () => {
      live = false;
    };
  }, [tree, connected, execute]);

  const sides = useMemo(() => {
    const out: { tag: string; name: string; opening: boolean }[] = [];
    const visit = (node: NonNullable<typeof tree>): void => {
      const kind = String(node.params.kind ?? "");
      if (node.type === "boundary" && typeof node.params.tag === "string") out.push({ tag: node.params.tag, name: node.name, opening: /inlet|outlet/.test(kind) });
      for (const child of node.children ?? []) visit(child);
    };
    if (tree !== null) visit(tree);
    return out;
  }, [tree]);

  const bodies = useMemo(() => placeable(tree), [tree]);

  const run = async (method: string, params: Record<string, unknown>): Promise<unknown> => {
    if (busy) return null;
    setBusy(true);
    setError("");
    try {
      const reply = await execute(method, params, { silent: true });
      await refresh();
      return reply;
    } catch (err) {
      setError(messageOf(err));
      return null;
    } finally {
      setBusy(false);
    }
  };
  const add = async (params: Record<string, unknown>) => {
    const made = await run("mesh.edit_add", params);
    if (typeof made === "object" && made !== null && "id" in made) setOpenId(String(made.id));
  };

  const items: MenuItemSpec[] = [
    { id: "plate", label: "Thin plate", description: "A wall of no thickness inside the flow", onSelect: () => void add({ kind: "plate" }) },
    { id: "mark", label: "Mark faces", description: "Faces on a plane, given a name", onSelect: () => void add({ kind: "mark" }) },
    ...(rows.some((r) => r.kind === "mark") ? [{ id: "open", label: "Open marked faces", description: "They become a wall", onSelect: () => void add({ kind: "open" }) }] : []),
    { id: "repeat", label: "Copies", description: "In a row, or round an axis, joined where they touch", onSelect: () => void add({ kind: "repeat" }) },
    { id: "mirror", label: "Other half", description: "The mesh and its mirror image, joined on the plane", onSelect: () => void add({ kind: "mirror" }) },
    { id: "split", label: "Split every cell", description: "Each into eight; the shape stays as it is", onSelect: () => void add({ kind: "split" }) },
    ...sides.filter((s) => s.opening).map(({ tag, name }) => ({
      id: `extrude-${tag}`,
      label: `Extend ${name}`,
      description: `Cells carried outwards from ${name}`,
      onSelect: () => void add({ kind: "extrude", tag }),
    })),
    ...sides.map(({ tag, name }) => ({
      id: `shift-${tag}`,
      label: `Move ${name}`,
      description: "Moved, turned or scaled, with its cells",
      onSelect: () => void add({ kind: "shift", tag, step: [0, 0, 0] }),
    })),
    ...bodies.map(({ id, name }) => ({
      id: `place-${id}`,
      label: `Place ${name}`,
      description: "Meshed by itself, then put into this mesh",
      onSelect: () => void add({ kind: "place", body: id }),
    })),
    ...(sides.length < 2 ? [] : [{ id: "reassign", label: "Reassign faces", description: "Faces in a box, given to another boundary", onSelect: () => void add({ kind: "reassign", tag: sides[0].tag, into: sides[1].tag }) }]),
  ];

  return (
    <div className="refine-regions" data-ws="mesh-edits">
      {rows.map((row, i) => (
        <EditRow
          key={row.id}
          row={row}
          open={openId === row.id}
          disabled={disabled || busy}
          onToggle={() => setOpenId((id) => (id === row.id ? "" : row.id))}
          onEarlier={i === 0 ? null : () => void run("mesh.edit_move", { edit: row.id, place: i })}
          onRemove={() => void run("mesh.edit_remove", { edit: row.id })}
        />
      ))}
      <Button
        disabled={disabled || busy || !connected}
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        title="Made after the mesher, in this order; the part itself stays as it is"
        ref={anchor}
        onClick={() => setMenuOpen((o) => !o)}
        data-ws="mesh-edit-add"
      >
        <Plus size={13} aria-hidden="true" /> Change the mesh
      </Button>
      <Menu open={menuOpen} anchor={anchor} returnFocus={anchor} onClose={() => setMenuOpen(false)} items={items} label="Change the mesh" />
      {error !== "" && (
        <p role="alert" className="task-warning-text" data-ws="mesh-edit-error">
          {error}
        </p>
      )}
    </div>
  );
}

/** One change: its name and kind, and its fields when it is open. */
function EditRow({ row, open, disabled, onToggle, onEarlier, onRemove }: { row: MeshEdit; open: boolean; disabled: boolean; onToggle(): void; onEarlier: (() => void) | null; onRemove(): void }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const schema = useStore((s) => s.nodeTypes.mesh_edit);
  const node = useStore((s) => findNode(s.tree, row.id));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const fields = useMemo(
    () => Object.fromEntries(row.uses.flatMap((name): [string, PropertySchema][] => (schema?.properties[name] !== undefined ? [[name, schema.properties[name]]] : []))),
    [row.uses, schema],
  );
  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      await execute("parameter.set", { node: row.id, name, value }, { silent: true });
      await refresh();
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  return (
    <section className="results-section" data-open={open} data-ws={`mesh-edit-${row.name}`}>
      <div className="results-section-head">
        <button type="button" className="results-section-toggle no-drag" aria-expanded={open} onClick={onToggle}>
          <ChevronRight size={13} className="results-section-chevron" aria-hidden="true" />
          <span className="results-section-title">{row.name}</span>
          <span className="results-section-summary">{EDIT_LABELS[row.kind]}</span>
        </button>
        {onEarlier !== null && (
          <IconButton label={`Make ${row.name} earlier`} disabled={disabled} onClick={onEarlier}>
            <ArrowUp size={13} aria-hidden="true" />
          </IconButton>
        )}
        <IconButton label={`Remove ${row.name}`} disabled={disabled} onClick={onRemove}>
          <X size={13} aria-hidden="true" />
        </IconButton>
      </div>
      {open && node !== null && (
        <div className="results-section-body">
          <SchemaFields properties={fields} values={node.params} displays={node.displays} status={node.status} onCommit={commit} onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))} disabled={disabled} errors={errors} />
        </div>
      )}
    </section>
  );
}
