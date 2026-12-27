/**
 * Full mode's "Mesh to use" (ADR-0034): the finished meshes kept, one per mesher, and the one a run solves on. The
 * same choice as the Guided Mesh card, through the same call (`chooseMeshResult`: `mesh.use`, then the settings take
 * its mesher), so the tree's "in use" row, the view and the card follow it. Nothing is drawn with one mesh.
 */
import { useMemo } from "react";
import { ChevronsUpDown, Columns2 } from "lucide-react";
import { openSideBySide } from "../compare/SideBySide";
import { Button } from "../components/ui";
import { chooseMeshResult } from "../guided/commands";
import type { ActionState } from "../guided/useAction";
import { useStore } from "../state/store";
import { keptMeshes, type KeptMesh } from "./meshPanelModel";
import { useMeshContext } from "./meshRun";
import "./runPanel.css";

/** Opens Side by side on the mesh in use and the next one kept. The Guided Mesh card has it too. */
export function CompareMeshes({ kept }: { kept: readonly KeptMesh[] }) {
  const ids = [...kept].sort((a, b) => Number(b.active) - Number(a.active)).map((k) => k.id);
  return (
    <Button title="Two meshes cut at one place, moved together" onClick={() => openSideBySide(ids)} data-ws="mesh-side-by-side">
      <Columns2 size={13} aria-hidden="true" /> Compare side by side
    </Button>
  );
}

export default function MeshPicker({ disabled, action }: { disabled: boolean; action: ActionState }) {
  const tree = useStore((s) => s.tree);
  const meshers = useMeshContext((c) => c.meshers);
  const kept = useMemo(() => keptMeshes(tree, new Map((meshers ?? []).map((m) => [m.id, m.label]))), [tree, meshers]);
  if (kept.length === 0) return null;
  return (
    <div className="flex flex-col gap-2">
      <label className="guided-field" title="The meshes made so far, one per mesher. The one chosen is shown and is what Run solves on.">
        <span>Mesh to use</span>
        <div className="select-wrap">
          <select
            className="field"
            aria-label="Mesh to use"
            disabled={disabled}
            value={kept.find((k) => k.active)?.id ?? ""}
            onChange={(e) => {
              const chosen = kept.find((k) => k.id === e.target.value);
              if (chosen !== undefined && !chosen.active) void action.run(() => chooseMeshResult(chosen.id, chosen.mesher));
            }}
            data-ws="mesh-use"
          >
            {kept.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </select>
          <ChevronsUpDown size={13} className="select-chevron" aria-hidden="true" />
        </div>
      </label>
      <CompareMeshes kept={kept} />
    </div>
  );
}
