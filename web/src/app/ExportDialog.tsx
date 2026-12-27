/**
 * The Export dialog: a name, a folder and the few choices the kind has (`exportDataModel.ts`). Save a copy
 * uses it too, since it asks the same two questions. A refusal of the server stays in the dialog, so the
 * reason is read where it can be acted on.
 */
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Segmented } from "../components/ui";
import { formProblem, initialForm, targetName, TITLES, type ExportContext, type ExportForm, type ExportKind, type Times } from "./exportDataModel";

interface Props {
  kind: ExportKind;
  context: ExportContext;
  /** Opens a folder chooser; resolves to the folder, or null when backed out of. */
  onBrowse: (title: string, start: string) => Promise<string | null>;
  /** Resolves to a message to keep the dialog open with, or null when the export has started or is done. */
  onSubmit: (form: ExportForm) => Promise<string | null>;
  onCancel: () => void;
}

const TIMES: { value: Times; label: string }[] = [
  { value: "none", label: "None" },
  { value: "latest", label: "Last" },
  { value: "all", label: "All" },
];

export default function ExportDialog({ kind, context, onBrowse, onSubmit, onCancel }: Props) {
  const [form, setForm] = useState<ExportForm>(() => initialForm(kind, context));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const browsing = useRef(false);
  const cancelRef = useRef(onCancel);
  useEffect(() => {
    cancelRef.current = onCancel;
  });
  const ids = { title: useId(), name: useId(), folder: useId(), source: useId(), note: useId() };

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    input.current?.focus();
    input.current?.select();
    const onKey = (e: globalThis.KeyboardEvent) => {
      // While the folder browser is on top, Escape is its own.
      if (e.key !== "Escape" || browsing.current) return;
      e.preventDefault(); // the global handler must not also clear the selection
      e.stopPropagation();
      cancelRef.current();
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      previous?.focus?.();
    };
  }, []);

  const change = (next: Partial<ExportForm>) => {
    setForm((f) => ({ ...f, ...next }));
    setError(null);
  };
  const problem = formProblem(kind, form);

  const browse = async () => {
    browsing.current = true;
    try {
      const folder = await onBrowse("Export to folder", form.folder);
      if (folder !== null) change({ folder });
    } finally {
      browsing.current = false;
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || problem !== null) return;
    setBusy(true);
    try {
      setError(await onSubmit(form));
    } finally {
      setBusy(false);
    }
  };

  const trap = (e: KeyboardEvent<HTMLFormElement>) => {
    if (e.key !== "Tab") return;
    const nodes = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("input, select, button:not([disabled]):not([tabindex='-1'])"));
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last?.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first?.focus();
    }
  };

  const fromRun = kind === "case" && form.source.startsWith("run:");
  const zippable = kind === "case" || kind === "mesh" || kind === "results";
  const note = error ?? problem;
  return createPortal(
    <div
      className="scrim"
      onPointerDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <form className="dialog glass" role="dialog" aria-modal="true" aria-labelledby={ids.title} aria-describedby={ids.note} onSubmit={(e) => void submit(e)} onKeyDown={trap} data-ws={`export-dialog-${kind}`}>
        <h2 id={ids.title} className="mb-3 text-[15px] font-semibold">
          {TITLES[kind]}
        </h2>

        {kind === "case" && context.sources.length > 1 && (
          <>
            <label htmlFor={ids.source} className="mb-1 block text-[12.5px]">
              From
            </label>
            <select id={ids.source} className="field mb-3" value={form.source} onChange={(e) => change({ source: e.target.value })} data-ws="export-source">
              {context.sources.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </>
        )}

        {(kind === "stl" || kind === "step") && context.selectedParts.length > 0 && context.selectedParts.length < context.parts.length && (
          <div className="mb-3">
            <Segmented
              label="Parts to export"
              value={form.selectedOnly ? "selected" : "all"}
              options={[
                { value: "selected", label: `Selected (${context.selectedParts.length})` },
                { value: "all", label: `All (${context.parts.length})` },
              ]}
              onChange={(value) => change({ selectedOnly: value === "selected" })}
            />
          </div>
        )}

        {kind === "mesh" && (
          <fieldset className="mb-3 border-0 p-0">
            <Tick checked={form.polymesh} onChange={(polymesh) => change({ polymesh })} tip="The mesh files an OpenFOAM case reads.">OpenFOAM polyMesh</Tick>
            <Tick checked={form.stl} onChange={(stl) => change({ stl })} tip="One STL file per boundary patch, in metres.">Boundary as STL</Tick>
            <Tick checked={form.vtk} onChange={(vtk) => change({ vtk })} tip="Every cell, for ParaView.">VTK for ParaView</Tick>
            <Tick checked={form.cgns} onChange={(cgns) => change({ cgns })} tip="For solvers and viewers that read CGNS 4. Needs StokesMesh on the mesh's host.">CGNS</Tick>
            <Tick checked={form.su2} onChange={(su2) => change({ su2 })} tip="For SU2. Polyhedra are cut into tetrahedra and pyramids. Needs StokesMesh.">SU2</Tick>
            <Tick checked={form.fluent} onChange={(fluent) => change({ fluent })} tip="An Ansys Fluent mesh (.msh). Every domain and boundary keeps its name and type.">Ansys Fluent</Tick>
            <Tick checked={form.fire} onChange={(fire) => change({ fire })} tip="An AVL FIRE mesh (.fpma), its boundaries as named selections. Needs StokesMesh.">AVL FIRE</Tick>
          </fieldset>
        )}

        {kind === "results" && (
          <fieldset className="mb-3 border-0 p-0">
            <Tick checked={form.tables} onChange={(tables) => change({ tables })} tip="Surface averages, streams, monitors and residuals.">CSV tables</Tick>
            <Tick checked={form.points} onChange={(points) => change({ points })} tip="Every surface point with its field values; large on a fine mesh.">CSV of surface points</Tick>
          </fieldset>
        )}

        {(kind === "results" || fromRun) && (
          <div className="mb-3" title={kind === "results" ? "The fields in every cell, as VTK files ParaView opens." : "The solved times to take along."}>
            <div className="mb-1 text-[12.5px]">{kind === "results" ? "Fields for ParaView" : "Solved times"}</div>
            <Segmented label={kind === "results" ? "Fields for ParaView" : "Solved times"} value={form.times} options={TIMES} onChange={(times) => change({ times })} />
          </div>
        )}

        <label htmlFor={ids.name} className="mb-1 block text-[12.5px]">
          Name
        </label>
        <input ref={input} id={ids.name} className={`field ${problem !== null ? "error" : ""}`} value={form.name} spellCheck={false} autoComplete="off" onChange={(e) => change({ name: e.target.value })} data-ws="export-name" />

        <label htmlFor={ids.folder} className="mb-1 mt-3 block text-[12.5px]">
          Folder
        </label>
        <div className="flex gap-2">
          <input id={ids.folder} className="field" value={form.folder} spellCheck={false} autoComplete="off" onChange={(e) => change({ folder: e.target.value })} data-ws="export-folder" />
          <button type="button" className="btn no-drag" onClick={() => void browse()}>
            Browse…
          </button>
        </div>

        {zippable && (
          <div className="mt-3">
            <Tick checked={form.zip} onChange={(zip) => change({ zip })} tip="Write one .zip file instead of a folder.">One zip file</Tick>
          </div>
        )}

        <div id={ids.note} className="mt-1.5 min-h-[18px] text-[12px]" role={note !== null ? "alert" : undefined} style={{ color: note !== null ? "var(--danger)" : "var(--text-muted)" }} data-ws="export-note">
          {note ?? `Writes ${targetName(kind, form)}`}
        </div>

        <div className="mt-3 flex justify-end gap-2">
          <button type="button" className="btn no-drag" onClick={onCancel}>
            Cancel
          </button>
          <button type="submit" className="btn primary no-drag" disabled={busy || problem !== null} data-ws="export-submit">
            {kind === "copy" ? "Save" : "Export"}
          </button>
        </div>
      </form>
    </div>,
    document.body,
  );
}

function Tick({ checked, onChange, tip, children }: { checked: boolean; onChange: (next: boolean) => void; tip: string; children: ReactNode }) {
  return (
    <label className="flex items-center gap-2 py-0.5 text-[12.5px]" title={tip}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {children}
    </label>
  );
}
