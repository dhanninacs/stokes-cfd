/**
 * The Export dialog as a model: what each kind can write, the form it starts from, what stops it, and the
 * command it becomes. The server writes the files and decides what is possible; this only words the request.
 *
 * Import rule: no React, no store, no DOM, so the tests run in Node.
 */
import { nameProblem, projectName } from "../components/NewProjectDialog";

/** What the dialog makes. `copy` is Save a copy: the same two questions, a name and a folder. */
export type ExportKind = "stl" | "step" | "case" | "mesh" | "results" | "copy";
export type Times = "none" | "latest" | "all";

/** Where a case comes from: the set-up as it is now, an imported case, or a finished run. */
export interface CaseSource {
  /** "setup", `case:<node id>` or `run:<run id>`. */
  value: string;
  label: string;
}

export interface ExportForm {
  name: string;
  folder: string;
  zip: boolean;
  /** The selected parts only (STL, STEP). */
  selectedOnly: boolean;
  source: string;
  /** A run's written times to take along (case), or the fields to write for ParaView (results). */
  times: Times;
  polymesh: boolean;
  stl: boolean;
  vtk: boolean;
  cgns: boolean;
  su2: boolean;
  fluent: boolean;
  fire: boolean;
  tables: boolean;
  points: boolean;
}

/** What the dialog knows of the project when it opens. */
export interface ExportContext {
  project: string;
  /** The project's folder; exports go to its `exports` folder unless another is chosen. */
  path: string;
  parts: readonly string[];
  selectedParts: readonly string[];
  sources: readonly CaseSource[];
  /** The finished run whose results are exported, or null. */
  run: string | null;
}

export interface ExportRequest {
  command: string;
  params: Record<string, unknown>;
  /** True when the command answers at once and `export.*` events follow. */
  background: boolean;
}

export const TITLES: Record<ExportKind, string> = {
  stl: "Export parts as STL",
  step: "Export parts as STEP",
  case: "Export OpenFOAM case",
  mesh: "Export mesh",
  results: "Export results",
  copy: "Save a copy",
};

const separator = (path: string): string => (path.includes("\\") ? "\\" : "/");

/** The folder a path lies in, without its trailing separator; "" when it has none. */
export function parentOf(path: string): string {
  const clean = path.replace(/[/\\]+$/, "");
  const cut = Math.max(clean.lastIndexOf("/"), clean.lastIndexOf("\\"));
  if (cut < 0) return "";
  return cut === 0 || clean[cut - 1] === ":" ? clean.slice(0, cut + 1) : clean.slice(0, cut);
}

/** The folder the dialog starts with: the project's own `exports`, or beside the project for a copy. */
export function defaultFolder(kind: ExportKind, ctx: ExportContext): string {
  return kind === "copy" ? parentOf(ctx.path) : `${ctx.path.replace(/[/\\]+$/, "")}${separator(ctx.path)}exports`;
}

export function initialForm(kind: ExportKind, ctx: ExportContext): ExportForm {
  const tail: Record<ExportKind, string> = { stl: "parts", step: "", case: "case", mesh: "mesh", results: "results", copy: "copy" };
  return {
    name: tail[kind] === "" ? ctx.project : `${ctx.project}_${tail[kind]}`,
    folder: defaultFolder(kind, ctx),
    zip: false,
    selectedOnly: ctx.selectedParts.length > 0,
    source: ctx.sources[0]?.value ?? "",
    times: "none",
    polymesh: true,
    stl: false,
    vtk: false,
    cgns: false,
    su2: false,
    fluent: false,
    fire: false,
    tables: true,
    points: false,
  };
}

/** Characters no file name may hold on one of the systems Stokes runs on, control characters among them. */
// eslint-disable-next-line no-control-regex
const BAD_NAME = /[<>:"/\\|?*\x00-\x1f]/;

/** The formats ticked, in the server's words (`MESH_FORMATS` in `stokes/api/commands/export.py`). */
function meshFormats(form: ExportForm): string[] {
  return (["polymesh", "stl", "vtk", "cgns", "su2", "fluent", "fire"] as const).filter((name) => form[name]);
}

/** Why the form cannot be sent yet, or null. */
export function formProblem(kind: ExportKind, form: ExportForm): string | null {
  const name = form.name.trim();
  if (name === "") return "Enter a name.";
  if (kind === "copy") {
    const bad = nameProblem(projectName(name));
    if (bad !== null) return bad;
  } else if (BAD_NAME.test(name) || /^\.+$/.test(name) || /[. ]$/.test(name)) {
    return "Use a plain file name, without slashes or special characters.";
  }
  if (form.folder.trim() === "") return "Choose a folder.";
  if (kind === "mesh" && meshFormats(form).length === 0) return "Choose at least one format.";
  if (kind === "results" && !form.tables && !form.points && form.times === "none") return "Choose what to export.";
  return null;
}

/** The file or folder name the export gets: its suffix is added here, once. */
export function targetName(kind: ExportKind, form: ExportForm): string {
  const name = form.name.trim();
  if (kind === "copy") return `${projectName(name)}.stokes`;
  if (kind === "step") return /\.(step|stp)$/i.test(name) ? name : `${name}.step`;
  if (kind === "stl") return name;
  return form.zip ? `${name.replace(/\.zip$/i, "")}.zip` : name.replace(/\.zip$/i, "");
}

/** The command the form becomes. In the project's own `exports` folder the path is relative, so the folder need not exist yet. */
export function exportRequest(kind: ExportKind, form: ExportForm, ctx: ExportContext): ExportRequest {
  const folder = form.folder.trim().replace(/(?<![:/\\])[/\\]+$/, "");
  const name = targetName(kind, form);
  if (kind === "copy") {
    return { command: "project.save_copy", params: { name: projectName(form.name.trim()), path: `${folder}${/[/\\]$/.test(folder) ? "" : separator(folder)}${name}` }, background: false };
  }
  const where = folder === defaultFolder(kind, ctx) ? { path: `exports/${name}` } : { path: name, folder };
  if (kind === "stl" || kind === "step") {
    const parts = form.selectedOnly && ctx.selectedParts.length > 0 ? ctx.selectedParts : ctx.parts;
    return { command: kind === "stl" ? "geometry.export_stl" : "geometry.export_step", params: { ...where, parts: [...parts] }, background: false };
  }
  if (kind === "mesh") {
    return { command: "mesh.export", params: { ...where, formats: meshFormats(form) }, background: true };
  }
  if (kind === "results") {
    return { command: "results.export", params: { ...where, run: ctx.run, tables: form.tables, points: form.points, fields: form.times }, background: true };
  }
  const [type, id] = form.source.split(":", 2);
  const from = type === "run" ? { run: id, times: form.times } : type === "case" ? { case: id } : {};
  return { command: "case.export", params: { ...where, ...from }, background: true };
}

/** What a finished synchronous export says, from its reply. */
export function writtenText(kind: ExportKind, reply: unknown): string {
  const r = (typeof reply === "object" && reply !== null ? reply : {}) as Record<string, unknown>;
  if (kind === "copy") return `Copy saved to ${String(r.copy ?? "the chosen folder")}`;
  if (kind === "step") return `Exported ${String(r.file ?? "the STEP file")}`;
  const files = Array.isArray(r.files) ? r.files : [];
  const first = files[0] as { path?: unknown } | undefined;
  const where = typeof first?.path === "string" ? ` to ${parentOf(first.path)}` : "";
  return `Exported ${files.length} STL file${files.length === 1 ? "" : "s"}${where}`;
}
