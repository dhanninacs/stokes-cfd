/**
 * What this computer can run, on the start screen: one line from `setup.readiness`, so a missing OpenFOAM is found
 * before a set-up and not at the first mesh. Pressing it opens Settings, where the missing piece is got. The first
 * answer probes the computer for a few seconds; nothing shows until it is there.
 */
import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck } from "lucide-react";
import { useStore } from "../state/store";
import { runAction } from "./actions";
import { readinessLine, type Readiness } from "./startReadinessModel";

export default function StartReadiness({ connected }: { connected: boolean }) {
  const [answer, setAnswer] = useState<Readiness | null>(null);
  useEffect(() => {
    if (!connected) return;
    let live = true;
    void useStore
      .getState()
      .execute("setup.readiness", {}, { silent: true })
      .then((reply) => live && setAnswer(readinessLine(reply)))
      .catch(() => undefined); // an older server has no such command: no line
    return () => {
      live = false;
    };
  }, [connected]);
  if (answer === null) return null;
  const Icon = answer.ready ? CircleCheck : CircleAlert;
  return (
    <button type="button" className="start-ready no-drag" data-ready={answer.ready || undefined} title={answer.detail} onClick={() => runAction("app.settings")} data-ws="start-readiness">
      <Icon size={14} aria-hidden="true" />
      <span>{answer.text}</span>
    </button>
  );
}
