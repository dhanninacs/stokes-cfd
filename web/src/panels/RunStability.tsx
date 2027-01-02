/**
 * Under a finished steady run's numbers: a button that pushes the flow out of balance and solves again, and what came
 * of it. A steady run can converge on a flow that is not stable, and nothing else in the results shows it.
 */
import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck } from "lucide-react";
import { Button } from "../components/ui";
import { useAction } from "../guided/useAction";
import { useStore } from "../state/store";
import type { RunSummary } from "./runApi";
import { checkStability } from "./runControl";
import { readStability, STABILITY_WORDS, worthAsking, type Stability } from "./runStabilityModel";
import "./runPanel.css";

export default function RunStability({ run }: { run: RunSummary | null }) {
  const execute = useStore((s) => s.execute);
  // A check is a run of its own, so its end is the newest run's.
  const newest = useStore((s) => s.run.runs[0]);
  const action = useAction();
  const [found, setFound] = useState<Stability | null>(null);
  const id = worthAsking(run) ? run.id : null;
  const mark = `${newest?.id ?? ""}:${newest?.state ?? ""}`;

  useEffect(() => {
    if (id === null) {
      setFound(null);
      return;
    }
    let live = true;
    execute("run.stability", { run: id }, { silent: true })
      .then((raw) => live && setFound(readStability(raw)))
      .catch(() => live && setFound(null)); // an older server has no check
    return () => {
      live = false;
    };
  }, [id, mark, execute]);

  if (id === null || found === null) return null;
  if (found.state === "unchecked") {
    if (!found.checkable) return null;
    return (
      <div className="mesh-actions">
        <Button
          title="Pushes the flow out of balance, solves again and sees whether it comes back. A symmetric flow can look converged and not be stable."
          disabled={action.busy}
          onClick={() => void action.run(() => checkStability(id))}
          data-ws="run-check-stable"
        >
          Check it is stable
        </Button>
        {action.error !== "" && (
          <p role="alert" className="mesh-error">
            {action.error}
          </p>
        )}
      </div>
    );
  }
  const good = found.state === "holds";
  const Icon = good ? CircleCheck : CircleAlert;
  return (
    <ul className="run-why" aria-label="Whether the flow is stable" data-ws="run-stability" data-state={found.state}>
      <li data-severity={found.state === "left" ? "error" : good || found.state === "running" ? "info" : "warning"}>
        <Icon size={13} aria-hidden="true" />
        <span title={found.message}>{STABILITY_WORDS[found.state]}</span>
      </li>
    </ul>
  );
}
