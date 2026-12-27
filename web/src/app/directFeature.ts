/**
 * Fillet, Chamfer and Push/pull without a card (ADR-0065): press the tool with its edges or faces picked, and the
 * feature is there at a size that suits the body, with its handle and its field open to drag or type over. When
 * that size does not fit, the step is taken back and the ordinary card opens with what the server said.
 */
import { findNode, useStore } from "../state/store";
import { pickAsMembers } from "../state/tagMembers";
import { currentScene } from "../viewport/scene";
import { requestPullFocus } from "../direct/ghostState";
import { selectWhenDone } from "../direct/flow";
import { depthText } from "../direct/pull";
import { startSize } from "../direct/sizeModel";
import type { CreateEntry } from "./createEntries";

/** The tools that start this way: the size they set, and its share of the body's diagonal to begin with. */
const DIRECT: Readonly<Record<string, { size: string; share: number; key: "faces" | "edges" }>> = {
  "solid-fillet": { size: "size", share: 0.02, key: "edges" },
  "solid-chamfer": { size: "size", share: 0.02, key: "edges" },
  "solid-push": { size: "distance", share: 0.05, key: "faces" },
};

/** Makes the feature at once; false when the tool is not one of these, and the caller opens its card. */
export function startDirect(tool: CreateEntry): boolean {
  const direct = DIRECT[tool.id];
  const op = tool.op;
  if (direct === undefined || op === undefined) return false;
  const s = useStore.getState();
  const members = pickAsMembers(s.picked, direct.key === "edges" ? "edge" : "face")?.members ?? [];
  const part = members[0]?.part;
  if (part === undefined) return false;
  const box = currentScene()?.sourceBounds(part) ?? null;
  const diagonal = box === null ? 0 : Math.hypot(...box.max.map((v, k) => v - box.min[k]!)) * 1000;
  const params = { ...tool.params, [direct.key]: members, [direct.size]: depthText(startSize(diagonal, direct.share)) };
  void (async () => {
    try {
      const made = (await s.execute("operation.create", { type: op, inputs: [part], params })) as { id?: unknown };
      if (typeof made.id !== "string") return;
      requestPullFocus(made.id);
      selectWhenDone(made.id);
      orCard(made.id, tool);
    } catch {
      /* `execute` raised the toast */
    }
  })();
  return true;
}

/** If the run of `opId` fails, takes the step back (its body would stay hidden) and opens the tool's card. */
function orCard(opId: string, tool: CreateEntry): void {
  const picked = useStore.getState().picked;
  const mode = useStore.getState().pickMode;
  const stop = useStore.subscribe((s) => {
    const node = findNode(s.tree, opId);
    if (node === null || (node.status !== "failed" && node.status !== "ok")) return;
    stop();
    window.clearTimeout(timer);
    if (node.status === "ok") return;
    void (async () => {
      const info = (await s.execute("operation.info", { op: opId }, { silent: true }).catch(() => null)) as { error?: unknown } | null;
      await s.execute("history.undo", {}).catch(() => undefined);
      const now = useStore.getState();
      now.setPickMode(mode);
      useStore.setState({ picked });
      now.openOperation(tool.op!, tool.params);
      now.setOperationError(typeof info?.error === "string" ? info.error : "It did not work out at this size");
    })();
  });
  const timer = window.setTimeout(stop, 60_000);
}
