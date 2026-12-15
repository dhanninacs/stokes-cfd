/**
 * Full mode's "Mesh to use" (ADR-0034): the finished meshes kept, one per mesher, and the one a run solves on. The
 * same choice as the Guided Mesh card, through the same call (`chooseMeshResult`: `mesh.use`, then the settings take
 * its mesher), so the tree's "in use" row, the view and the card follow it. Nothing is drawn with one mesh.
 */
import { useMemo } from "react";
import { ChevronsUpDown } from "lucide-react";
import { chooseMeshResult } from "../guided/commands";
import type { ActionState } from "../guided/useAction";
import { useStore } from "../state/store";
import { keptMeshes } from "./meshPanelModel";
import { useMeshContext } from "./meshRun";
import "./runPanel.css";

export default function MeshPicker({ disabled, action }: { disabled: boolean; action: ActionState }) {
  const tree = useStore((s) => s.tree);
  const meshers = useMeshContext((c) => c.meshers);
  const kept = useMemo(() => keptMeshes(tree, new Map((meshers ?? []).map((m) => [m.id, m.label]))), [tree, meshers]);
  if (kept.length === 0) return null;
  return (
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
  );
}
