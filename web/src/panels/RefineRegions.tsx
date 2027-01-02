/**
 * The refinement regions: smaller cells inside a box, sphere or cylinder, or near a boundary's faces. One list for
 * the Sizing page and the Guided Mesh card, with add, edit and remove; every region on it is outlined in the view.
 *
 * **Everything shown is `mesh.refine_list`'s answer** (the shape in metres, the size the mesher reaches), asked again
 * when the tree changes. An add sends the shape and, when faces are picked, the faces: the server places it on them,
 * or in the middle of the part, at half the base size, so a new region refines something at once.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight, Plus, X } from "lucide-react";
import type { PropertySchema } from "../api/types";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { Note } from "../components/Note";
import { Button, IconButton } from "../components/ui";
import { NO_OUTLINES, useRefineOverlay } from "../state/refineOverlay";
import { findNode, useStore } from "../state/store";
import SchemaFields from "./SchemaFields.tsx";
import { SHAPE_LABELS, readRefinements, shapeRefusal, type RefineShape, type Refinement } from "./refineModel";
import { formatMm } from "./sizingModel";

const NONE: Refinement[] = [];

/** A refused command's sentence. */
function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function RefineRegions({ mesher, disabled }: { mesher: string; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const connected = useStore((s) => s.connected);
  const tree = useStore((s) => s.tree);
  const [rows, setRows] = useState<Refinement[]>(NONE);
  const [openId, setOpenId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!connected) return;
    let live = true;
    void execute("mesh.refine_list", {}, { silent: true })
      .then((reply) => live && setRows(readRefinements(reply)))
      .catch((err: unknown) => live && setError(messageOf(err)));
    return () => {
      live = false;
    };
  }, [tree, connected, execute]);

  useEffect(() => {
    useRefineOverlay.setState({ segments: rows.length === 0 ? NO_OUTLINES : rows.flatMap((r) => r.outline) });
  }, [rows]);
  useEffect(
    () => () => {
      useRefineOverlay.setState({ segments: NO_OUTLINES });
    },
    [],
  );

  const boundaries = useMemo(() => {
    const out: { tag: string; name: string; wall: boolean }[] = [];
    const visit = (node: NonNullable<typeof tree>): void => {
      if (node.type === "boundary" && typeof node.params.tag === "string") out.push({ tag: node.params.tag, name: node.name, wall: node.params.kind === "wall" });
      for (const child of node.children ?? []) visit(child);
    };
    if (tree !== null) visit(tree);
    return out;
  }, [tree]);
  const walls = boundaries.filter((b) => b.wall);

  // The parts that are not meshed themselves: one drawn only to refine inside it.
  const bodies = useMemo(() => {
    const out: { id: string; name: string }[] = [];
    let meshed = "";
    const visit = (node: NonNullable<typeof tree>): void => {
      if (node.type === "mesh_settings" && typeof node.params.domain_part === "string") meshed = node.params.domain_part;
      if (node.type === "part") out.push({ id: node.id, name: node.name });
      for (const child of node.children ?? []) visit(child);
    };
    if (tree !== null) visit(tree);
    return out.filter((part) => part.id !== meshed);
  }, [tree]);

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
    const made = await run("mesh.refine_add", params);
    if (typeof made === "object" && made !== null && "id" in made) setOpenId(String(made.id));
  };
  const addVolume = (shape: RefineShape) => {
    const picked = Object.entries(useStore.getState().picked.faces).filter(([, faces]) => faces.length > 0);
    void add({ shape, ...(picked.length > 0 ? { at: picked.map(([part, faces]) => ({ part, faces })) } : {}) });
  };

  const items: MenuItemSpec[] = [
    ...(["box", "sphere", "cylinder", "taper", "slab", "directional"] as const).map((shape) => ({
      id: shape,
      label: SHAPE_LABELS[shape],
      disabled: shapeRefusal(mesher, shape) !== "",
      description: shapeRefusal(mesher, shape) || "Placed on the picked faces, or in the middle of the body",
      onSelect: () => addVolume(shape),
    })),
    ...bodies.map(({ id, name }) => ({
      id: `body-${id}`,
      label: `Inside ${name}`,
      disabled: shapeRefusal(mesher, "body") !== "",
      description: shapeRefusal(mesher, "body") || `Smaller cells everywhere inside ${name}`,
      onSelect: () => void add({ shape: "body", body: id }),
    })),
    ...walls.map(({ tag, name }) => ({
      id: `wake-${tag}`,
      label: `Wake behind ${name}`,
      disabled: shapeRefusal(mesher, "wake") !== "",
      description: shapeRefusal(mesher, "wake") || `Smaller cells round ${name} and behind it along the flow`,
      onSelect: () => void add({ shape: "wake", tag }),
    })),
    ...boundaries.map(({ tag, name }) => ({
      id: `near-${tag}`,
      label: `Near ${name}`,
      disabled: shapeRefusal(mesher, "near") !== "",
      description: shapeRefusal(mesher, "near") || `Smaller cells within a distance of ${name}`,
      onSelect: () => void add({ shape: "near", tag }),
    })),
    ...boundaries.map(({ tag, name }) => ({
      id: `edges-${tag}`,
      label: `Edges of ${name}`,
      disabled: shapeRefusal(mesher, "edges") !== "",
      description: shapeRefusal(mesher, "edges") || `Smaller cells along the edges of ${name}`,
      onSelect: () => void add({ shape: "edges", tag }),
    })),
  ];

  return (
    <div className="refine-regions" data-ws="refine-regions">
      {rows.map((row) => (
        <RegionRow
          key={row.id}
          row={row}
          mesher={mesher}
          open={openId === row.id}
          disabled={disabled || busy}
          onToggle={() => setOpenId((id) => (id === row.id ? "" : row.id))}
          onRemove={() => void run("mesh.refine_remove", { refinement: row.id })}
        />
      ))}
      <Button
        disabled={disabled || busy || !connected}
        aria-haspopup="menu"
        title="Smaller cells in a box, sphere or cylinder, or near a boundary"
        aria-expanded={menuOpen}
        ref={anchor}
        onClick={() => setMenuOpen((o) => !o)}
        data-ws="refine-add"
      >
        <Plus size={13} aria-hidden="true" /> Refine a region
      </Button>
      <Menu open={menuOpen} anchor={anchor} returnFocus={anchor} onClose={() => setMenuOpen(false)} items={items} label="Refine a region" />
      {error !== "" && (
        <p role="alert" className="task-warning-text" data-ws="refine-error">
          {error}
        </p>
      )}
    </div>
  );
}

/** One region: its name and the size it reaches, and its fields when it is open. */
function RegionRow({ row, mesher, open, disabled, onToggle, onRemove }: { row: Refinement; mesher: string; open: boolean; disabled: boolean; onToggle(): void; onRemove(): void }) {
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const schema = useStore((s) => s.nodeTypes.mesh_refinement);
  const node = useStore((s) => findNode(s.tree, row.id));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const refusal = row.problem !== "" ? row.problem : shapeRefusal(mesher, row.shape);
  const fields = useMemo(
    () => Object.fromEntries(row.uses.flatMap((name): [string, PropertySchema][] => (schema?.properties[name] !== undefined ? [[name, schema.properties[name]]] : []))),
    [row.uses, schema],
  );
  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      // One axis of a vector is a parameter of its own (`centre.x`); the rest go through the region's command.
      if (name.includes(".")) await execute("parameter.set", { node: row.id, name, value }, { silent: true });
      else await execute("mesh.refine_set", { refinement: row.id, [name]: value }, { silent: true });
      await refresh();
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  return (
    <section className="results-section" data-open={open} data-ws={`refine-${row.name}`}>
      <div className="results-section-head">
        <button type="button" className="results-section-toggle no-drag" aria-expanded={open} onClick={onToggle}>
          <ChevronRight size={13} className="results-section-chevron" aria-hidden="true" />
          <span className="results-section-title">{row.name}</span>
          <span className="results-section-summary">
            {row.shape === "near" ? row.tagName : row.shape === "edges" ? `Edges of ${row.tagName}` : SHAPE_LABELS[row.shape]} · {formatMm(mesher === "snappy" ? row.achieved : row.cellSize)}
          </span>
        </button>
        <IconButton label={`Remove ${row.name}`} disabled={disabled} onClick={onRemove}>
          <X size={13} aria-hidden="true" />
        </IconButton>
      </div>
      {refusal !== "" && <Note tip={refusal}>Not meshed as it stands</Note>}
      {open && node !== null && (
        <div className="results-section-body">
          <SchemaFields properties={fields} values={node.params} displays={node.displays} status={node.status} onCommit={commit} onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))} disabled={disabled} errors={errors} />
        </div>
      )}
    </section>
  );
}
