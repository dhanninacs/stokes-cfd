/**
 * One click in the view for a monitor's form: a point, or a surface. It rides the probe's own one-shot pick
 * (`store.probePick`), as the line plot's two clicks do; while a request waits, the click is the form's and the
 * probe reads nothing. What the click means (the boundary of the face, the point in the fluid behind it) is the
 * server's answer (`monitor.pick`).
 */
import { useSyncExternalStore } from "react";
import { useStore } from "../../state/store";

export type PickWant = "point" | "boundaries" | "against";
type Take = (point: [number, number, number]) => void;

let waiting: { want: PickWant; take: Take } | null = null;
const listeners = new Set<() => void>();

function set(next: typeof waiting): void {
  waiting = next;
  for (const listener of listeners) listener();
}

/** Arm the next click; asking again for the same thing puts it away. */
export function requestPick(want: PickWant, take: Take): void {
  const store = useStore.getState();
  if (waiting?.want === want) {
    cancelPick();
    return;
  }
  if (store.measureMode) store.setMeasureMode(false);
  set({ want, take });
  store.setProbePick(true);
}

export function cancelPick(): void {
  if (waiting === null) return;
  set(null);
  useStore.getState().setProbePick(false);
}

/** The view's click: true when a form was waiting for it and took it. */
export function takeMonitorPick(point: { x: number; y: number; z: number }): boolean {
  if (waiting === null) return false;
  const { take } = waiting;
  set(null);
  useStore.getState().setProbePick(false);
  take([point.x, point.y, point.z]);
  return true;
}

// The probe's own button, or another tool, can put the pick away: the request then goes with it.
useStore.subscribe((s, before) => {
  if (before.probePick && !s.probePick && waiting !== null) set(null);
});

/** What a form is waiting to be clicked, for its button. */
export function usePickWant(): PickWant | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => waiting?.want ?? null,
  );
}
