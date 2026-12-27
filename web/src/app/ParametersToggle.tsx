/**
 * The top bar's Parameters button: shows and hides the Parameters window (ADR-0065), as Fast beside it does for
 * its panel. Shown with a project open.
 */
import { SlidersHorizontal } from "lucide-react";
import { Tooltip } from "../components/Tooltip";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { movePanel } from "../workspace/arrange";
import { panelShown } from "../workspace/geometry";
import { useWorkspace } from "../workspace/store";

const ID = "parameters";

/** Shows the window, or puts it away. */
export function toggleParameters(): void {
  const workspace = useWorkspace.getState();
  if (panelShown(workspace.document.layout, ID)) {
    void workspace.setValue(["layout"], movePanel(workspace.document.layout, ID, { kind: "hidden" }));
    return;
  }
  // Imported at the press: the registry is not pulled into the top bar.
  void import("../panels/paletteItems").then((m) => m.openPanelById(ID));
}

export function ParametersToggle() {
  const project = useStore((s) => s.project);
  const shown = useWorkspace((s) => panelShown(s.document.layout, ID));
  if (project === null) return null;
  return (
    <Tooltip label={shown ? "Hide the parameters" : "Parameters: name the case's values and change them in one place"} side="bottom" describe={false}>
      <Button variant="ghost" active={shown} aria-pressed={shown} aria-label="Parameters" onClick={toggleParameters} data-ws-item="parameters-toggle" data-ws="parameters-toggle">
        <SlidersHorizontal size={15} aria-hidden="true" />
        <span className="tb-tree-label">Parameters</span>
      </Button>
    </Tooltip>
  );
}
