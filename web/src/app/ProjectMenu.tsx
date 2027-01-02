import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  Clock,
  Copy,
  FilePlus,
  FolderOpen,
  Import,
  Save,
  SaveAll,
  Server,
  Settings2,
  X,} from "lucide-react";
import { BookmarkPlus, Bot, CopyPlus, FolderInput, LayoutTemplate, Redo2, Undo2 } from "lucide-react";
import { openDuplicate } from "./DuplicateDialog";
import { openSaveTemplate } from "../setup/SaveTemplateDialog";
import { openTemplateDialog } from "../setup/TemplateDialog";
import { usePending } from "../setup/templateModel";
import { useTemplates } from "../setup/useTemplates";
import type { ProjectInfo } from "../api/types";
import { useStore } from "../state/store";
import { Menu, type MenuItemSpec } from "../components/Menu";
import { FolderBrowser, shortPath, type BrowseReply } from "../components/FolderBrowser";
import { NewProjectDialog, type NewProjectValues } from "../components/NewProjectDialog";
import { OpenProjectDialog, type RecentProject, type SampleInfo } from "../components/OpenProjectDialog";
import { PromptDialog } from "../components/PromptDialog";
import { useShortcut } from "../workspace/keymap";
import { useWorkspace } from "../workspace/store";
import { currentScene } from "../viewport/scene";
import { registerAction, runAction } from "./actions";
import { host } from "./host";
import { setImportHandler } from "./importBridge";
import { afterCreate } from "./newProjectOutcome";
import { caseImportOutcome, type CaseImportReply } from "./caseImport";
import { useExportMenu } from "./useExportMenu";
import { locatedPaths, projectDigest, setProjectDropHandler, type DroppedFolder } from "./projectDrop";
import { uploadForImport, useUpload } from "./upload";
import { isVolumeMesh, applyImportedZones } from "./meshImport";
import { acceptList, DEFAULT_MAX_UPLOAD_BYTES, importCancelledText, maxUploadBytes, sameProject } from "./uploadModel";

type Prompt = "new" | "open" | "save-as" | "close" | "import-geometry" | "units";

/** One entry of `geometry.formats`: a format, its suffixes and where its units come from. */
interface FormatSpec {
  id: string;
  label: string;
  suffixes: string[];
  /** "brep" (STEP, IGES, BREP) or "mesh" (STL, OBJ, 3MF). */
  family: string;
  /** "file" when the file declares its units, "param" when the import's `units` names them, "either" when it may declare them. */
  units: string;
}

/** The reply of `geometry.formats`: the formats and the picker's name filter. */
interface FormatsReply {
  formats?: FormatSpec[];
  filter?: string;
  /** The largest upload the server takes; absent from an older server, which takes 1 GiB. */
  max_upload_bytes?: number;
}

/** The reply of `geometry.read_drawing`: a ready call, or why the outline makes no solid. */
interface DrawingReply {
  problem: string;
  next?: { command: string; params: Record<string, unknown> };
}

const FALLBACK_FORMATS: FormatSpec[] = [
  // The formats of `geometry.formats` (`stokes/geometry/formats.py`), for a server that has no
  // such command: the filter and the units question are built from these instead.
  { id: "step", label: "STEP", suffixes: [".step", ".stp"], family: "brep", units: "file" },
  { id: "iges", label: "IGES", suffixes: [".iges", ".igs"], family: "brep", units: "file" },
  { id: "brep", label: "BREP", suffixes: [".brep", ".brp"], family: "brep", units: "param" },
  { id: "stl", label: "STL", suffixes: [".stl"], family: "mesh", units: "param" },
  { id: "obj", label: "OBJ", suffixes: [".obj"], family: "mesh", units: "param" },
  { id: "3mf", label: "3MF", suffixes: [".3mf"], family: "mesh", units: "file" },
  { id: "fluent", label: "Ansys Fluent mesh", suffixes: [".msh"], family: "mesh", units: "param" },
  { id: "nastran", label: "Nastran mesh", suffixes: [".nas", ".bdf"], family: "mesh", units: "param" },
  { id: "cgns", label: "CGNS mesh", suffixes: [".cgns"], family: "mesh", units: "either" },
];

const DEFAULT_UNITS = "mm";
/** The length unit an import of a file that declares none starts from. */

/** Name filter of the native file dialog (Qt syntax), in the shape `geometry.formats` returns it:
 *  every format, then one entry per format, then all files. */
function nameFilter(formats: FormatSpec[]): string {
  const globs = (list: FormatSpec[]) => list.flatMap((f) => f.suffixes.map((s) => `*${s}`)).join(" ");
  return [`Geometry files (${globs(formats)})`, ...formats.map((f) => `${f.label} (${globs([f])})`), "All files (*)"].join(";;");
}

const FALLBACK_FILTER = nameFilter(FALLBACK_FORMATS);

/** The format of a chosen file by its suffix, case-insensitive; null when the file carries a
 *  suffix none of the formats claim (All files (*) lets any file through). */
function formatOf(formats: FormatSpec[], path: string): FormatSpec | null {
  const cut = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  const dot = path.lastIndexOf(".");
  const suffix = dot > cut ? path.slice(dot).toLowerCase() : "";
  return formats.find((f) => f.suffixes.some((s) => s.toLowerCase() === suffix)) ?? null;
}

/** The `PromptDialog` rows. `close` has its own dialog and is absent. */
const PROMPTS: Partial<Record<Prompt, { title: string; label: string; placeholder: string; help: string; confirm: string }>> = {
  new: {
    title: "New project",
    label: "Project name",
    placeholder: "e.g. pipe_flow",
    help: "Starts an empty project. Save the open one first if you need it.",
    confirm: "Create",
  },
  open: {
    title: "Open project",
    label: "Project folder",
    placeholder: "C:\\projects\\pipe_flow.stokes",
    help: "The path of a .stokes folder.",
    confirm: "Open",
  },
  "save-as": {
    title: "Save project as",
    label: "Save to folder",
    placeholder: "C:\\projects\\pipe_flow.stokes",
    help: "A folder path; the .stokes suffix is added when missing.",
    confirm: "Save",
  },
  "import-geometry": {
    title: "Import geometry",
    label: "Geometry file",
    placeholder: "C:\\parts\\bracket.step",
    help: "The path of a STEP, IGES, BREP, STL, OBJ, 3MF, DXF, Fluent .msh, Nastran .nas or CGNS .cgns file on the machine the server runs on.",
    confirm: "Import",
  },
  units: {
    title: "Units of the file",
    label: "Length unit (mm, cm, m, in, ft)",
    placeholder: DEFAULT_UNITS,
    help: "This format does not say its unit, so the import takes it from here.",
    confirm: "Import",
  },
};

/** The last segment of a path, whichever separator the host's OS uses. */

/** The folder that holds a file or folder path, with its trailing separator; "" when it has none. */
function parentFolder(path: string | null | undefined): string {
  const cut = path ? Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\")) : -1;
  return path && cut >= 0 ? path.slice(0, cut + 1) : "";
}

/** Explorer's "Copy as path" wraps the path in quotes. */
function unquote(text: string): string {
  return text.replace(/^"(.*)"$/, "$1");
}

/**
 * The project name in the top bar, as a menu: New, Open, Import geometry, Save, Save as. Every
 * entry is an API command (project.new, project.open, geometry.import, project.save), so the
 * console shows it and the journal records it. A project without a path yet turns Save into Save
 * as. The menu registers the four project actions on the action bus while it is mounted; their
 * chords belong to the keymap (workspace/keymap.ts), whose bindings the menu's hints show.
 */
export default function ProjectMenu() {
  const project = useStore((s) => s.project);
  /** The server's base URL, for the thumbnail route - "" until the client exists, which
   *  leaves the placeholders in place rather than a broken image. */
  const apiBase = useStore((s) => s.client?.apiBase ?? "");
  /** The session token, which an `<img>` can only carry in the query string. */
  const token = useStore((s) => s.client?.token ?? "");

  /**
   * **`undefined` counts as dirty.** An older server does not send the field, and the safe reading
   * of "I cannot tell you" is to ask before discarding rather than to discard silently.
   */
  const dirty = project?.dirty !== false;
  const connected = useStore((s) => s.connected);
  const execute = useStore((s) => s.execute);
  const select = useStore((s) => s.select);
  const pushToast = useStore((s) => s.pushToast);
  const templates = useTemplates();
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState<Prompt | null>(null);
  // **The New dialog's data comes from the server**: the projects folder it defaults to, and the
  // full path the typed name would occupy. Resolved here rather than in the dialog so the front end
  // never re-implements the `.stokes` suffix and `$STOKES_HOME` rules that `project.new` applies.
  /** A folder the host's picker returned, which the New dialog shows instead of the default. */
  const [chosenFolder, setChosenFolder] = useState("");
  /**
   * **The in-app folder browser**, used whenever the host has no native dialog.
   *
   * `host.canPickFolders` is false in a browser - which is where the owner works - so the New
   * dialog had NO Browse button at all. `project.browse` was already there, confined to two roots
   * and marking which folders are projects; this is its UI.
   */
  const [browsing, setBrowsing] = useState(false);
  /**
   * **Recent and Samples are fetched when the menu opens**, not held: `project.recent` recomputes
   * whether each folder still exists on every call, so a cached list would show a project as
   * openable after it had been moved.
   */
  const [recent, setRecent] = useState<RecentProject[]>([]);
  const [samples, setSamples] = useState<SampleInfo[]>([]);
  const refreshLists = useCallback(() => {
    void execute("project.recent", {}, { quiet: true })
      .then((r) => setRecent(((r as { projects?: RecentProject[] }).projects ?? [])))
      .catch(() => setRecent([]));
    void execute("project.samples", {}, { quiet: true })
      .then((r) => setSamples(((r as { samples?: SampleInfo[] }).samples ?? [])))
      .catch(() => setSamples([]));
  }, [execute]);
  const loadFolder = useCallback(
    async (path: string | null): Promise<BrowseReply> => {
      const reply = (await execute("project.browse", path ? { path } : {})) as BrowseReply;
      return reply;
    },
    [execute],
  );
  /** The Export entries and their dialog; Save a copy asks its name and folder through it too. */
  const exporting = useExportMenu(loadFolder);
  const openExport = exporting.open;
  const [newDefaults, setNewDefaults] = useState<{ folder: string; path: string; exists: boolean; problem: string | null }>({
    folder: "",
    path: "",
    exists: false,
    problem: null,
  });
  /** The formats `geometry.formats` reports, and the picker's filter built from them. */
  const [formats, setFormats] = useState(FALLBACK_FORMATS);
  const [filter, setFilter] = useState(FALLBACK_FILTER);
  const [maxBytes, setMaxBytes] = useState(DEFAULT_MAX_UPLOAD_BYTES);
  /** The folder browser is up to choose an OpenFOAM case. */
  const [caseBrowsing, setCaseBrowsing] = useState(false);
  /** Counts the projects this window has moved to (New, Open): an upload that started in an earlier one is not imported. */
  const switches = useRef(0);
  const askedFormats = useRef(false);
  const trigger = useRef<HTMLButtonElement>(null);
  /** The hidden file input of the browser import (T-219 A): "Import geometry…" presses it when the host has no native picker. */
  const fileInput = useRef<HTMLInputElement>(null);
  /** Folder of the last file imported in this session: where the next picker opens. */
  const importFolder = useRef("");
  /** True while the native picker is up, so a repeated import chord cannot queue a second dialog. */
  const picking = useRef(false);
  /** The chosen file waiting for its units: a format that declares none (BREP, STL, OBJ, 3MF). */
  const awaitingUnits = useRef<string | null>(null);
  /** A dropped project waiting for the answer about unsaved work; null when Close is only a close. */
  const afterClose = useRef<string | null>(null);

  /** Runs a project command; `execute` has already logged a failure and raised its toast. */
  const run = useCallback(
    async (method: string, params: Record<string, unknown>, done: (info: ProjectInfo) => string): Promise<boolean> => {
      try {
        const info = (await execute(method, params)) as ProjectInfo;
        pushToast("ok", done(info));
        if (info.path_warning) pushToast("info", info.path_warning);
        return true;
      } catch {
        return false;
      }
    },
    [execute, pushToast],
  );

  /** A project switch: an upload under way was meant for the project that has just gone, so it is stopped. */
  const switched = useCallback(() => {
    switches.current += 1;
    useUpload.getState().cancel?.();
  }, []);
  /**
   * Ask the server where a name would go, for the "will be created at" line.
   *
   * **Debounced**, because the user types a name a character at a time and each call touches the
   * disk; and it runs when the dialog OPENS (with no name) so the empty dialog already shows the
   * folder it will use.
   */
  const resolveDefaults = useCallback(
    async (name: string, folder = "") => {
      try {
        const reply = (await execute("project.defaults", name ? (folder ? { name, folder } : { name }) : {})) as {
          folder?: string;
          path?: string;
          exists?: boolean;
        };
        setNewDefaults({
          folder: reply.folder ?? "",
          path: reply.path ?? "",
          exists: reply.exists === true,
          problem: null,
        });
      } catch (error) {
        // A failure here must not block the dialog: the path line is help, and the command that
        // creates the project is `project.new`, which reports its own problems.
        setNewDefaults({ folder: "", path: "", exists: false, problem: error instanceof Error ? error.message : null });
      }
    },
    [execute],
  );

  /**
   * The New dialog asks for its path line as the name changes.
   *
   * **Debounced**, because each call touches the disk and a name arrives a character at a time. The
   * timer is cleared on the next keystroke, so one call lands per pause.
   */
  const nameTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const resolveName = useCallback(
    (name: string, folder = "") => {
      if (nameTimer.current) clearTimeout(nameTimer.current);
      nameTimer.current = setTimeout(() => void resolveDefaults(name, folder), 120);
    },
    [resolveDefaults],
  );
  useEffect(() => () => {
    if (nameTimer.current) clearTimeout(nameTimer.current);
  }, []);

  /** The New dialog's Create: **name AND folder**, which is what the spec asks for. */
  const create = async (values: NewProjectValues) => {
    const folder = values.folder.trim();
    const params: Record<string, unknown> = { name: values.name };
    if (folder) params.path = `${folder.replace(/\/+$/, "")}/${values.name}`;
    const created = Boolean(await run("project.new", params, (info) => `Created project ${info.name}`));
    if (afterCreate(created).closeDialog) {
      usePending.setState({ project: useStore.getState().project?.path ?? "", template: values.template });
      switched();
      select(null);
      setPrompt(null);
    }
    // When nothing was created the dialog stays open; `execute` has already shown the reason.
    return null;
  };
  const openProject = useCallback(
    async (path: string) => {
      if (await run("project.open", { path }, (info) => `Opened ${info.name}`)) {
        switched();
        select(null);
        setPrompt(null);
      }
    },
    [run, select, switched],
  );

  /**
   * **A sample opens as a copy**, which `project.sample_open` makes for us - so two experiments on
   * the same sample cannot collide and the shipped one cannot be lost. The toast says "copy" for the
   * same reason the dialog does.
   */
  const openSample = useCallback(
    async (id: string) => {
      if (await run("project.sample_open", { sample: id }, (info) => `Opened a copy: ${info.name}`)) {
        switched();
        select(null);
        setPrompt(null);
      }
    },
    [run, select, switched],
  );

  /** Forget a project whose folder is gone. It is not deleted - only the list entry is. */
  const forgetRecent = useCallback(
    (path: string) => {
      void execute("project.recent.remove", { path })
        .then(() => refreshLists())
        .catch(() => undefined);
    },
    [execute, refreshLists],
  );
  const saveAs = useCallback((path: string) => run("project.save", { path }, (info) => `Saved to ${info.path ?? path}`), [run]);

  /**
   * **Close asks about unsaved work first** (menu spec rule 2), because a project with model changes
   * that simply vanished is the one loss a user cannot undo.
   *
   * The dirty test is the store's own `dirty` flag - the same one Save's disabled state uses - so
   * the prompt and the button cannot disagree about whether there is anything to lose.
   */
  const closeProject = useCallback(() => {
    if (!dirty) {
      void run("project.close", {}, () => "Project closed");
      return;
    }
    setPrompt("close");
  }, [dirty, run]);
  const hasProject = project !== null;
  const hasPath = Boolean(project?.path);

  /** Copies an OpenFOAM case into the project (`case.import`). A case the agent refuses comes back with what it found. */
  const importCase = useCallback(
    async (folder: string) => {
      setCaseBrowsing(false);
      const over = useStore.getState().partNodes.length > 0;
      try {
        const reply = (await execute("case.import", { folder })) as CaseImportReply;
        const outcome = caseImportOutcome(reply, folder, over);
        pushToast(outcome.ok ? "ok" : "error", outcome.text);
        if (reply.node_id !== undefined && outcome.ok) select(reply.node_id);
      } catch {
        // `execute` has already said why
      }
    },
    [execute, pushToast, select],
  );
  const askCase = useCallback(() => {
    if (!host.canPickFolders) {
      setCaseBrowsing(true);
      return;
    }
    void host.pickFolder("Import an OpenFOAM case", parentFolder(project?.path)).then((path) => {
      if (path) void importCase(path);
    });
  }, [project, importCase]);
  const undoAgent = useCallback(() => {
    void execute("history.undo_agent")
      .then((reply) => {
        const steps = (reply as { undone?: number }).undone ?? 0;
        pushToast("ok", `Took back ${steps} change${steps === 1 ? "" : "s"}`);
      })
      .catch(() => undefined);
  }, [execute, pushToast]);

  /** Asks for a folder: the host's native dialog when there is one, else the in-app prompt. */
  const askPath = useCallback(
    (which: "open" | "save-as") => {
      if (!host.canPickFolders) {
        setPrompt(which);
        return;
      }
      const start = project?.path ?? "";
      const picked = which === "open" ? host.pickFolder("Open project", start) : host.pickSaveFolder("Save project as", start || `${project?.name ?? "project"}.stokes`);
      void picked.then((path) => {
        if (!path) return;
        if (which === "open") void openProject(path);
        else void saveAs(path);
      });
    },
    [project, openProject, saveAs],
  );
  /**
   * Take the project's thumbnail and store it, **after a successful save**.
   *
   * The spec asks for a preview on the Recent rows and the Samples tile, and the routes existed with
   * nothing calling the writer: `project.preview.set` and `GET /api/project/preview` were both
   * built, so every project had `has_preview: false` for ever.
   *
   * **One-shot and silent.** A capture is a nicety: a canvas that cannot give a PNG, or a store that
   * refuses it, must not fail a save the user asked for - so nothing here raises and nothing is
   * reported. The next successful save overwrites whatever is there.
   */
  const capturePreview = useCallback(() => {
    const scene = currentScene();
    if (scene === null) return;
    const png = scene.captureThumbnail();
    if (png === "") return;
    const base64 = png.slice(png.indexOf(",") + 1);
    // **Silent in the CONSOLE, but not in the log.** `silent` keeps the base64 out of the command
    // log - a 320x200 PNG is tens of kilobytes of noise per save - while a REFUSAL is still worth
    // one line, because a thumbnail that never appears is otherwise impossible to diagnose: the
    // first version of this swallowed `project.preview_invalid` and left no trace at all.
    void execute("project.preview.set", { png_base64: base64 }, { silent: true }).catch((error: unknown) => {
      useStore.getState().log("info", `the project thumbnail was not stored: ${String(error).slice(0, 120)}`);
    });
  }, [execute]);

  const save = useCallback(() => {
    if (!hasProject) return;
    if (hasPath) {
      void run("project.save", {}, (info) => `Saved to ${info.path ?? "the project folder"}`).then(
        (ok) => {
          // **After the save, not before**: the thumbnail describes what was written, and a capture
          // taken first would not match the file it belongs to.
          if (ok) capturePreview();
        },
      );
    } else askPath("save-as");
  }, [hasProject, hasPath, run, askPath, capturePreview]);

  /**
   * The picker builds itself from `geometry.formats`, which needs no project (ADR-0021 decision
   * 1.1): asked once, when the menu is mounted and the connection is up. A server without the
   * command, or a call that fails, leaves the six fallback formats and their filter in place.
   */
  useEffect(() => {
    if (!connected || askedFormats.current) return;
    askedFormats.current = true;
    const client = useStore.getState().client;
    if (!client) return;
    void client
      .call<FormatsReply>("geometry.formats")
      .then((reply) => {
        const list = Array.isArray(reply?.formats) ? reply.formats : [];
        if (list.length === 0) return;
        setFormats(list);
        setFilter(typeof reply?.filter === "string" ? reply.filter : nameFilter(list));
        setMaxBytes(maxUploadBytes(reply));
      })
      .catch(() => undefined);
  }, [connected]);

  /**
   * Starts the import of a chosen file. The command returns at once; the part appears and fills
   * in through the geometry.* events the viewport follows, so there is no `wait`.
   */
  const importFile = useCallback(
    async (path: string, units?: string) => {
      try {
        if (path.toLowerCase().endsWith(".dxf")) {
          // A drawing is an outline: the server reads it and answers with the call that pulls it into a solid
          const read = (await execute("geometry.read_drawing", { path })) as DrawingReply;
          if (read.next === undefined) useStore.getState().pushToast("error", read.problem);
          else await execute(read.next.command, read.next.params);
          return;
        }
        const project = useStore.getState().project;
        const reply = await execute("geometry.import", units ? { path, units } : { path });
        if (isVolumeMesh(path)) {
          // A mesh of cells brings its own boundaries: they are made once its parts are in
          const pause = () => new Promise<void>((done) => setTimeout(done, 400));
          const line = await applyImportedZones(execute, reply, pause);
          if (line !== null && useStore.getState().project === project) useStore.getState().pushToast("info", line);
        }
      } catch {
        // `execute` has already logged the failure and raised its toast
      }
    },
    [execute],
  );

  /**
   * Starts the import of a path. A format the file does not declare the units of (BREP and the
   * mesh formats) asks for them first, since only the command's `units` can name them.
   */
  const startImport = useCallback(
    (path: string) => {
      if (formatOf(formats, path)?.units === "param") {
        awaitingUnits.current = path;
        setPrompt("units");
        return;
      }
      void importFile(path);
    },
    [formats, importFile],
  );

  /**
   * A file from this browser (the picker's or a drop's): sent to the server, which answers with the
   * path it kept it at, and then imported like a typed path (so BREP and the mesh formats still ask
   * for their units). A refused name, a cancel or a failure is said by `uploadForImport` and ends here.
   */
  const importUploaded = useCallback(
    async (file: File) => {
      if (!hasProject) {
        pushToast("info", "Create or open a project first.");
        return;
      }
      void execute("geometry.prepare", {}, { silent: true }).catch(() => undefined);
      const started = { project: useStore.getState().project, epoch: switches.current };
      const path = await uploadForImport(file, formats, maxBytes);
      if (path === null) return;
      // The file went up while the window moved to another project: it must not land in that one.
      if (!sameProject(started, { project: useStore.getState().project, epoch: switches.current })) {
        pushToast("info", `The project changed while ${file.name} was uploading, so it was not imported. Import it again in the project you want.`);
        return;
      }
      startImport(path);
    },
    [hasProject, execute, pushToast, formats, maxBytes, startImport],
  );

  /** Import geometry…: warms the import worker, then asks for the file (native picker, the browser's file input). */
  const importGeometry = useCallback(() => {
    if (!hasProject || picking.current) return;
    // The worker loads the CAD kernel while the user browses. Not awaited; an error is ignored
    // here because geometry.import reports it (a missing CAD extra, say) with its own toast.
    void execute("geometry.prepare", {}, { silent: true }).catch(() => undefined);
    if (!host.canPickFiles) {
      // A browser has no path to give the server: the file itself goes up (T-219 A). The typed path
      // stays one entry away ("Server path…") for a file that is already on the server's machine.
      fileInput.current?.click();
      return;
    }
    picking.current = true;
    void host
      .pickFile("Import geometry", importFolder.current || parentFolder(project?.path), filter)
      .then((path) => {
        if (!path) return;
        importFolder.current = parentFolder(path);
        startImport(path);
      })
      .finally(() => {
        picking.current = false;
      });
  }, [hasProject, project, execute, filter, startImport]);

  /**
   * **The tree's "Import geometry…" entry, heard here.**
   *
   * The picker, the browser fallback, the remembered folder and the units question all live in this
   * component, because they are one flow. The tree announcing what was asked for keeps ONE flow
   * rather than a second picker that would skip the warm-up and the staging a large CAD file needs -
   * which is the same reason the folder card announces its Add rather than owning a form.
   */
  useEffect(() => {
    const heard = () => importGeometry();
    document.addEventListener("stokes:import-geometry", heard);
    return () => document.removeEventListener("stokes:import-geometry", heard);
  }, [importGeometry]);


  /**
   * A project folder dropped on the window. Unsaved work is asked about first, as Close does; a folder the
   * server does not know opens the Open dialog, where it can be browsed to.
   */
  const openDropped = useCallback(
    async (folder: DroppedFolder) => {
      let paths: string[];
      try {
        paths = locatedPaths(await execute("project.locate", { name: folder.name, sha256: await projectDigest(folder) }, { silent: true }));
      } catch {
        pushToast("error", `${folder.name} could not be read as a Stokes project.`);
        return;
      }
      if (paths.length !== 1) {
        pushToast("info", paths.length === 0 ? `Browse to ${folder.name}: a dropped folder does not say where it is.` : `There are ${paths.length} identical copies of ${folder.name}. Choose one.`);
        refreshLists();
        setPrompt("open");
        return;
      }
      if (hasProject && dirty) {
        afterClose.current = paths[0];
        setPrompt("close");
      } else void openProject(paths[0]);
    },
    [execute, pushToast, refreshLists, hasProject, dirty, openProject],
  );
  useEffect(() => setProjectDropHandler((folder) => void openDropped(folder)), [openDropped]);

  // A file dropped on the viewport comes through the same upload as the picker's.
  useEffect(() => setImportHandler((file) => void importUploaded(file)), [importUploaded]);

  // The keymap (and the ribbon and the palette) run these by action id; which chord does it is the
  // workspace's `shortcuts`, so a rebinding needs nothing here. Without a project they do nothing.
  useEffect(() => {
    const stops = [
      registerAction("project.save", save),
      registerAction("project.saveAs", () => {
        if (hasProject) askPath("save-as");
      }),
      registerAction("project.saveCopy", () => {
        if (hasProject) openExport("copy");
      }),
      registerAction("project.open", () => askPath("open")),
      registerAction("project.importStep", importGeometry),
    ];
    return () => stops.forEach((stop) => stop());
  }, [save, hasProject, askPath, openExport, importGeometry]);

  const openKeys = useShortcut("project.open");
  const importKeys = useShortcut("project.importStep");
  const saveKeys = useShortcut("project.save");
  const saveAsKeys = useShortcut("project.saveAs");
  const saveCopyKeys = useShortcut("project.saveCopy");
  const closeKeys = useShortcut("project.close");
  const settingsKeys = useShortcut("app.settings");
  const undoKeys = useShortcut("history.undo");
  const redoKeys = useShortcut("history.redo");
  /** The unit the units question starts from: the user's Default import unit (Settings → Units). */
  const importUnit = useWorkspace((s) => s.document.preferences.import.units);
  const items: MenuItemSpec[] = [
    { type: "heading", id: "where", label: project ? (project.path ?? "Not saved yet") : "No project open" },
    {
      id: "new",
      label: "New project…",
      icon: <FilePlus size={14} />,
      // **Resolve the folder before the dialog is shown**, so the empty dialog already says where
      // the project will go rather than showing the line a moment later.
      onSelect: () => {
        setPrompt("new");
        void resolveDefaults("");
      },
    },
    {
      id: "open",
      label: "Open…",
      icon: <FolderOpen size={14} />,
      hint: openKeys.hint,
      // **The dialog, not the native folder picker**: it carries Recent, Browse and Samples, and the
      // spec asks for a project browser rather than "a typed path". The lists are refreshed on the
      // way in, because `exists` is computed per call.
      onSelect: () => {
        refreshLists();
        setPrompt("open");
      },
    },
    { id: "import-geometry", label: "Import geometry…", icon: <Import size={14} />, hint: importKeys.hint, disabled: !hasProject, onSelect: importGeometry },
    // The browser's secondary entry: a file that already lives on the machine the server runs on.
    ...(host.canPickFiles ? [] : [{ id: "import-server-path", label: "Server path…", icon: <Server size={14} />, disabled: !hasProject, onSelect: () => setPrompt("import-geometry") } satisfies MenuItemSpec]),
    { id: "import-case", label: "Import OpenFOAM case…", icon: <FolderInput size={14} />, disabled: !hasProject, description: "Copies a case folder into this project. The original is only read.", onSelect: askCase },
    { type: "separator", id: "sep" },
    { id: "save", label: "Save", icon: <Save size={14} />, hint: saveKeys.hint, disabled: !hasProject, onSelect: save },
    { id: "save-as", label: "Save as…", icon: <SaveAll size={14} />, hint: saveAsKeys.hint, disabled: !hasProject, onSelect: () => askPath("save-as") },
    {
      id: "open-recent",
      label: "Open recent",
      icon: <Clock size={14} />,
      // **Last 10, name and short path, from the same fetch the Open dialog uses.** A vanished
      // project is greyed here with its reason rather than dropped, matching the dialog's rule.
      description: recent.length === 0 ? "No projects have been opened yet." : "The projects you had open last.",
      disabled: recent.length === 0,
      items: recent.slice(0, 10).map((row) => ({
        id: `recent-${row.path}`,
        label: `${row.name}  ·  ${shortPath(row.path).replace(/^…\//, "")}`,
        description: row.exists ? row.path : `${row.path} — folder not found`,
        disabled: !row.exists,
        onSelect: () => void openProject(row.path),
      })),
    },
    {
      id: "save-copy",
      label: "Save a copy…",
      icon: <Copy size={14} />,
      hint: saveCopyKeys.hint,
      // **The entry the busy refusal names.** `Save as` is refused while a run is in flight, and the
      // refusal says "use Save a copy" - so this must be reachable for that sentence to mean
      // anything.
      disabled: !hasProject,
      // The session stays in this project: the copy is written and left where it is.
      onSelect: () => openExport("copy"),
    },
    { id: "duplicate", label: "Duplicate…", icon: <CopyPlus size={14} />, disabled: !hasProject, description: "A second project with everything, or the set-up alone.", onSelect: () => project && openDuplicate(project.name, null) },
    { type: "separator", id: "sep-edit" },
    { id: "undo", label: "Undo", icon: <Undo2 size={14} />, hint: undoKeys.hint, disabled: project?.can_undo !== true, onSelect: () => runAction("history.undo") },
    { id: "redo", label: "Redo", icon: <Redo2 size={14} />, hint: redoKeys.hint, disabled: project?.can_redo !== true, onSelect: () => runAction("history.redo") },
    // Only while there is something of theirs to take back: most projects are never touched by an agent.
    ...(project?.agent_changes === true
      ? [{ id: "undo-agent", label: "Undo assistants' changes", icon: <Bot size={14} />, description: "Goes back to before an assistant's first change, yours since then included.", onSelect: undoAgent } satisfies MenuItemSpec]
      : []),
    { type: "separator", id: "sep-template" },
    { id: "template", label: "Set-up template…", icon: <LayoutTemplate size={14} />, disabled: !hasProject, description: "Set up a kind of case in one step, after you have read it.", onSelect: () => openTemplateDialog() },
    { id: "template-save", label: "Save set-up as template…", icon: <BookmarkPlus size={14} />, disabled: !hasProject, description: "Keep this set-up for another geometry.", onSelect: openSaveTemplate },
    { type: "separator", id: "sep-close" },
    {
      id: "close",
      label: "Close project",
      icon: <X size={14} />,
      hint: closeKeys.hint,
      disabled: !hasProject,
      // The reason lives in `description`, which the menu shows on hover and gives to a screen
      // reader - `disabled` itself is only the boolean.
      description: hasProject ? "Asks about unsaved changes first." : "No project is open.",
      onSelect: closeProject,
    },
    // Settings needs no project: it is the user's, not the project's.
    { type: "separator", id: "sep-export" },
    exporting.item,
    { type: "separator", id: "sep-settings" },
    { id: "settings", label: "Settings…", icon: <Settings2 size={14} />, hint: settingsKeys.hint, onSelect: () => runAction("app.settings") },
  ];

  // **The dialogs that have their own component are excluded here**, or their entry renders twice:
  // `new` (New project), `open` (the project browser) and `close` (the dirty prompt). Measured with
  // `open` missing from this list: the file-prompt dialog drew ON TOP of the browser and swallowed
  // every click, so the Samples tab could not be reached at all.
  const spec = prompt && !["new", "open", "close"].includes(prompt) ? (PROMPTS[prompt] ?? null) : null;
  const initial = prompt === "units" ? (isVolumeMesh(awaitingUnits.current ?? "") ? "m" : importUnit) : prompt === "save-as" && project ? (project.path ?? `${project.name}.stokes`) : "";
  /** Leaves the open project: for the one that was dropped, else for the start screen. */
  const leave = () => {
    const next = afterClose.current;
    afterClose.current = null;
    if (next !== null) void openProject(next);
    else void run("project.close", {}, () => "Project closed");
  };
  const cancel = () => {
    afterClose.current = null;
    // The units question is the one prompt with a file waiting behind it: backing out of it ends an import, and says so.
    const waiting = awaitingUnits.current;
    awaitingUnits.current = null;
    setPrompt(null);
    if (prompt === "units") pushToast("info", importCancelledText(waiting));
  };
  const submit = (value: string) => {
    const which = prompt;
    setPrompt(null);
    // "new" is NOT here: the New dialog needs two fields and its own resolved path, so it calls
    // `create` directly and `PromptDialog` never sees it.
    if (which === "open") void openProject(value);
    else if (which === "save-as") void saveAs(value);
    else if (which === "import-geometry") startImport(unquote(value));
    else if (which === "units") {
      const path = awaitingUnits.current;
      awaitingUnits.current = null;
      if (path) void importFile(path, value);
    }
  };

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className="project-btn no-drag"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Project menu, ${project?.name ?? "no project"}`}
        onClick={() => {
          // **The lists are refreshed as the menu OPENS.** `Open recent` shows them inline, and
          // `project.recent` recomputes `exists` on every call - so a list fetched once at mount
          // would offer a project whose folder had since been moved.
          if (!open) refreshLists();
          setOpen((was) => !was);
        }}
      >
        <span className="truncate">{project?.name ?? "No project"}</span>
        <ChevronDown size={14} className="muted shrink-0" />
      </button>
      <input
        ref={fileInput}
        type="file"
        hidden
        tabIndex={-1}
        aria-hidden="true"
        accept={acceptList(formats)}
        data-ws="import-file-input"
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          e.currentTarget.value = ""; // the same file again must fire a change
          if (file) void importUploaded(file);
        }}
      />
      <Menu open={open} anchor={trigger} onClose={() => setOpen(false)} items={items} label="Project" placement="bottom-start" />
      {/*
        **The dirty-project prompt** (menu spec rule 2): Save / Don't save / Cancel. It is a small
        dialog of its own rather than a `PromptDialog` because there is no field - the three answers
        ARE the content, and Cancel must be reachable by Escape.
      */}
      {prompt === "close" && (
        <div
          className="scrim"
          onPointerDown={(e) => {
            if (e.target === e.currentTarget) cancel();
          }}
        >
          <div className="dialog glass" role="dialog" aria-modal="true" aria-labelledby="close-title">
            <h2 id="close-title" className="mb-3 text-[15px] font-semibold">
              Save changes to {project?.name ?? "this project"}?
            </h2>
            <p className="mb-3 text-[12.5px]" style={{ color: "var(--text-muted)" }}>
              Closing without saving loses your changes.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn no-drag" onClick={cancel}>
                Cancel
              </button>
              <button
                type="button"
                className="btn no-drag"
                data-ws="close-discard"
                onClick={() => {
                  setPrompt(null);
                  leave();
                }}
              >
                Don't save
              </button>
              <button
                type="button"
                className="btn primary no-drag"
                data-ws="close-save"
                onClick={() => {
                  setPrompt(null);
                  if (hasPath) {
                    // Only a save that worked may leave: a failed one would lose the work it was asked to keep.
                    void run("project.save", {}, () => "Saved").then((ok) => {
                      if (ok) leave();
                      else afterClose.current = null;
                    });
                  } else {
                    afterClose.current = null;
                    askPath("save-as");
                  }
                }}
              >
                Save
              </button>
            </div>
          </div>
        </div>
      )}
      <OpenProjectDialog
        apiBase={apiBase}
        token={token}
        open={prompt === "open"}
        recent={recent}
        samples={samples}
        load={loadFolder}
        onForget={forgetRecent}
        onOpen={(path) => void openProject(path)}
        onOpenSample={(id) => void openSample(id)}
        onCancel={cancel}
      />
      <FolderBrowser
        open={browsing}
        title="Where to create the project"
        start={newDefaults.folder}
        load={loadFolder}
        onChoose={(path) => {
          setChosenFolder(path);
          setBrowsing(false);
        }}
        onCancel={() => setBrowsing(false)}
      />
      <FolderBrowser open={caseBrowsing} title="Import an OpenFOAM case" load={loadFolder} onChoose={(path) => void importCase(path)} onCancel={() => setCaseBrowsing(false)} />
      <NewProjectDialog
        open={prompt === "new"}
        defaultFolder={newDefaults.folder}
        resolvedPath={newDefaults.path}
        collides={newDefaults.exists}
        templates={templates}
        problem={newDefaults.problem}
        // **Browse is always offered.** With a native host dialog it opens that; without one - the
        // browser, which is where the owner works - it opens the in-app browser over
        // `project.browse`. The first version passed `undefined` in a browser, so the button the
        // spec asks for was simply absent.
        onBrowse={() => {
          if (!host.canPickFolders) {
            setBrowsing(true);
            return;
          }
          // **The host's answer is informational**: `project.new` takes one `path`, and the dialog
          // composes it from the folder plus the name. Asking the server to resolve a folder as if
          // it were a name produced a path under `/projects/<folder>/` - measured.
          void host.pickFolder("Where to create the project", newDefaults.folder).then((picked) => {
            if (picked) setChosenFolder(picked);
          });
        }}
        chosenFolder={chosenFolder}
        onNameChange={resolveName}
        onSubmit={create}
        onCancel={cancel}
      />
      {exporting.dialog}
      <PromptDialog
        key={prompt ?? "none"}
        open={spec !== null}
        title={spec?.title ?? ""}
        label={spec?.label ?? ""}
        placeholder={spec?.placeholder}
        help={spec?.help}
        confirmLabel={spec?.confirm}
        initialValue={initial}
        onSubmit={submit}
        onCancel={cancel}
      />
    </>
  );
}
