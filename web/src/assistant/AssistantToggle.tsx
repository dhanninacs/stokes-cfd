/** The top bar's Assistant button (ADR-0056): opens and closes the assistant's column. Lit while open; a
 * pulsing dot while the assistant works with its column closed. Shown with a project open, as Fast is. */
import { Bot } from "lucide-react";
import { useEffect, useState } from "react";
import { Tooltip } from "../components/Tooltip";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { toggleDock, useDock } from "./dockStore";

export function AssistantToggle() {
  const project = useStore((s) => s.project);
  const client = useStore((s) => s.client);
  const open = useDock((s) => s.open);
  const [working, setWorking] = useState(false);
  useEffect(() => {
    if (client === null) return;
    return client.onEvent((event) => {
      if (event === "assistant.asked") setWorking(true);
      if (event === "assistant.done" || event.endsWith("_failed")) setWorking(false);
    });
  }, [client]);
  if (project === null) return null;
  const tip = open ? "Hide the assistant" : working ? "The assistant is working: show it" : "Assistant: a local AI that sets up, meshes and runs the case";
  return (
    <Tooltip label={tip} side="bottom" describe={false}>
      <Button variant="ghost" active={open} aria-pressed={open} aria-label="Assistant" onClick={toggleDock} data-ws-item="assistant-toggle" data-ws="assistant-toggle">
        <Bot size={15} aria-hidden="true" />
        <span className="tb-tree-label">Assistant</span>
        {working && !open && <span className="fast-live-dot" aria-label="working" />}
      </Button>
    </Tooltip>
  );
}
