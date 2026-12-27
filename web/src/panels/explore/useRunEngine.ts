/** What can vary and what a run measures, asked when a form that needs them opens (`study.inputs`, `study.measures`). */
import { useEffect, useMemo, useState } from "react";
import { useStore } from "../../state/store";
import { readInputs, readMeasures, shownInputs, type StudyInput, type StudyMeasure } from "./runEngine";

const NO_INPUTS: StudyInput[] = [];
const NO_MEASURES: StudyMeasure[] = [];

function useAsked<T>(method: string, read: (reply: unknown) => T[], none: T[], wanted: boolean, again: unknown): T[] {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const [found, setFound] = useState<T[]>(none);
  useEffect(() => {
    if (!wanted || !connected) return;
    let live = true;
    execute(method, {}, { silent: true })
      .then((reply) => live && setFound(read(reply)))
      .catch(() => live && setFound(none)); // `execute` has logged it; the form then says there is nothing to choose
    return () => {
      live = false;
    };
    // `read` and `none` are module constants.
  }, [execute, connected, method, wanted, again]);
  return found;
}

/** Everything a study of runs can vary; `again` asks once more when it changes (the tree). */
export function useInputs(wanted: boolean, again?: unknown): StudyInput[] {
  const tree = useStore((s) => s.tree);
  const all = useAsked("study.inputs", readInputs, NO_INPUTS, wanted, again);
  return useMemo(() => shownInputs(all, tree), [all, tree]);
}

export function useMeasures(wanted: boolean, again?: unknown): StudyMeasure[] {
  return useAsked("study.measures", readMeasures, NO_MEASURES, wanted, again);
}
