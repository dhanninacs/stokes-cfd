/**
 * The project menu's Export entries and the dialog behind them, Save a copy included. The entries say why
 * they are off; what can be exported is read from the tree and the runs the window already holds.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Download } from "lucide-react";
import type { NodeSummary } from "../api/types";
import { FolderBrowser, type BrowseReply } from "../components/FolderBrowser";
import type { MenuItemSpec } from "../components/Menu";
import { findMeshNodes, readResult } from "../panels/meshPanelModel";
import { useStore } from "../state/store";
import ExportDialog from "./ExportDialog";
import { exportRequest, writtenText, type CaseSource, type ExportContext, type ExportForm, type ExportKind } from "./exportDataModel";
import { noteExportStarted, useExportJob } from "./exportJobs";
import { host } from "./host";

/** The run states whose case and results are whole; a failed or cancelled run still has a case. */
const SOLVED: ReadonlySet<string> = new Set(["done", "done_unconverged"]);
const ENDED: ReadonlySet<string> = new Set(["done", "done_unconverged", "failed", "cancelled"]);
/** The most runs the case dialog lists, the newest first. */
const MAX_RUNS = 20;

function foamCases(tree: NodeSummary | null): CaseSource[] {
  const out: CaseSource[] = [];
  const walk = (node: NodeSummary) => {
    if (node.type === "foam_case") out.push({ value: `case:${node.id}`, label: `Imported case ${node.name}` });
    node.children?.forEach(walk);
  };
  if (tree !== null) walk(tree);
  return out;
}

export function useExportMenu(load: (path: string | null) => Promise<BrowseReply>): { item: MenuItemSpec; open: (kind: ExportKind) => void; dialog: ReactNode } {
  const project = useStore((s) => s.project);
  const tree = useStore((s) => s.tree);
  const parts = useStore((s) => s.parts);
  const selection = useStore((s) => s.picked.bodies);
  const runs = useStore((s) => s.run.runs);
  const execute = useStore((s) => s.execute);
  const pushToast = useStore((s) => s.pushToast);
  const busy = useExportJob((s) => s.job !== null);
  const [kind, setKind] = useState<ExportKind | null>(null);
  const [browse, setBrowse] = useState<{ title: string; start: string } | null>(null);
  const chosen = useRef<((folder: string | null) => void) | null>(null);

  // `findMeshNodes` is the panel's own accessor, so the menu and the Mesh panel agree on whether a mesh exists.
  const mesh = useMemo(() => readResult(findMeshNodes(tree).result), [tree]);
  const hasMesh = mesh !== null && mesh.phase === "done" && !mesh.error;
  const partIds = useMemo(() => Object.keys(parts), [parts]);
  const solved = runs.find((r) => SOLVED.has(r.state)) ?? null;
  const context = useMemo<ExportContext>(() => {
    const sources: CaseSource[] = [
      // An imported case is its own set-up; its mesh alone does not make one of the model's.
      ...foamCases(tree),
      ...(hasMesh && partIds.length > 0 ? [{ value: "setup", label: "Set-up now" }] : []),
      ...runs.filter((r) => ENDED.has(r.state)).slice(0, MAX_RUNS).map((r) => ({ value: `run:${r.id}`, label: `Run ${r.name || r.id}` })),
    ];
    return {
      project: project?.name ?? "project",
      path: project?.path ?? "",
      parts: partIds,
      selectedParts: selection.filter((id) => partIds.includes(id)),
      sources,
      run: solved?.id ?? null,
    };
  }, [hasMesh, tree, runs, project, partIds, selection, solved]);

  // A dialog belongs to the project it was opened in.
  const path = project?.path ?? null;
  useEffect(() => setKind(null), [path]);

  const open = useCallback((which: ExportKind) => setKind(which), []);

  const submit = useCallback(
    async (form: ExportForm): Promise<string | null> => {
      if (kind === null) return null;
      const request = exportRequest(kind, form, context);
      try {
        // Silent: the refusal is shown in the dialog, not in a toast behind it.
        const reply = await execute(request.command, request.params, { silent: true });
        if (request.background) noteExportStarted(reply);
        else pushToast("ok", writtenText(kind, reply));
        setKind(null);
        return null;
      } catch (error) {
        return error instanceof Error ? error.message : String(error);
      }
    },
    [kind, context, execute, pushToast],
  );

  const pick = useCallback((title: string, start: string): Promise<string | null> => {
    if (host.canPickFolders) return host.pickFolder(title, start);
    return new Promise((resolve) => {
      chosen.current = resolve;
      setBrowse({ title, start });
    });
  }, []);
  const picked = (folder: string | null) => {
    setBrowse(null);
    chosen.current?.(folder);
    chosen.current = null;
  };

  const running = "An export is running; wait for it or cancel it.";
  const noParts = "There are no parts to export yet.";
  const entry = (id: ExportKind, label: string, ready: boolean, why: string, what: string): MenuItemSpec => ({
    id: `export-${id}`,
    label,
    disabled: !ready,
    description: ready ? what : why,
    onSelect: () => open(id),
  });
  const background = (ready: boolean, why: string): [boolean, string] => [ready && !busy, busy ? running : why];
  const item: MenuItemSpec = {
    id: "export",
    label: "Export",
    icon: <Download size={14} />,
    description: "Write files for other programs.",
    disabled: project === null,
    items: [
      entry("stl", "Parts as STL…", partIds.length > 0, noParts, "One STL file per part, in metres."),
      entry("step", "Parts as STEP…", partIds.length > 0, noParts, "One STEP file with the CAD bodies; mesh-only parts have none."),
      entry("mesh", "Mesh…", ...background(hasMesh, "Generate a mesh first."), "OpenFOAM polyMesh, boundary STL or VTK."),
      entry("case", "OpenFOAM case…", ...background(context.sources.length > 0, "Generate a mesh first."), "A complete case, ready to run elsewhere."),
      entry("results", "Results…", ...background(solved !== null, "Finish a run first."), "CSV tables, and fields for ParaView."),
    ],
  };

  const dialog = (
    <>
      {kind !== null && <ExportDialog key={kind} kind={kind} context={context} onBrowse={pick} onSubmit={submit} onCancel={() => setKind(null)} />}
      <FolderBrowser open={browse !== null} title={browse?.title ?? ""} start={browse?.start} load={load} onChoose={picked} onCancel={() => picked(null)} />
    </>
  );
  return { item, open, dialog };
}
