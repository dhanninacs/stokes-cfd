/** `view.show` (ADR-0056): an agent asks the windows to show a results view. A saved view's record is
 * applied whole; a partial one (`partial: true`, only the settings the agent named) is laid over the view
 * on screen first, so what it left out stays as the user had it. */
import { useEffect } from "react";
import { useStore } from "../state/store";
import { applyRecord, currentViewRecord, settleView } from "../panels/viewsControl";
import { isObj, mergeView } from "./viewMerge";

const WAIT_MS = 15000;
const POLL_MS = 250;

/** Listen for `view.show` and apply it, opening the Results stage and waiting for its data when needed. */
export function useAgentViews(): void {
  const client = useStore((s) => s.client);
  useEffect(() => {
    if (client === null) return;
    let cancelled = false;
    const show = async (record: unknown) => {
      const store = useStore.getState();
      if (store.stage !== "Results") store.setStage("Results");
      const started = Date.now();
      while (!cancelled && useStore.getState().results.data === null && Date.now() - started < WAIT_MS) {
        await new Promise((r) => setTimeout(r, POLL_MS));
      }
      if (cancelled) return;
      const partial = isObj(record) && record.partial === true;
      const base = partial ? currentViewRecord(null) : null;
      if (partial && base === null) {
        useStore.getState().pushToast("info", "The assistant asked for a results view, but no results are loaded");
        return;
      }
      const application = applyRecord(partial ? mergeView(base, record) : record);
      if (application !== null) void settleView(application);
    };
    const off = client.onEvent((event, data) => {
      if (event === "view.show") void show(data.record);
    });
    return () => {
      cancelled = true;
      off();
    };
  }, [client]);
}
