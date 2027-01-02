/**
 * "Compare meshes": mesh the case several ways on copies, see cells and quality side by side, and take one. One
 * component for the Sizing page and the Guided Mesh card, as the independence check is. It follows `mesh.try` by its
 * `mesh_trial.*` events, so a comparison an agent started shows here too.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { useStore } from "../state/store";
import { formatCount } from "./meshPanelModel";
import { useMeshContext } from "./meshRun";
import { NOTHING_YET } from "./meshStudyModel";
import { canUse, readTrials, trialChoices, trialVariants, trialWord } from "./meshTrialsModel";

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

const figure = (value: number | null, digits: number): string => (value === null ? "" : value.toFixed(digits));

export default function MeshTrials({ mesher, disabled }: { mesher: string; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const client = useStore((s) => s.client);
  const connected = useStore((s) => s.connected);
  const meshers = useMeshContext((s) => s.meshers);
  const choices = useMemo(() => trialChoices(meshers, mesher), [meshers, mesher]);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set(["half_the_cells", "twice_the_cells"]));
  const [reply, setReply] = useState<unknown>(null);
  const [used, setUsed] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const found = useMemo(() => readTrials(reply, choices), [reply, choices]);

  const reload = useCallback(async () => {
    try {
      setReply(await execute("mesh.trials", {}, { silent: true, expected: NOTHING_YET }));
    } catch {
      // Nothing tried yet, or a project that was never saved
      setReply(null);
    }
  }, [execute]);

  useEffect(() => {
    if (connected) void reload();
  }, [connected, reload]);

  useEffect(() => {
    if (!client) return;
    return client.onEvent((event) => {
      if (event.startsWith("mesh_trial.")) void reload();
    });
  }, [client, reload]);

  const run = async (method: string, params: Record<string, unknown> = {}) => {
    if (busy) return false;
    setBusy(true);
    setError("");
    setUsed("");
    try {
      await execute(method, params, { silent: true });
      await reload();
      return true;
    } catch (err) {
      setError(messageOf(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const toggle = (key: string) =>
    setPicked((old) => {
      const next = new Set(old);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  const use = async (name: string, label: string) => {
    if (found !== null && (await run("mesh.try_use", { variant: name, trial: found.id }))) setUsed(label);
  };

  const variants = trialVariants(choices, picked);
  const running = found?.running === true;
  return (
    <div className="mesh-study flex flex-col gap-2" data-ws="mesh-trials" data-state={found === null ? "none" : running ? "running" : "done"}>
      {!running && (
        <div role="group" aria-label="What to try">
          {choices.map((c) => (
            <label key={c.key} className="mb-1 flex items-center gap-2 text-[12.5px]">
              <input type="checkbox" checked={picked.has(c.key)} disabled={disabled || busy} onChange={() => toggle(c.key)} data-ws={`mesh-trial-${c.key}`} />
              <span>{c.label}</span>
            </label>
          ))}
        </div>
      )}
      <div className="guided-actions">
        {!running && (
          <Button
            disabled={disabled || busy || !connected || variants.length === 0}
            title="Mesh copies of the project one after another, this mesh as it is set among them. The project does not change."
            onClick={() => void run("mesh.try", { variants })}
            data-ws="mesh-trials-start"
          >
            {found === null ? "Compare meshes" : "Compare again"}
          </Button>
        )}
        {running && (
          <Button disabled={busy} title="Stop here; finished meshes can still be compared and used" onClick={() => void run("mesh.try_cancel")} data-ws="mesh-trials-cancel">
            Cancel
          </Button>
        )}
        {found !== null && !running && (
          <Button variant="ghost" disabled={busy} title="Delete this comparison with its meshes" onClick={() => void run("mesh.try_remove", { trial: found.id })} data-ws="mesh-trials-remove">
            Remove
          </Button>
        )}
      </div>
      {found !== null && (
        <table className="task-table">
          <thead>
            <tr>
              <th scope="col">Mesh</th>
              <th scope="col" className="num">
                Cells
              </th>
              <th scope="col" className="num" style={{ paddingLeft: 8 }} title="The worst non-orthogonality, in degrees: under 65 is usual">
                Angle
              </th>
              <th scope="col" className="num" style={{ paddingLeft: 8 }} title="The worst skewness: under 3 is usual">
                Skew
              </th>
              <th scope="col" className="num" aria-label="State" />
            </tr>
          </thead>
          <tbody>
            {found.rows.map((row) => (
              <tr key={row.name} title={[row.detail, row.error, ...row.missed].filter((t) => t !== "").join("; ") || undefined} data-best={row.best || undefined} data-variant={row.name}>
                <td>{row.best ? <strong>{row.label}</strong> : row.label}</td>
                <td className="num">{row.cells > 0 ? formatCount(row.cells) : ""}</td>
                <td className="num pl-2">{figure(row.angle, 0)}</td>
                <td className="num pl-2">{figure(row.skewness, 1)}</td>
                <td className="num whitespace-nowrap pl-2">
                  {row.state === "running" && <LoaderCircle size={11} className="mesh-spin inline-block" aria-hidden="true" />}
                  {canUse(row) && !running ? (
                    <Button variant="ghost" disabled={disabled || busy} title="Make these changes in the project, as one undo step" onClick={() => void use(row.name, row.label)} data-ws={`mesh-trial-use-${row.name}`}>
                      Use
                    </Button>
                  ) : (
                    ` ${trialWord(row)}`
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {found !== null && found.verdict !== "" && (
        <p className="task-note" data-ws="mesh-trials-verdict">
          {found.verdict}
        </p>
      )}
      {used !== "" && <Note tip="The same settings give the same mesh. Undo takes the change back.">{`${used}: set. Press Generate to mesh`}</Note>}
      {(error !== "" || (found?.error ?? "") !== "") && (
        <p role="alert" className="task-warning-text" data-ws="mesh-trials-error">
          {error !== "" ? error : found?.error}
        </p>
      )}
    </div>
  );
}
