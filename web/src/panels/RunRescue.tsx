/**
 * What to do about a run that diverged, failed or stopped short, under the Run button in both modes: the reason in
 * plain words, what it was judged from, and the changes that help, each applied with one press. A press is one
 * `solve.configure` (one undo step); the run is started by the user, not by the press.
 */
import { useEffect, useState } from "react";
import { CircleAlert } from "lucide-react";
import { Button } from "../components/ui";
import { Note } from "../components/Note";
import { useAction } from "../guided/useAction";
import { useStore } from "../state/store";
import type { RunSummary } from "./runApi";
import { configureSolve } from "./runControl";
import { CAUSE_WORDS, needsDiagnosis, readDiagnosis, stillLoading, type Diagnosis, type RunFix } from "./runRescueModel";
import "./runPanel.css";

export default function RunRescue({ run, onMesh }: { run: RunSummary | null; onMesh: () => void }) {
  const execute = useStore((s) => s.execute);
  const action = useAction();
  const [found, setFound] = useState<Diagnosis | null>(null);
  const [applied, setApplied] = useState("");
  const id = run !== null && needsDiagnosis(run) ? run.id : null;
  const state = run?.state ?? "";

  useEffect(() => {
    setFound(null);
    setApplied("");
    if (id === null) return;
    let live = true;
    let timer = 0;
    let tries = 0;
    const ask = () => {
      execute("run.diagnose", { run: id }, { silent: true })
        .then((raw) => {
          if (!live) return;
          // A reopened run's history comes back from its host first; a minute is the chart's own wait for it.
          if (stillLoading(raw) && tries++ < 30) timer = window.setTimeout(ask, 2000);
          else setFound(readDiagnosis(raw));
        })
        .catch(() => undefined); // an older server: the state line already says how the run ended
    };
    ask();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [id, state, execute]);

  if (id === null || found === null || found.run !== id) return null;
  const apply = (fix: RunFix) => {
    if (fix.configure === null) {
      onMesh();
      return;
    }
    const values = fix.configure;
    void action.run(async () => {
      await configureSolve({ values });
      setApplied(fix.label);
    });
  };
  return (
    <div className="run-rescue" role="group" aria-label="What went wrong" data-ws="run-rescue" data-cause={found.cause}>
      <ul className="run-why">
        <li data-severity={found.cause === "iteration_limit" ? "warning" : "error"}>
          <CircleAlert size={13} aria-hidden="true" />
          <span title={found.message}>{CAUSE_WORDS[found.cause]}</span>
        </li>
      </ul>
      {(found.diverged ? found.evidence : [found.message]).filter((line) => line !== "").map((line) => (
        <p key={line} className="muted mesh-hint" data-ws="run-rescue-why">
          {line.charAt(0).toUpperCase() + line.slice(1)}
        </p>
      ))}
      {applied === "" && found.fixes.length > 0 && (
        <div className="guided-actions">
          {found.fixes.map((fix) => (
            <Button key={fix.id} title={fix.detail} disabled={action.busy} onClick={() => apply(fix)} data-ws={`run-fix-${fix.id}`}>
              {fix.label}
            </Button>
          ))}
        </div>
      )}
      {applied !== "" && (
        <Note tip={`${applied}: set in the solver settings. Undo takes it back.`} data-ws="run-rescue-applied">
          {found.cause === "iteration_limit" ? "Set. Press Resume to go on" : "Set. Press Run to try again"}
        </Note>
      )}
      {action.error !== "" && (
        <p role="alert" className="mesh-error">
          {action.error}
        </p>
      )}
    </div>
  );
}
