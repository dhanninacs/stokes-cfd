/**
 * The Start screen's small rules, pure so they are tested without a DOM: how old a project's last change is, in
 * the few words a card has room for, and the folder a project lives in, which tells two projects of the same
 * name apart (measured: the recent list held two `pipe3` rows that only their folders distinguish).
 */

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * When something happened, relative to `now`: "just now", "5 min ago", "3 h ago", "yesterday", "4 d ago", and after
 * a week the date ("12 Oct", with the year when it is not this one). "" for a stamp that does not parse, so a card
 * shows nothing rather than "NaN".
 */
export function ago(stamp: string | undefined, now: number = Date.now()): string {
  if (stamp === undefined || stamp === "") return "";
  const then = Date.parse(stamp);
  if (!Number.isFinite(then)) return "";
  const gap = Math.max(0, now - then);
  if (gap < MINUTE) return "just now";
  if (gap < HOUR) return `${Math.floor(gap / MINUTE)} min ago`;
  if (gap < DAY) return `${Math.floor(gap / HOUR)} h ago`;
  if (gap < 2 * DAY) return "yesterday";
  if (gap < 7 * DAY) return `${Math.floor(gap / DAY)} d ago`;
  const date = new Date(then);
  const year = new Date(now).getFullYear() === date.getFullYear() ? "" : ` ${date.getFullYear()}`;
  return `${date.getDate()} ${MONTHS[date.getMonth()]}${year}`;
}

/**
 * The folder a project sits in, as a card shows it: the parent's name (the `.stokes` folder itself is the project),
 * or "" for a path with no parent. Both slash styles are read, since a Windows path arrives with backslashes.
 */
export function folderOf(path: string): string {
  const parts = path.split(/[\\/]+/).filter(Boolean);
  return parts.length >= 2 ? parts[parts.length - 2]! : "";
}

/** The recent projects a card grid shows: the existing ones first, then the missing, each in the order given, at most `max`. */
export function recentCards<T extends { exists: boolean }>(rows: readonly T[], max = 8): T[] {
  return [...rows.filter((r) => r.exists), ...rows.filter((r) => !r.exists)].slice(0, max);
}

/**
 * Two characters that tell a card apart when it has no thumbnail: the first letters of the first two words
 * (camelCase and separators both split: `angledDuctLTS` is AD, `hot_room` HR), else the first letter and a
 * trailing number (`pipe3` is P3), else the first two letters (`cavity` is CA). Upper case; "" for no letters.
 */
export function monogram(name: string): string {
  const words = name.replace(/([a-z0-9])([A-Z])/g, "$1 $2").split(/[^A-Za-z0-9]+/).filter(Boolean);
  if (words.length === 0) return "";
  if (words.length >= 2) return (words[0]![0]! + words[1]![0]!).toUpperCase();
  const word = words[0]!;
  const digits = /(\d{1,2})$/.exec(word)?.[1];
  if (digits !== undefined && word.length > digits.length) return (word[0]! + digits).toUpperCase();
  return word.slice(0, 2).toUpperCase();
}

/**
 * A project path as one key per project: separators made `/`, repeated and trailing ones dropped, `.` parts
 * removed, and a Windows path (a drive letter or a UNC share) compared without case, as its file system does. The
 * server keys its list by the resolved path; this catches what reaches the screen spelled two ways all the same
 * (Windows walkthrough, 2026-11-13: rows that only their case or slashes told apart).
 */
export function canonicalPath(path: string): string {
  const windows = /^[A-Za-z]:[\\/]/.test(path) || path.includes("\\");
  const unc = path.startsWith("\\\\") || path.startsWith("//");
  const parts = path.split(/[\\/]+/).filter((p) => p !== "" && p !== ".");
  const joined = (unc ? "//" : path.startsWith("/") ? "/" : "") + parts.join("/");
  return windows ? joined.toLowerCase() : joined;
}

/** The recent rows with one row per project (the first, the most recent, of each canonical path), in order. */
export function dedupeRecent<T extends { path: string }>(rows: readonly T[]): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const row of rows) {
    const key = canonicalPath(row.path);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(row);
  }
  return out;
}

/** The folder a project is in, whole, with the path's own separators: the second line of a list row. */
export function parentFolder(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, "");
  const cut = Math.max(trimmed.lastIndexOf("/"), trimmed.lastIndexOf("\\"));
  return cut > 0 ? trimmed.slice(0, cut) : "";
}

/**
 * The location each recent card shows under its name: the parent folder's name, or, for projects that share a name
 * and a parent folder's name, as many folders up as it takes to tell them apart ("code/Projects" and
 * "audit/Projects"). The full path is the card's tooltip.
 */
export function recentLocations(rows: readonly { name: string; path: string }[]): Map<string, string> {
  const folders = (path: string) => path.split(/[\\/]+/).filter(Boolean).slice(0, -1);
  const tail = (path: string, depth: number) => folders(path).slice(-depth).join("/");
  const out = new Map<string, string>();
  const groups = new Map<string, { name: string; path: string }[]>();
  for (const row of rows) {
    const key = row.name.toLowerCase();
    groups.set(key, [...(groups.get(key) ?? []), row]);
  }
  const file = (path: string) => (path.split(/[\\/]+/).filter(Boolean).pop() ?? "").replace(/\.stokes$/i, "");
  for (const group of groups.values()) {
    // Same folder, different files (`demo_pipe-3.stokes`, `demo_pipe-5.stokes`): no depth of folders tells
    // them apart, and the whole path would fill the card. The last folder and the file's own name do.
    const sameFolder = new Set(group.map((r) => folders(r.path).join("/").toLowerCase())).size < group.length;
    const files = group.map((r) => file(r.path).toLowerCase());
    if (group.length > 1 && sameFolder && new Set(files).size === files.length) {
      for (const row of group) out.set(row.path, [tail(row.path, 1), file(row.path)].filter(Boolean).join("/"));
      continue;
    }
    let depth = 1;
    const deepest = Math.max(...group.map((r) => folders(r.path).length), 1);
    while (depth < deepest) {
      const tails = group.map((r) => tail(r.path, depth).toLowerCase());
      if (new Set(tails).size === tails.length) break;
      depth++;
    }
    for (const row of group) out.set(row.path, tail(row.path, depth));
  }
  return out;
}
