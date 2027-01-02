/**
 * "Refine until it settles": mesh, solve, refine where the run changes most, and again, until the answer stands
 * still. One component for the Sizing page and the Guided Mesh card, as the independence check is. It starts,
 * stops, resumes and removes the newest rounds (`mesh.adapt_*`), follows them by their `mesh_rounds.*` events, and
 * takes the last one over.
 */
import { useCallback, useEffect, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { formatCount } from "./meshPanelModel";
import { NOTHING_YET } from "./meshStudyModel";
import { FOLLOW, movedWord, readRounds, resumable, roundWord, type Rounds } from "./meshRoundsModel";

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function MeshRounds({ disabled }: { disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const connected = useStore((s) => s.connected);
  const [found, setFound] = useState<Rounds | null>(null);
  const [field, setField] = useState("U");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    try {
      setFound(readRounds(await execute("mesh.adapt_result", {}, { silent: true, expected: NOTHING_YET })));
    } catch {
      // A project that was never saved has none
      setFound(null);
    }
  }, [execute]);

  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    if (!client) return;
    return client.onEvent((event) => {
      if (event.startsWith("mesh_rounds.")) void reload();
    });
  }, [client, reload]);

  const run = async (method: string, params: Record<string, unknown> = {}) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await execute(method, params, { silent: true });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const running = found?.state === "running";
  return (
    <div className="mesh-study flex flex-col gap-2" data-ws="mesh-rounds" data-state={found?.state ?? "none"}>
      <label className="guided-field">
        <span>Refine at</span>
        <select className="field" aria-label="What to refine at" value={field} disabled={running} onChange={(e) => setField(e.target.value)} data-ws="mesh-rounds-field">
          {FOLLOW.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </select>
      </label>
      <div className="guided-actions">
        {!running && (
          <Button
            disabled={disabled || busy || !connected}
            title="Mesh and solve a copy of the project, halve the cells where the flow changes most, and repeat until the answer moves by less than 1 %"
            onClick={() => void run("mesh.adapt_rounds", { field })}
            data-ws="mesh-rounds-start"
          >
            {found === null ? "Refine until it settles" : "Refine again"}
          </Button>
        )}
        {running && (
          <Button disabled={busy} title="Stop here; finished rounds are kept" onClick={() => void run("mesh.adapt_cancel")} data-ws="mesh-rounds-cancel">
            Cancel
          </Button>
        )}
        {found !== null && resumable(found) && (
          <Button disabled={disabled || busy} title="Go on from the round it was in" onClick={() => void run("mesh.adapt_resume", { adaptation: found.id })} data-ws="mesh-rounds-resume">
            Resume
          </Button>
        )}
        {found?.usable && (
          <Button disabled={disabled || busy} title="Put the last round's refinement and its run into this project. Mesh again to have its mesh." onClick={() => void run("mesh.adapt_use", { adaptation: found.id })} data-ws="mesh-rounds-use">
            Use it
          </Button>
        )}
        {found !== null && !running && (
          <Button variant="ghost" disabled={busy} title="Delete these rounds with their meshes and runs" onClick={() => void run("mesh.adapt_remove", { adaptation: found.id })} data-ws="mesh-rounds-remove">
            Remove
          </Button>
        )}
      </div>
      {found === null && <Note tip="Start from a coarse mesh: the small cells then go only where this flow needs them. Needs a cfMesh type with StokesMesh.">Up to five meshes, one after another</Note>}
      {found !== null && (
        <table className="task-table">
          <thead>
            <tr>
              <th scope="col">Mesh</th>
              <th scope="col" className="num">
                Cells
              </th>
              <th scope="col" className="num">
                {found.heading === "" ? "State" : found.heading}
              </th>
              <th scope="col" className="num">
                Moved
              </th>
            </tr>
          </thead>
          <tbody>
            {found.rounds.map((round) => (
              <tr key={round.name} title={round.error === "" ? undefined : round.error}>
                <td>{round.name}</td>
                <td className="num">{round.cells > 0 ? formatCount(round.cells) : ""}</td>
                <td className="num whitespace-nowrap">
                  {round.state === "running" && <LoaderCircle size={11} className="mesh-spin inline-block" aria-hidden="true" />} {roundWord(round)}
                </td>
                <td className="num">{movedWord(round.moved)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {found !== null && found.verdict !== "" && (
        <p className="task-note" data-ws="mesh-rounds-answer">
          {found.verdict}
        </p>
      )}
      {found?.cautions.map((caution) => (
        <p key={caution} className="task-note task-warning">
          {caution}
        </p>
      ))}
      {(error !== "" || (found?.error ?? "") !== "") && (
        <p role="alert" className="task-warning-text" data-ws="mesh-rounds-error">
          {error !== "" ? error : found?.error}
        </p>
      )}
    </div>
  );
}
