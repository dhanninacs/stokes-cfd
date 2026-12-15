/** `run.queue` read into the rows of the list: what solves, what waits in order, and the last few that ended. Pure. */
export interface QueueEntry {
  id: string;
  label: string;
  kind: string;
  state: string;
  error: string;
}

export interface RunQueueList {
  running: QueueEntry[];
  waiting: QueueEntry[];
  done: QueueEntry[];
}

export interface QueueRow extends QueueEntry {
  word: string;
  /** Its place among those waiting; -1 otherwise. */
  place: number;
}

const ENDED_SHOWN = 4;
const WORDS: Readonly<Record<string, string>> = {
  running: "solving",
  waiting: "waiting",
  done: "done",
  done_unconverged: "not converged",
  failed: "failed",
  cancelled: "cancelled",
  interrupted: "cut short",
  skipped: "not run",
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");

function entries(value: unknown): QueueEntry[] {
  return (Array.isArray(value) ? value : []).flatMap((e) =>
    isRecord(e) && text(e.id) !== "" ? [{ id: text(e.id), label: text(e.label), kind: text(e.kind), state: text(e.state), error: text(e.error) }] : [],
  );
}

export function readQueue(reply: unknown): RunQueueList {
  const r = isRecord(reply) ? reply : {};
  return { running: entries(r.running), waiting: entries(r.waiting), done: entries(r.done) };
}

/** The rows to draw; none while nothing was queued, when the run above says all there is. */
export function rowsOf(list: RunQueueList): QueueRow[] {
  const studies = list.running.some((e) => e.kind === "study");
  if (list.waiting.length === 0 && list.done.length === 0 && !studies) return [];
  const row = (e: QueueEntry, place: number): QueueRow => ({ ...e, word: WORDS[e.state] ?? e.state, place });
  return [...list.running.map((e) => row(e, -1)), ...list.waiting.map((e, i) => row(e, i)), ...list.done.slice(0, ENDED_SHOWN).map((e) => row(e, -1))];
}

/** The events after which the list is asked for again. */
export function isQueueEvent(event: string): boolean {
  return event === "run.queue_changed" || event === "run.started" || event === "run.finished";
}
