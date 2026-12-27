/**
 * Which modeller the Create tools use (ADR-0065): exact solids, or implicit bodies (lattices, blends, shape
 * optimisation). The viewer's own choice, kept in `localStorage`; Solid is where a new user starts, because its
 * bodies are what CAD programs exchange.
 *
 * The tools each mode offers are `modelTools.ts`'s.
 */
import { create } from "zustand";
import { findNode, useStore } from "../state/store";
import type { CreateEntry } from "./createEntries";
import { modelEntries, type ModelMode } from "./modelTools";
import { readBodies } from "../guided/guidedTree";

const KEY = "stokes.model.mode";

function stored(): ModelMode {
  try {
    return window.localStorage.getItem(KEY) === "implicit" ? "implicit" : "solid";
  } catch {
    return "solid"; // no storage (a private window, a test): the default
  }
}

export const useModelMode = create<{ mode: ModelMode; setMode: (mode: ModelMode) => void }>((set) => ({
  mode: stored(),
  setMode: (mode) => {
    try {
      window.localStorage.setItem(KEY, mode);
    } catch {
      /* not remembered; still applied */
    }
    set({ mode });
  },
}));

/**
 * A tool that wants a body when nothing is picked and there is only one: that body is picked, and the tool as it
 * is now returned. Null when there is a choice to make, or the tool still does not fit.
 */
export function withOnlyBody(entry: CreateEntry): CreateEntry | null {
  const s = useStore.getState();
  const empty = s.picked.bodies.length === 0 && Object.values(s.picked.faces).every((f) => f.length === 0) && Object.values(s.picked.edges).every((e) => e.length === 0);
  const bodies = readBodies(s.tree);
  if (entry.needs !== "body" || !empty || bodies.length !== 1) return null;
  if (s.pickMode !== "body") s.setPickMode("body");
  s.pickBody(bodies[0]!.id, "replace");
  const now = modelEntries(useModelMode.getState().mode, useStore.getState())
    .flatMap((g) => g.entries ?? [g])
    .find((e) => e.id === entry.id);
  if (now?.enabled === true) return now;
  s.clearPick();
  return null;
}

/**
 * Starts a tool whose pick is missing: turns the pick mode it needs on and says what to click. False when the
 * entry needs none (then its own reason is all there is to say).
 */
export function askForPick(entry: CreateEntry): boolean {
  if (entry.needs === undefined) return false;
  const s = useStore.getState();
  if (entry.needs !== "body" && convertPicked(entry)) return true;
  if (s.pickMode !== entry.needs) {
    s.setPickMode(entry.needs);
    // A picked body turns into all of its faces or edges, which is not the pick this asks for.
    if (entry.needs !== "body") s.clearPick();
  }
  s.pushToast("info", entry.why ?? "Pick what it works on first");
  return true;
}

/**
 * An implicit body has no edges to click, and its faces are its field's: a tool that wants one makes the body's
 * exact solid first and then asks for the pick on that. False when the pick is not one implicit body.
 */
function convertPicked(entry: CreateEntry): boolean {
  const s = useStore.getState();
  const held = [...new Set([...s.picked.bodies, ...Object.keys(s.picked.faces).filter((p) => s.picked.faces[p]!.length > 0)])];
  const only = held.length === 1 ? held[0]! : null;
  if (only === null || findNode(s.tree, only)?.params.family !== "implicit") return false;
  const before = s.lastOperationDone;
  void s
    .execute("operation.create", { type: "to_solid", inputs: [only] })
    .then((made) => {
      const id = (made as { id?: unknown }).id;
      const stop = useStore.subscribe((now) => {
        const done = now.lastOperationDone;
        if (done === before || done === null || done.nodeId !== id) return;
        stop();
        now.setPickMode(entry.needs!);
        now.clearPick();
        now.pushToast("info", `Made exact for this tool. ${entry.why ?? ""}`);
      });
      window.setTimeout(stop, 60_000);
    })
    .catch(() => undefined); // `execute` raised the toast: a lattice has no exact solid
  return true;
}
