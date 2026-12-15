/**
 * Transient results, the hands that the Time row, the animation export and the report share: one colour range for a
 * series of times, and a time shown and waited for.
 */
import { setTimeScope, setView, spansAllTimes } from "../panels/fieldsModel";
import { rangeModeOf, setRangeMode } from "../panels/legendModel";
import { loadResults } from "../panels/resultsControl";
import { useStore } from "../state/store";

/**
 * Play draws every frame on ONE colour range (ADR-0022 addendum 2026-11-24): an Auto range over the time on screen
 * is switched to the range over all times when the server has it, else fixed at the range on screen (Locked). A
 * fixed range, or one over all times, is left as it is. Returns the words for what changed, or "".
 */
export function fixRangeForPlay(): string {
  const { results } = useStore.getState();
  const view = results.view;
  if (rangeModeOf(view) !== "auto" || ((view.timeScope ?? "all") === "all" && spansAllTimes(view, results.data, view.field))) return "";
  if (spansAllTimes({ timeScope: "all" }, results.data, view.field)) {
    useStore.setState((s) => ({ results: setView(s.results, setTimeScope(s.results.view, "all")) }));
    return "Range over all times while playing";
  }
  useStore.setState((s) => ({ results: setView(s.results, setRangeMode(s.results.view, s.results.data, "locked")) }));
  return "Range locked while playing";
}

/** How long a host may take over one time before the wait gives up. */
const TIME_WAIT_MS = 180_000;

/** Show a written time and wait until its fields are read: `run.time`, the host's word, then the results again. */
export async function showTime(run: string, time: number): Promise<void> {
  const { client } = useStore.getState();
  if (client === null) throw new Error("The server is not connected");
  let off = (): void => undefined;
  let timer = 0;
  try {
    await new Promise<void>((resolve, reject) => {
      timer = window.setTimeout(() => reject(new Error("The host did not read that time")), TIME_WAIT_MS);
      off = client.onEvent((event, data) => {
        if (data.run_id !== run) return;
        if (event === "run.changed") resolve();
        else if (event === "run.failed_extract") reject(new Error(typeof data.error === "string" && data.error !== "" ? data.error : "That time could not be read"));
      });
      client.call("run.time", { run, time }).catch(reject);
    });
  } finally {
    off();
    window.clearTimeout(timer);
  }
  await loadResults();
}
