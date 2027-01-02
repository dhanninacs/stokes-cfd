/**
 * Is this run's mesh fine enough for a large-eddy simulation (`results.les_check`)? Shown when the run has the field
 * that says so. The host reads the case on demand, as for the forces; the event says when it is ready.
 */
import { useCallback, useEffect, useState } from "react";
import { Note } from "../../components/Note";
import { Button } from "../../components/ui";
import { ErrorLine } from "../../guided/controls";
import { messageOf } from "../../guided/commands";
import { useStore } from "../../state/store";
import type { RunSummary } from "../runApi";
import { showVariable } from "../variablesControl";
import { LES_VARIABLES, readLes, type LesAnswer } from "./lesApi";

export default function LesReadout({ run }: { run: RunSummary | null }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const data = useStore((s) => s.results.data);
  const id = run?.id ?? null;
  const field = data !== null && data.run === id ? data.fields.find((f) => LES_VARIABLES.includes(f.name))?.name : undefined;
  const [found, setFound] = useState<{ run: string; answer: LesAnswer } | null>(null);
  const [refined, setRefined] = useState(false);
  const [error, setError] = useState("");
  const failed = useCallback((err: unknown) => {
    setFound(null);
    setError(messageOf(err));
  }, []);
  const ask = useCallback(() => {
    if (id === null) return;
    setError("");
    execute("results.les_check", { run: id }, { silent: true })
      .then((raw) => setFound({ run: id, answer: readLes(raw) }))
      .catch(failed);
  }, [execute, failed, id]);
  useEffect(() => {
    setError("");
    setRefined(false);
  }, [id]);
  useEffect(() => {
    if (client === null || id === null) return;
    return client.onEvent((event, payload) => {
      if (payload.run_id !== id) return;
      if (event === "results.les_ready") ask();
      if (event === "results.les_failed") failed(new Error(typeof payload.message === "string" ? payload.message : "The mesh could not be checked."));
    });
  }, [client, id, ask, failed]);
  if (field === undefined) return null;
  const answer = found?.run === id ? found.answer : null;
  const next = answer?.next ?? null;
  const refine = () => {
    if (next === null) return;
    setError("");
    execute(next.command, next.params)
      .then(() => setRefined(true))
      .catch((err: unknown) => setError(messageOf(err)));
  };
  return (
    <div data-ws="results-les">
      <div className="section-title" title="Whether the cells are small enough to resolve the large eddies">
        Mesh for LES
      </div>
      {answer !== null && !answer.reading && <Note>{refined ? `${answer.says} The refinement is set: generate the mesh again.` : answer.says}</Note>}
      <div className="mesh-actions">
        {(answer === null || answer.reading) && (
          <Button disabled={answer !== null} title="Compare the cells with the size of the large eddies" onClick={ask} data-ws="les-read">
            {answer !== null ? "Reading…" : "Check the mesh"}
          </Button>
        )}
        {next !== null && !refined && (
          <Button title="Ask for cells a fifth of the eddies' size the next time the mesh is made" onClick={refine} data-ws="les-refine">
            Refine there
          </Button>
        )}
        {answer !== null && !answer.reading && (
          <Button title="Colour the model by it" onClick={() => void showVariable(field).catch((err: unknown) => setError(messageOf(err)))} data-ws="les-show">
            Show on the model
          </Button>
        )}
      </div>
      <ErrorLine text={error} />
    </div>
  );
}
