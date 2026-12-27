/**
 * The timeline (ADR-0065): the model's features in the order they are made, over the build tools. A click selects
 * a feature and shows its values, a double-click edits its sketch; one that is being built, is out of date or
 * failed says so by its mark, and why in its tooltip. The order is the tree's own, which is the order they run in.
 */
import { useMemo } from "react";
import { LoaderCircle } from "lucide-react";
import { Tooltip } from "../components/Tooltip";
import { useStore } from "../state/store";
import { isDrawnSketch } from "../sketch/drawnSketch";
import { editBody } from "./editOperation";
import { TOOL_ICONS } from "./buildTools";
import { featuresOf, featureTool, type Feature } from "./timelineModel";

export default function Timeline() {
  const tree = useStore((s) => s.tree);
  const selected = useStore((s) => s.selectedId);
  const running = useStore((s) => s.operations);
  const features = useMemo(() => featuresOf(tree), [tree]);
  if (features.length === 0) return null;
  return (
    <nav className="timeline glass" aria-label="Features, in order" data-ws="timeline">
      {features.map((f) => (
        <Item key={f.id} feature={f} current={selected === f.id} running={running[f.id] !== undefined} />
      ))}
    </nav>
  );
}

function Item({ feature, current, running }: { feature: Feature; current: boolean; running: boolean }) {
  const select = useStore((s) => s.select);
  const Icon = TOOL_ICONS[featureTool(feature)];
  const state = running ? "running" : feature.state;
  const said = running ? "building" : feature.state === "failed" ? feature.error || "it failed" : feature.state === "stale" ? "out of date" : "";
  const edit = () => {
    const made = feature.outputs[0];
    if (isDrawnSketch(feature.node) && made !== undefined) editBody(made);
    else select(feature.id);
  };
  return (
    <Tooltip label={`${feature.name}: ${feature.title}${said === "" ? "" : `, ${said}`}`} side="top" describe={false}>
      <button type="button" className="timeline-item" data-state={state} aria-current={current || undefined} aria-label={`${feature.name}, ${feature.title}${said === "" ? "" : `, ${said}`}`} onClick={() => select(feature.id)} onDoubleClick={edit}>
        {running ? <LoaderCircle size={14} className="mesh-spin" aria-hidden="true" /> : Icon ? <Icon size={15} strokeWidth={1.7} aria-hidden="true" /> : <span className="timeline-letter">{feature.title.charAt(0)}</span>}
      </button>
    </Tooltip>
  );
}
