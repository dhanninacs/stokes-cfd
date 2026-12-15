/**
 * The runs that wait their turn (`run.queue`): one component for the Guided Run card and the Full Run panel.
 *
 * While something solves it offers "Queue this set-up", which takes the case as it is now and runs it afterwards,
 * so the user can change a value and queue the next one. Below it, what solves, what waits (each can be moved up or
 * taken out) and what has ended. It shows nothing while nothing has been queued.
 */
import { useCallback, useEffect, useState } from "react";
import { ArrowUp, LoaderCircle, X } from "lucide-react";
import { Button, IconButton } from "../components/ui";
import { useStore } from "../state/store";
import { isQueueEvent, readQueue, rowsOf, type RunQueueList } from "./runQueueModel";

const EMPTY: RunQueueList = { running: [], waiting: [], done: [] };

export default function RunQueue({ active }: { active: boolean }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const connected = useStore((s) => s.connected);
  const project = useStore((s) => s.project?.path ?? null);
  const [list, setList] = useState<RunQueueList>(EMPTY);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const call = useCallback(
    async (method: string, params: Record<string, unknown> = {}) => {
      try {
        setList(readQueue(await execute(method, params, { silent: true })));
        setError("");
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [execute],
  );

  useEffect(() => {
    if (connected && project !== null) void call("run.queue");
    else setList(EMPTY);
  }, [connected, project, call]);

  useEffect(() => {
    if (!client) return;
    return client.onEvent((event) => {
      if (isQueueEvent(event)) void call("run.queue");
    });
  }, [client, call]);

  const enqueue = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const reply = (await execute("run.start", { queue: true }, { silent: true })) as { reused?: boolean };
      setError("");
      if (reply.reused === true) useStore.getState().pushToast("info", "This set-up has been solved already; its result is current.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const rows = rowsOf(list);
  const solving = active || list.running.length > 0;
  if (!solving && rows.length === 0 && error === "") return null;
  return (
    <div className="run-queue" data-ws="run-queue">
      {solving && (
        <div className="guided-actions">
          <Button disabled={busy} title="Solve the case as it is now when the others have finished; you can go on changing it" onClick={() => void enqueue()} data-ws="run-queue-add">
            Queue this set-up
          </Button>
        </div>
      )}
      {rows.length > 0 && (
        <table className="task-table" aria-label="Queue">
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.state}-${row.id}`} data-ws="run-queue-row" data-state={row.state}>
                <td title={row.error || row.label}>{row.label}</td>
                <td className="muted" title={row.error || undefined}>
                  {row.state === "running" && <LoaderCircle size={11} className="mesh-spin" aria-hidden="true" />} {row.word}
                </td>
                <td className="num">
                  {row.state === "waiting" && row.place > 0 && (
                    <IconButton label={`Move ${row.label} up`} onClick={() => void call("run.queue_move", { entry: row.id, place: row.place - 1 })}>
                      <ArrowUp size={13} />
                    </IconButton>
                  )}
                  {(row.state === "waiting" || row.state === "running") && (
                    <IconButton label={row.state === "waiting" ? `Take ${row.label} out` : `Stop ${row.label}`} onClick={() => void call("run.queue_cancel", { entry: row.id })}>
                      <X size={13} />
                    </IconButton>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error !== "" && (
        <p role="alert" className="task-warning-text">
          {error}
        </p>
      )}
    </div>
  );
}
