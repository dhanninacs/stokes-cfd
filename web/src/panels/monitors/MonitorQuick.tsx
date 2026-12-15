/**
 * The Run card's monitors (Guided): what is followed, one press for the common ones, and whether a settled one may end
 * the run. Anything else is made on the Monitors page (Full, Solve).
 */
import { useState } from "react";
import { Plus, X } from "lucide-react";
import { Button, IconButton } from "../../components/ui";
import { ErrorLine, Note } from "../../guided/controls";
import { useAction } from "../../guided/useAction";
import { useStore } from "../../state/store";
import { monitorWords, quickMonitors } from "./monitorApi";
import { useBoundaries, useMonitorList } from "./useMonitors";
import "./monitors.css";

export default function MonitorQuick({ energy, disabled }: { energy: boolean; disabled: boolean }) {
  const execute = useStore((s) => s.execute);
  const list = useMonitorList();
  const boundaries = useBoundaries();
  const action = useAction();
  const [open, setOpen] = useState(false);
  if (list === null) return null;
  const busy = disabled || action.busy;
  const call = (method: string, params: Record<string, unknown>) => action.run(() => execute(method, params, { silent: true }));
  const add = (params: Record<string, unknown>) => void call("monitor.create", params).then((ok) => ok && setOpen(false));
  const stopTip = (on: boolean) => {
    if (list.canStop || on) return "End the run once this value has settled";
    return list.duringRun ? "A transient run ends at its end time" : "This solver reads monitors after the run";
  };
  return (
    <div data-ws="guided-monitors">
      {list.monitors.map((m) => (
        <div key={m.id} className="monitor-row">
          <span className="monitor-row-name" title={m.problem !== "" ? m.problem : m.name}>
            {monitorWords(m)}
          </span>
          {m.problem !== "" && (
            <span className="guided-error" title={m.problem}>
              needs attention
            </span>
          )}
          <label title={stopTip(m.stop)}>
            <input
              type="checkbox"
              checked={m.stop}
              disabled={busy || (!list.canStop && !m.stop)}
              aria-label={`Stop the run when ${m.name} is steady`}
              onChange={(e) => void call("monitor.set", { monitor: m.id, stop: e.target.checked })}
            />{" "}
            stops
          </label>
          <IconButton label={`Remove ${m.name}`} disabled={busy} onClick={() => void call("monitor.remove", { monitor: m.id })}>
            <X size={13} />
          </IconButton>
        </div>
      ))}
      <div className="guided-actions">
        <Button variant="ghost" aria-expanded={open} disabled={busy} title="Follow a number while the run solves" onClick={() => setOpen((o) => !o)} data-ws="guided-monitor-add">
          <Plus size={13} aria-hidden="true" />
          Monitor
        </Button>
      </div>
      {open && (
        <div className="guided-chips monitor-boundaries" role="group" aria-label="Add a monitor">
          {quickMonitors(boundaries, energy).map((q) => (
            <button
              key={q.key}
              type="button"
              className="guided-chip no-drag"
              aria-disabled={q.why !== null || busy || undefined}
              title={q.why ?? (q.params.kind === "force" ? "Along x; change it on the Monitors page" : undefined)}
              onClick={() => q.why === null && !busy && add(q.params)}
            >
              <span>{q.label}</span>
            </button>
          ))}
        </div>
      )}
      {list.monitors.length > 0 && !list.duringRun && (
        <Note tip="This solver cannot evaluate monitors while it solves, so they are read from the final fields and cannot stop the run.">Read after the run</Note>
      )}
      <ErrorLine text={action.error} />
    </div>
  );
}
