/**
 * "Mesh every body": shown on the Mesh card when more than one body has a material and the chosen mesher meshes
 * the fluid alone unless told otherwise. A plate with a heater on it was left out of the mesh without a word.
 * Each mesher has its own setting for it (`separate_bodies`, `shared_faces`); `everyBodySetting` picks it.
 */
import { useMemo } from "react";
import type { NodeSummary } from "../../api/types";
import { Switch } from "../../components/ui";
import { everyBodySetting } from "../../panels/meshControls";
import { useStore } from "../../state/store";
import { readBodies, simulatedBodies } from "../guidedTree";

export default function EveryBody({ settings, mesher, disabled, configure }: { settings: NodeSummary | null; mesher: string; disabled: boolean; configure: (values: Record<string, unknown>) => void }) {
  const tree = useStore((s) => s.tree);
  const bodies = useMemo(() => simulatedBodies(readBodies(tree)).filter((b) => b.region !== undefined), [tree]);
  const name = everyBodySetting(mesher, settings?.params ?? {});
  if (bodies.length < 2 || name === null) return null;
  const on = settings?.params[name] === true;
  const others = bodies.filter((b) => b.primary !== true).slice(0, 3).map((b) => b.name);
  return (
    <Switch
      checked={on}
      label="Mesh every body"
      description={on ? `${bodies.length} bodies, coupled where they touch` : `Off leaves out ${others.join(", ")}`}
      disabled={disabled}
      onChange={(next) => configure({ [name]: next })}
    />
  );
}
