/**
 * Refining in rounds as the page shows it: `mesh.adapt_result`'s reply read into what is drawn. Pure. What is
 * watched, when it has settled and the sentence are the server's.
 */
import { RESUMABLE, studyValue, type StudyState } from "./meshStudyModel";

export interface Round {
  name: string;
  state: string;
  step: string;
  cells: number;
  error: string;
  /** The first number watched, and how far it moved from the round before, as a part of it. */
  value: string;
  moved: number | null;
}

export interface Rounds {
  id: string;
  state: StudyState;
  error: string;
  /** The label and units over the values' column, such as "pressure drop, Pa". */
  heading: string;
  rounds: Round[];
  settled: boolean;
  verdict: string;
  cautions: string[];
  /** A round refined the mesh, so there is something to take over. */
  usable: boolean;
}

/** What there is to follow, in the order the list shows it. */
export const FOLLOW: readonly { value: string; label: string }[] = [
  { value: "U", label: "Changes in velocity" },
  { value: "wakes", label: "Wakes and shear layers" },
  { value: "heat", label: "Changes in temperature" },
  { value: "shocks", label: "Shocks" },
  { value: "free_surface", label: "The free surface" },
];

const STATES: readonly string[] = ["running", "done", "failed", "cancelled", "interrupted"];
const STEP_WORDS: Record<string, string> = { mesh: "meshing", solve: "solving", results: "reading results" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

/** The reply, or null when nothing was refined in rounds yet. */
export function readRounds(reply: unknown): Rounds | null {
  if (!isRecord(reply) || text(reply.id) === "" || !STATES.includes(text(reply.state))) return null;
  const key = text(list(reply.watched)[0]);
  const levels = list(reply.levels).filter(isRecord);
  let heading = "";
  const rounds = levels.map((level) => {
    const found = isRecord(level.values) ? level.values[key] : undefined;
    const value = isRecord(found) ? num(found.value) : null;
    if (isRecord(found)) heading = [text(found.label), text(found.units)].filter((t) => t !== "").join(", ");
    return {
      name: text(level.name) === "round_0" ? "first" : text(level.name).replace("_", " "),
      state: text(level.state),
      step: text(level.step),
      cells: num(level.cells) ?? 0,
      error: text(level.error),
      value: value === null ? "" : studyValue(value),
      moved: isRecord(level.moved) ? num(level.moved[key]) : null,
    };
  });
  return {
    id: text(reply.id),
    state: text(reply.state) as StudyState,
    error: text(reply.error),
    heading,
    rounds,
    settled: reply.settled === true,
    verdict: text(reply.verdict),
    cautions: list(reply.cautions).map(text).filter((c) => c !== ""),
    usable: text(reply.state) === "done" && list(reply.next).length > 0,
  };
}

export const resumable = (found: Rounds): boolean => RESUMABLE.includes(found.state);

/** What a round is doing, or what came of it, in a word or two. */
export function roundWord(round: Round): string {
  if (round.state === "running") return STEP_WORDS[round.step] ?? "running";
  if (round.state === "left") return "not used";
  return round.state === "queued" ? "waiting" : round.value !== "" ? round.value : round.state;
}

/** How far the number moved: two significant digits of a percentage. */
export function movedWord(moved: number | null): string {
  if (moved === null) return "";
  const percent = 100 * moved;
  return percent > 0 && percent < 0.01 ? "< 0.01 %" : `${Number(percent.toPrecision(2))} %`;
}
