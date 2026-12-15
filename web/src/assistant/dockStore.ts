/** The assistant's dock (ADR-0056): open or closed, its width, and whether the app follows the agent. View
 * state only, kept in localStorage like the guided mode; nothing here is written to the project. */
import { create } from "zustand";

const KEY = "stokes.assistant.dock";
export const DOCK_MIN = 300;
export const DOCK_MAX = 720;
export const DOCK_DEFAULT = 380;

interface Dock {
  open: boolean;
  /** Once opened, the chat stays mounted (hidden when closed) so it keeps its lines and its events. */
  mounted: boolean;
  width: number;
  /** Show the stage, step and output tab of what the agent is doing. */
  follow: boolean;
}

function read(): Pick<Dock, "open" | "width" | "follow"> {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Dock>;
    return {
      open: raw.open === true,
      width: clampWidth(typeof raw.width === "number" ? raw.width : DOCK_DEFAULT),
      follow: raw.follow !== false,
    };
  } catch {
    return { open: false, width: DOCK_DEFAULT, follow: true };
  }
}

export function clampWidth(w: number): number {
  return Math.round(Math.min(DOCK_MAX, Math.max(DOCK_MIN, w)));
}

const initial = read();
export const useDock = create<Dock>(() => ({ ...initial, mounted: initial.open }));

function save(): void {
  const { open, width, follow } = useDock.getState();
  try {
    localStorage.setItem(KEY, JSON.stringify({ open, width, follow }));
  } catch {
    // A browser without storage keeps the dock for this visit only.
  }
}

export function setDockOpen(open: boolean): void {
  useDock.setState((s) => ({ open, mounted: s.mounted || open }));
  save();
}

export function toggleDock(): void {
  setDockOpen(!useDock.getState().open);
}

export function setDockWidth(width: number): void {
  useDock.setState({ width: clampWidth(width) });
  save();
}

export function setFollow(follow: boolean): void {
  useDock.setState({ follow });
  save();
}
