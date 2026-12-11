/**
 * The top bar's `Fast` button (ADR-0047): puts the Fast mode panel on screen.
 *
 * The panel is hidden in every stock layout, and the palette lists the raw `fast.*` commands above
 * "Open Fast mode", so without a button the preview could not be found (GUI review, 2026-11-22). It
 * is lit while a preview runs: the lattice keeps stepping with the panel put away, and this is then
 * the one sign of it, and the way back to Stop. Shown with a project open only.
 *
 * **A toggle, like Tree beside it** (2026-11-25): a press shows the panel, a second press puts it away. It is
 * lit while the panel is on screen; a preview that keeps running with the panel away shows as a pulsing dot.
 */
import { Zap } from "lucide-react";
import { Tooltip } from "../components/Tooltip";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { movePanel } from "../workspace/arrange";
import { panelShown } from "../workspace/geometry";
import { useWorkspace } from "../workspace/store";
import { previewRuns } from "./fastModel";
import { useFastStore } from "./fastStore";

function openFastPanel(): void {
  // Imported at the press, as `panelOpen.ts` does: the registry is not pulled into the top bar.
  void import("../panels/paletteItems").then((m) => m.openPanelById("fast"));
}

/** Put the panel away, as its own close button does; the preview keeps running. */
function hideFastPanel(): void {
  const workspace = useWorkspace.getState();
  void workspace.setValue(["layout"], movePanel(workspace.document.layout, "fast", { kind: "hidden" }));
}

export function FastToggle() {
  const project = useStore((s) => s.project);
  const running = useFastStore((s) => s.frame !== null || previewRuns(s.status?.state));
  const shown = useWorkspace((s) => panelShown(s.document.layout, "fast"));
  if (project === null) return null;
  const tip = shown ? "Hide the Fast mode panel" : running ? "Fast mode is running: show its panel" : "Fast mode: a quick GPU preview of the flow";
  return (
    <Tooltip label={tip} side="bottom" describe={false}>
      <Button variant="ghost" active={shown} aria-pressed={shown} aria-label="Fast mode" onClick={shown ? hideFastPanel : openFastPanel} data-ws-item="fast-toggle" data-ws="fast-toggle">
        <Zap size={15} aria-hidden="true" />
        <span className="tb-tree-label">Fast</span>
        {running && !shown && <span className="fast-live-dot" aria-label="running" />}
      </Button>
    </Tooltip>
  );
}
