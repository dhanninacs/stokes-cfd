/**
 * The assistant's own column at the right edge of the window (ADR-0056), as a coding assistant's chat sits
 * beside the editor: full height under the top bar, the viewport narrowing beside it rather than covered.
 * Its top-bar button opens and closes it; the left edge drags its width. Once opened the chat stays mounted
 * while closed, so a long answer keeps streaming and the history survives.
 */
import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import AssistantPanel from "../panels/AssistantPanel";
import { setDockOpen, setDockWidth, useDock } from "./dockStore";
import { useStore } from "../state/store";
import { drawerForCommand, stepForCommand } from "./followModel";
import { selectStep } from "../guided/modeStore";
import { useGuided } from "../guided/modeStore";
import { STEP_STAGE } from "../guided/guidedModel";
import "./dock.css";

export default function AssistantDock() {
  const open = useDock((s) => s.open);
  const mounted = useDock((s) => s.mounted);
  const width = useDock((s) => s.width);
  const drag = useRef<{ x: number; w: number } | null>(null);

  useEffect(() => {
    const move = (e: PointerEvent) => {
      if (drag.current === null) return;
      setDockWidth(drag.current.w + (drag.current.x - e.clientX));
    };
    const up = () => {
      drag.current = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
  }, []);

  if (!mounted) return null;
  return (
    <aside className="assistant-dock" style={{ width, display: open ? undefined : "none" }} aria-label="Assistant" data-ws="assistant-dock">
      <div
        className="assistant-dock-edge"
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize the assistant"
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, w: width };
        }}
      />
      <button type="button" className="assistant-dock-close btn ghost icon" aria-label="Close the assistant" title="Close the assistant" onClick={() => setDockOpen(false)}>
        <X size={14} aria-hidden="true" />
      </button>
      <AssistantPanel />
    </aside>
  );
}

/** Follow the agent: as it runs a command, show the stage (and in Guided mode the step card) and the output
 * tab of that work. Mounted with the app, so it follows whichever window asked. */
export function useAgentFollow(): void {
  const client = useStore((s) => s.client);
  useEffect(() => {
    if (client === null) return;
    return client.onEvent((event, data) => {
      if (event !== "assistant.tool_call" || data.tool !== "stokes_run" || !useDock.getState().follow) return;
      const command = String((data.arguments as { command?: unknown } | undefined)?.command ?? "");
      const step = stepForCommand(command);
      if (step !== null) {
        if (useGuided.getState().mode === "guided") selectStep(step);
        else if (useStore.getState().stage !== STEP_STAGE[step]) useStore.getState().setStage(STEP_STAGE[step]);
      }
      const tab = drawerForCommand(command);
      if (tab !== null) useStore.getState().setDrawerTab(tab);
    });
  }, [client]);
}
