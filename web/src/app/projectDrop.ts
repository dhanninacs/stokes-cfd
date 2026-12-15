/**
 * A `.stokes` project folder dropped on the window. The page learns the folder's name and can read what is
 * in it, but never where it is, and a project is opened by path; so the server is asked which project it
 * knows by this name and these contents (`project.locate`). When it knows none, the Open dialog is shown.
 */

/** The parts of a dropped directory entry this reads (`FileSystemDirectoryEntry`), so a test needs no DOM. */
export interface DroppedFolder {
  name: string;
  isDirectory: boolean;
  getFile(path: string, options: object, ok: (entry: unknown) => void, failed: (error: unknown) => void): void;
}

type Handler = (folder: DroppedFolder) => void;
let handler: Handler | null = null;

/** The project menu registers what a dropped project does while it is mounted. */
export function setProjectDropHandler(next: Handler): () => void {
  handler = next;
  return () => {
    if (handler === next) handler = null;
  };
}

/** Hands a folder over; false when the project menu is not there to open it. */
export function openDroppedProject(folder: DroppedFolder): boolean {
  if (handler === null) return false;
  handler(folder);
  return true;
}

/** The one project folder a drop holds, or null. Has to be read while the drop event runs. */
export function droppedProject(data: DataTransfer | null): DroppedFolder | null {
  if (data === null || data.items.length !== 1) return null;
  const entry = data.items[0].webkitGetAsEntry?.() as unknown as DroppedFolder | null;
  return entry !== null && entry !== undefined && entry.isDirectory && /\.stokes$/i.test(entry.name) ? entry : null;
}

/** The sha256 of the folder's project.json, hexadecimal; rejects when the folder has none. */
export async function projectDigest(folder: DroppedFolder): Promise<string> {
  const entry = await new Promise<unknown>((ok, failed) => folder.getFile("project.json", {}, ok, failed));
  const file = await new Promise<File>((ok, failed) => (entry as { file(ok: (f: File) => void, failed: (e: unknown) => void): void }).file(ok, failed));
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** The paths `project.locate` answered. */
export function locatedPaths(reply: unknown): string[] {
  const paths = typeof reply === "object" && reply !== null ? (reply as { paths?: unknown }).paths : undefined;
  return Array.isArray(paths) ? paths.filter((p): p is string => typeof p === "string") : [];
}
