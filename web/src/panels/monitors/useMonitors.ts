/**
 * The server's answers about monitors, kept true: `monitor.list` whenever the model changes, and a run's histories
 * while it goes (every two seconds, the pace `run.status` is polled at) and once when it ends.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import type { NodeSummary } from "../../api/types";
import { useStore } from "../../state/store";
import { isRunActive, type RunSummary } from "../runApi";
import { readMonitorList, readSeries, type BoundaryRef, type MonitorList, type MonitorSeries } from "./monitorApi";

const LIST_DEBOUNCE_MS = 150;
const HISTORY_POLL_MS = 2000;

/** The project's monitors and what its settings allow; null until the server has said. */
export function useMonitorList(): MonitorList | null {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const tree = useStore((s) => s.tree);
  const [list, setList] = useState<MonitorList | null>(null);
  useEffect(() => {
    if (!connected || tree === null) {
      setList(null);
      return;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      execute("monitor.list", {}, { silent: true })
        .then((raw) => live && setList(readMonitorList(raw)))
        .catch(() => live && setList(null));
    }, LIST_DEBOUNCE_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [execute, connected, tree]);
  return list;
}

/** Every boundary of the set-up with its kind and region, from the tree. */
export function boundariesOf(root: NodeSummary | null): BoundaryRef[] {
  const out: BoundaryRef[] = [];
  const walk = (node: NodeSummary) => {
    if (node.type === "boundary") out.push({ id: node.id, name: node.name, kind: String(node.params.kind ?? ""), region: node.path.split("/").slice(0, 3).join("/") });
    for (const child of node.children ?? []) walk(child);
  };
  if (root !== null) walk(root);
  return out;
}

export function useBoundaries(): BoundaryRef[] {
  const tree = useStore((s) => s.tree);
  return useMemo(() => boundariesOf(tree), [tree]);
}

const NONE: ReadonlyMap<string, MonitorSeries> = new Map();

/** The histories of a run's monitors by name. An engine that reads them after the run has none until then. */
export function useHistories(run: RunSummary | null): ReadonlyMap<string, MonitorSeries> {
  const execute = useStore((s) => s.execute);
  const id = run?.id ?? null;
  const active = run !== null && isRunActive(run.state);
  const names = useMemo(() => (run?.userMonitors ?? []).filter((m) => !(active && m.afterRun)).map((m) => m.name).join(" "), [run?.userMonitors, active]);
  const [found, setFound] = useState<{ run: string | null; series: ReadonlyMap<string, MonitorSeries> }>({ run: null, series: NONE });
  const read = useCallback(async () => {
    const series = new Map<string, MonitorSeries>();
    for (const name of names.split(" ").filter((n) => n !== "")) {
      try {
        const one = readSeries(await execute("run.monitor", { run: id, name: `monitor:${name}` }, { silent: true }));
        if (one !== null) series.set(name, one);
      } catch {
        /* not written yet, or the host is away: the plot waits */
      }
    }
    return series;
  }, [execute, id, names]);
  useEffect(() => {
    if (id === null || names === "") return;
    let live = true;
    let timer = 0;
    const look = async () => {
      const series = await read();
      if (!live) return;
      setFound({ run: id, series });
      if (active) timer = window.setTimeout(() => void look(), HISTORY_POLL_MS);
    };
    void look();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [id, names, active, read]);
  return found.run === id ? found.series : NONE;
}
