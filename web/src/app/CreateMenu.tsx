/**
 * "Create": the implicit modeller's operations (ADR-0035) as a menu, with three groups (Shape,
 * Transform, Combine). The entries are data (`app/createEntries.ts`); each leaf opens the ordinary
 * operation card (`panels/OperationCard.tsx`) for its type, with the kind already chosen.
 *
 * The same hook serves every button that opens it (the viewport toolbar's, the Guided Geometry
 * card's), and one instance registers the three `create.*` actions so the palette reaches them.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { useStore } from "../state/store";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { registerAction } from "./actions";
import { startDirect } from "./directFeature";
import { startSketch } from "./editOperation";
import { CREATE_COMBINE_ACTION, CREATE_MODIFY_ACTION, CREATE_PATTERN_ACTION, CREATE_SHAPE_ACTION, CREATE_SKETCH_ACTION, CREATE_TRANSFORM_ACTION, SKETCHER_ID, type CreateEntry } from "./createEntries";
import { askForPick, useModelMode, withOnlyBody } from "./modelMode";
import { modelEntries } from "./modelTools";

function entriesNow(): CreateEntry[] {
  return modelEntries(useModelMode.getState().mode, useStore.getState());
}

/** Whether pressing an entry does something: it is ready, or it can ask for the pick it lacks. */
function usable(entry: CreateEntry): boolean {
  return entry.enabled || entry.needs !== undefined || (entry.entries?.some(usable) ?? false);
}

export interface CreateMenu {
  /** Open the menu from a press on `button`. */
  open(button?: HTMLElement | null): void;
  buttonRef: RefObject<HTMLButtonElement | null>;
  menu: ReactNode;
}

export function useCreateMenu({ registerActions = true }: { registerActions?: boolean } = {}): CreateMenu {
  const picked = useStore((s) => s.picked);
  const tree = useStore((s) => s.tree);
  const operationTypes = useStore((s) => s.operationTypes);
  const pickMode = useStore((s) => s.pickMode);
  const mode = useModelMode((s) => s.mode);
  const setMode = useModelMode((s) => s.setMode);
  const entries = useMemo(() => modelEntries(mode, { picked, pickMode, tree, operationTypes }), [mode, picked, pickMode, tree, operationTypes]);

  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState<string | null>(null);

  const choose = useCallback((asked: CreateEntry) => {
    const entry = asked.enabled || asked.entries !== undefined ? asked : (withOnlyBody(asked) ?? asked);
    if (entry.entries !== undefined) {
      setSub(entry.id);
      setOpen(true);
      return;
    }
    if (!entry.enabled) {
      setOpen(false);
      setSub(null);
      askForPick(entry);
      return;
    }
    if ((entry.id === SKETCHER_ID || entry.tool !== undefined) && entry.enabled) {
      setOpen(false);
      setSub(null);
      startSketch(entry.tool);
      return;
    }
    if (entry.op !== undefined) {
      setOpen(false);
      setSub(null);
      if (entry.id === "solid-patch") {
        startSketch("circle", "imprint");
        return;
      }
      if (startDirect(entry)) return;
      useStore.getState().openOperation(entry.op, entry.params);
    }
  }, []);

  /** Opens the list, or one group by id; a group the pick does not fit says why instead. */
  const show = useCallback((id: string | null, button?: HTMLElement | null) => {
    if (button) buttonRef.current = button as HTMLButtonElement;
    const entry = id === null ? null : (entriesNow().find((item) => item.id === id) ?? null);
    if (entry !== null && !usable(entry)) {
      useStore.getState().pushToast("info", entry.why ?? "The pick does not fit this operation");
      return;
    }
    setSub(entry?.id ?? null);
    setOpen(true);
  }, []);

  useEffect(() => {
    if (!registerActions) return;
    const stops = [
      registerAction(CREATE_SKETCH_ACTION, () => show("sketch", buttonRef.current)),
      registerAction(CREATE_SHAPE_ACTION, () => show("shape", buttonRef.current)),
      registerAction(CREATE_TRANSFORM_ACTION, () => show("transform", buttonRef.current)),
      registerAction(CREATE_COMBINE_ACTION, () => show("combine", buttonRef.current)),
      registerAction(CREATE_PATTERN_ACTION, () => show("pattern", buttonRef.current)),
      registerAction(CREATE_MODIFY_ACTION, () => show("modify", buttonRef.current)),
    ];
    return () => stops.forEach((stop) => stop());
  }, [show, registerActions]);

  const items = useMemo((): MenuItemSpec[] => {
    const group = sub === null ? null : entries.find((entry) => entry.id === sub);
    const list = group?.entries ?? entries;
    const out: MenuItemSpec[] = [];
    if (group) out.push({ type: "heading", id: `heading-${group.id}`, label: group.label });
    for (const entry of list) {
      out.push({
        id: entry.id,
        label: entry.entries !== undefined ? `${entry.label} ▸` : entry.label,
        disabled: !usable(entry),
        hint: entry.enabled || usable(entry) ? undefined : entry.why,
        onSelect: () => choose(entry),
      });
    }
    if (group === undefined || group === null) {
      out.push({ type: "separator", id: "mode-sep" });
      out.push({ type: "heading", id: "mode-heading", label: "Tools make" });
      out.push({ id: "mode-solid", label: "Exact solids", radio: true, checked: mode === "solid", onSelect: () => setMode("solid") });
      out.push({ id: "mode-implicit", label: "Implicit bodies", radio: true, checked: mode === "implicit", onSelect: () => setMode("implicit") });
    }
    return out;
  }, [entries, sub, choose, mode, setMode]);

  const label = sub === null ? "Create" : (entries.find((entry) => entry.id === sub)?.label ?? "Create");
  return {
    open: (button) => show(null, button),
    buttonRef,
    menu: (
      <Menu
        open={open}
        anchor={buttonRef}
        onClose={() => {
          setOpen(false);
          setSub(null);
        }}
        items={items}
        label={label}
        placement="bottom-start"
      />
    ),
  };
}
