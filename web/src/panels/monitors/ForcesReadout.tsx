/**
 * The pressure and viscous force on each wall of a finished run (`results.forces`), for any run: no monitor is needed.
 * The host reads the case once, on demand, because a large one takes a while; the event says when it is ready.
 */
import { Fragment, useCallback, useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Note } from "../../components/Note";
import { Button } from "../../components/ui";
import { ErrorLine } from "../../guided/controls";
import { messageOf } from "../../guided/commands";
import { useStore } from "../../state/store";
import { saveTextFile } from "../monitorsExport";
import { csvFileName, formatMonitor } from "../monitorsModel";
import type { RunSummary } from "../runApi";
import { forcesCsv, readForces, type ForcesAnswer, type WallForce } from "./monitorApi";

const PARTS = ["pressure", "viscous", "total"] as const;
const PART_LABEL = { pressure: "Pressure", viscous: "Viscous", total: "Total" } as const;
const HEADS = ["Wall", "Part", "x", "y", "z"];

/** The last answer read, so closing the panel or changing the mode does not ask for the same finished run again. */
let kept: { run: string; answer: ForcesAnswer } | null = null;

function rowsOf(wall: WallForce) {
  // Round-off of sums that cancel (1e-14 N beside 1e-6 N) is shown as the zero it is; the CSV keeps every digit.
  const largest = Math.max(...PARTS.flatMap((part) => wall[part].map(Math.abs)));
  return PARTS.map((part) => (
    <tr key={part}>
      <th scope="row">{part === "pressure" ? wall.name : ""}</th>
      <td className="muted">{PART_LABEL[part]}</td>
      {wall[part].map((v, i) => (
        <td key={i} className="mesh-q-value">
          {formatMonitor(Math.abs(v) < 1e-6 * largest ? 0 : v)}
        </td>
      ))}
    </tr>
  ));
}

export default function ForcesReadout({ run }: { run: RunSummary | null }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const id = run !== null && run.kind !== "mesh" && (run.state === "done" || run.state === "done_unconverged") ? run.id : null;
  const [found, setFound] = useState<{ run: string; answer: ForcesAnswer } | null>(kept);
  const [error, setError] = useState("");
  const ask = useCallback(() => {
    if (id === null) return;
    setError("");
    execute("results.forces", { run: id }, { silent: true })
      .then((raw) => {
        const next = { run: id, answer: readForces(raw) };
        if (!next.answer.reading) kept = next;
        setFound(next);
      })
      .catch((err: unknown) => {
        setFound(null);
        setError(messageOf(err));
      });
  }, [execute, id]);
  useEffect(() => {
    setError("");
  }, [id]);
  useEffect(() => {
    if (client === null || id === null) return;
    return client.onEvent((event, data) => {
      if (data.run_id !== id) return;
      if (event === "results.forces_ready") ask();
      if (event === "results.forces_failed") {
        setFound(null);
        setError(typeof data.message === "string" ? data.message : "The forces could not be read.");
      }
    });
  }, [client, id, ask]);
  if (id === null || run === null) return null;
  const answer = found?.run === id ? found.answer : null;
  const save = (ready: ForcesAnswer) => void saveTextFile(csvFileName(run).replace(/-monitors\.csv$/, "-forces.csv"), forcesCsv(ready), "Export the wall forces");
  return (
    <div data-ws="results-forces">
      <div className="section-title" title="The force of the fluid on each wall at the last iteration, in newtons">
        Forces on walls (N)
      </div>
      {(answer === null || answer.reading) && (
        <div className="mesh-actions">
          <Button disabled={answer !== null} title="Add up the pressure and the wall shear stress over each wall" onClick={ask} data-ws="forces-read">
            {answer !== null ? "Reading…" : "Work out forces"}
          </Button>
        </div>
      )}
      {answer !== null && !answer.reading && answer.walls.length === 0 && <Note>No walls in this run</Note>}
      {answer !== null && !answer.reading && answer.walls.length > 0 && (
        <>
          <table className="mesh-quality" aria-label="Forces on the walls" data-ws="forces-table">
            <thead>
              <tr>
                {HEADS.map((h) => (
                  <th key={h} scope="col" className="muted">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {answer.walls.map((w) => (
                <Fragment key={w.name}>{rowsOf(w)}</Fragment>
              ))}
              {answer.walls.length > 1 && answer.total !== null && rowsOf({ ...answer.total, name: "All walls" })}
            </tbody>
          </table>
          <div className="mesh-actions">
            <Button aria-label="Export the forces as CSV" title="Save the forces as a CSV file" onClick={() => save(answer)} data-ws="forces-csv">
              <Download size={13} aria-hidden="true" />
              CSV
            </Button>
          </div>
        </>
      )}
      <ErrorLine text={error} />
    </div>
  );
}
