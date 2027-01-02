/**
 * The monitors of the Solve stage (Full mode), on the Solve page and as the tree's own Monitors page: the project's monitors, the form to add or change one, how their
 * stops combine with the residual target, and the plot of the newest run's. A
 * monitor chosen in the tree opens its form.
 */
import { useEffect, useMemo, useState } from "react";
import { CircleAlert, Pencil, Plus, Trash2 } from "lucide-react";
import { Note } from "../../components/Note";
import { Button, IconButton } from "../../components/ui";
import { Chips, ErrorLine } from "../../guided/controls";
import { useAction } from "../../guided/useAction";
import { useStore } from "../../state/store";
import { configureSolve } from "../runControl";
import { monitorWords, type UserMonitor } from "./monitorApi";
import MonitorEditor from "./MonitorEditor";
import MonitorPlot from "./MonitorPlot";
import { useBoundaries, useMonitorList } from "./useMonitors";
import { cancelPick } from "./viewPick";
import "./monitors.css";

export default function MonitorsSection() {
  const execute = useStore((s) => s.execute);
  const tree = useStore((s) => s.tree);
  const selectedId = useStore((s) => s.selectedId);
  const run = useStore((s) => s.run.runs[0] ?? null);
  const list = useMonitorList();
  const boundaries = useBoundaries();
  const action = useAction();
  /** The monitor in the form: its id, "new", or none. */
  const [editing, setEditing] = useState<string | null>(null);
  const regions = useMemo(() => (tree?.children?.find((c) => c.path === "/regions")?.children ?? []).map((r) => ({ id: r.id, name: r.name })), [tree]);
  const loaded = list !== null;
  const known = list?.monitors.some((m) => m.id === selectedId) === true;

  // A monitor chosen in the tree opens its form; closing the form leaves it closed until another is chosen.
  useEffect(() => {
    if (loaded && known) setEditing(selectedId);
  }, [selectedId, loaded, known]);
  useEffect(() => cancelPick, []);

  if (list === null) return <Note className="mesh-hint">Open a project first</Note>;
  const close = () => {
    cancelPick();
    setEditing(null);
  };
  const edited = list.monitors.find((m) => m.id === editing) ?? null;
  const stopping = list.monitors.some((m) => m.stop);
  const remove = (m: UserMonitor) => void action.run(() => execute("monitor.remove", { monitor: m.id }, { silent: true }));

  return (
    <>
      <section className="mesh-section" aria-label="Monitors" data-ws="monitors-page">
        <div className="section-title">Monitors</div>
        {list.monitors.length === 0 && editing === null && <Note tip="A monitor is a number followed while the run solves: a pressure drop, a temperature, the force on a wall.">No monitors yet</Note>}
        {list.monitors.map((m) => (
          <div key={m.id} className="monitor-row" data-ws="monitor-row">
            <button type="button" className="link no-drag monitor-row-name" title={m.problem !== "" ? m.problem : monitorWords(m)} onClick={() => setEditing(m.id)}>
              {m.name}
            </button>
            {m.problem !== "" && <CircleAlert size={13} aria-label={m.problem} />}
            {m.stop && <span className="muted">stops</span>}
            <IconButton label={`Edit ${m.name}`} onClick={() => setEditing(m.id)}>
              <Pencil size={13} />
            </IconButton>
            <IconButton label={`Remove ${m.name}`} onClick={() => remove(m)}>
              <Trash2 size={13} />
            </IconButton>
          </div>
        ))}
        {editing === null && (
          <div className="mesh-actions">
            <Button onClick={() => setEditing("new")} data-ws="monitor-add">
              <Plus size={13} aria-hidden="true" />
              Add monitor
            </Button>
            {list.canStop && !(stopping && list.stopRule === "watched") && (
              <Button
                disabled={action.busy}
                data-ws="monitor-settle"
                title={
                  list.monitors.length > 0
                    ? "Ends the run when every monitor above has settled, and the residuals with them, or at the residual target if that comes first."
                    : "Watches each flow's pressure drop, and its outlet temperature with heat. The run ends when they have settled, and the residuals with them, or at the residual target if that comes first."
                }
                onClick={() => void action.run(() => execute("monitor.settle", {}, { silent: true }))}
              >
                End the run when settled
              </Button>
            )}
          </div>
        )}
        {(editing === "new" || edited !== null) && <MonitorEditor key={editing} monitor={edited} list={list} boundaries={boundaries} regions={regions} onDone={close} />}
        {!list.duringRun && <Note tip="This solver cannot evaluate monitors while it solves, so they are read from the final fields and cannot stop the run.">Read after the run</Note>}
        {stopping && (
          <div title="First to settle: the residual target or any one monitor ends the run. All settled: every monitor and the residuals, or the residual target. All and residuals: it waits for both.">
            <span className="muted">End the run at</span>
            <Chips<"any" | "watched" | "all">
              label="How the stops combine"
              value={list.stopRule}
              busy={action.busy}
              choices={[
                { value: "any", label: "First to settle" },
                { value: "watched", label: "All settled" },
                { value: "all", label: "All and residuals" },
              ]}
              onChange={(rule) => void action.run(() => configureSolve({ values: { stop_rule: rule } }))}
            />
          </div>
        )}
        <ErrorLine text={action.error} />
      </section>
      {(run?.userMonitors ?? []).length > 0 && (
        <section className="mesh-section" aria-label="Monitor plot">
          <div className="section-title">This run</div>
          <MonitorPlot run={run} />
        </section>
      )}
    </>
  );
}
