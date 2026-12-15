/**
 * "Browse library…": search every provider, narrow by fluid or solid and by provider, see a material's
 * values at a temperature before adding it, and import one from a file. The search, the values and the checks
 * are the server's; saved materials (the personal library) are one more provider, and can be deleted here.
 */
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { Trash2, Upload } from "lucide-react";
import type { LibraryRecord, MaterialProvider } from "../api/types";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Button, IconButton, Segmented } from "../components/ui";
import { useStore } from "../state/store";
import { formatNumber, prettyUnit } from "../util/units";
import { callMaterial, canPickMaterial, importMaterialText, pickMaterialText, refusal, type AddedMaterial } from "./materialApi";
import { PROPERTY_LABELS } from "./materialEditorModel";
import { librarySearchParams, providerLabel, type LibraryKind } from "./materialPick";

const KINDS: { value: LibraryKind; label: string }[] = [
  { value: "any", label: "All" },
  { value: "fluid", label: "Fluids" },
  { value: "solid", label: "Solids" },
];
/** The property kinds' dimensions, to name the SI unit of a previewed value. */
const PREVIEW: readonly [string, string][] = [
  ["density", "density"],
  ["viscosity", "dynamic_viscosity"],
  ["specific_heat", "specific_heat"],
  ["thermal_conductivity", "thermal_conductivity"],
];
const keyOf = (r: Pick<LibraryRecord, "provider" | "fluid">) => `${r.provider}:${r.fluid}`;

interface Props {
  open: boolean;
  providers: readonly MaterialProvider[];
  busy: boolean;
  onClose(): void;
  onAdd(record: LibraryRecord): void;
  /** A material a file added to the project; the caller decides what to give it to. */
  onImported(material: AddedMaterial): void;
}

export default function MaterialLibrary({ open, providers, busy, onClose, onAdd, onImported }: Props) {
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState<string | null>(null);
  const [kind, setKind] = useState<LibraryKind>("any");
  const [records, setRecords] = useState<readonly LibraryRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [seen, setSeen] = useState<LibraryRecord | null>(null);
  const [asked, setAsked] = useState(0);
  const file = useRef<HTMLInputElement>(null);

  // The search is the server's; the field's own debounce keeps a keypress from a round trip.
  useEffect(() => {
    if (!open || useStore.getState().client === null) return;
    let live = true;
    const timer = window.setTimeout(() => {
      void callMaterial("material.library_search", librarySearchParams(query, provider, kind))
        .then((answer) => {
          if (!live) return;
          const found = answer as { records?: LibraryRecord[]; total?: number };
          setRecords(found.records ?? []);
          setTotal(found.total ?? 0);
          setError("");
        })
        .catch((err: unknown) => {
          if (!live) return;
          setRecords([]);
          setTotal(0);
          setError(refusal(err));
        });
    }, 180);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [open, query, provider, kind, asked]);

  const take = async (text: string) => {
    setError("");
    try {
      onImported(await importMaterialText(text));
    } catch (err) {
      setError(refusal(err));
    }
  };
  const choose = async () => {
    if (!canPickMaterial()) return file.current?.click();
    try {
      const text = await pickMaterialText();
      if (text !== null) await take(text);
    } catch (err) {
      setError(refusal(err));
    }
  };
  const chosen = async (event: ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files?.[0];
    event.target.value = "";
    if (picked !== undefined) await take(await picked.text());
  };
  const forget = async (record: LibraryRecord) => {
    if (!window.confirm(`Delete ${record.name} from your library? This cannot be undone. Projects that use it keep their copy.`)) return;
    try {
      await callMaterial("material.remove_from_library", { name: record.fluid });
      setSeen(null);
      setAsked((n) => n + 1);
    } catch (err) {
      setError(refusal(err));
    }
  };

  return (
    <Dialog
      open={open}
      wide
      title="Browse material library"
      onClose={onClose}
      actions={
        <>
          <Button onClick={() => void choose()} disabled={busy} title="Add a material somebody exported" data-ws="material-import">
            <Upload size={13} /> Import a file…
          </Button>
          <Button onClick={onClose} disabled={busy}>
            Close
          </Button>
        </>
      }
    >
      <input ref={file} type="file" accept=".json,application/json" hidden onChange={(e) => void chosen(e)} />
      <input className="field mb-2" placeholder="Search by name, formula or alias…" value={query} autoComplete="off" spellCheck={false} onChange={(e) => setQuery(e.target.value)} />
      <div className="mb-2 flex flex-wrap items-center gap-1">
        <Segmented label="Kind of material" value={kind} onChange={setKind} options={KINDS} />
        {providers.map((item) => (
          <Button key={item.name} active={provider === item.name} aria-pressed={provider === item.name} title={item.note} onClick={() => setProvider(provider === item.name ? null : item.name)}>
            {providerLabel(item.name)}
          </Button>
        ))}
      </div>
      {error !== "" && (
        <div role="alert" className="mb-2 text-[12px]" style={{ color: "var(--danger)" }}>
          {error}
        </div>
      )}
      <ul className="m-0 max-h-[260px] list-none overflow-y-auto p-0">
        {records.map((record) => (
          <li key={keyOf(record)} className="flex items-center gap-2 py-1">
            <button type="button" className="min-w-0 flex-1 truncate text-left text-[12.5px] hover:underline" aria-expanded={seen !== null && keyOf(seen) === keyOf(record)} title="Show its values" onClick={() => setSeen(record)} data-ws="material-record">
              {record.name} <span className="muted">{record.formula}</span>
            </button>
            <span className="muted text-[11px]">{providerLabel(record.provider)}</span>
            {record.provider === "user_library" && (
              <IconButton label={`Delete ${record.name} from your library`} onClick={() => void forget(record)} disabled={busy}>
                <Trash2 size={12} />
              </IconButton>
            )}
            <Button disabled={busy} onClick={() => onAdd(record)}>
              Add
            </Button>
          </li>
        ))}
        {records.length === 0 && error === "" && <li className="muted text-[12px]">No matches.</li>}
      </ul>
      {total > records.length && <Note tip="Type more of the name to narrow the list.">{`${records.length} of ${total} shown`}</Note>}
      {seen !== null && <Preview key={keyOf(seen)} record={seen} />}
    </Dialog>
  );
}

/** One record's values at a temperature, before it is added. */
function Preview({ record }: { record: LibraryRecord }) {
  const units = useStore((s) => s.units);
  const [text, setText] = useState("300");
  const [values, setValues] = useState<Readonly<Record<string, number | null>> | null>(null);
  const [error, setError] = useState("");
  const kelvin = Number(text);
  const valid = text.trim() !== "" && Number.isFinite(kelvin) && kelvin > 0;
  useEffect(() => {
    if (!valid) return;
    let live = true;
    const timer = window.setTimeout(() => {
      void callMaterial("material.library_info", { provider: record.provider, fluid: record.fluid, T_ref: kelvin })
        .then((answer) => {
          if (!live) return;
          setValues((answer as { values_at_ref?: Record<string, number | null> }).values_at_ref ?? {});
          setError("");
        })
        .catch((err: unknown) => {
          if (!live) return;
          setValues(null);
          setError(refusal(err));
        });
    }, 200);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [record, kelvin, valid]);
  const outside = valid && ((record.T_min !== null && kelvin < record.T_min) || (record.T_max !== null && kelvin > record.T_max));
  return (
    <div className="guided-readout mt-2" data-ws="material-preview">
      <div className="flex items-center gap-2">
        <strong className="min-w-0 flex-1 truncate">{record.name}</strong>
        <label className="flex items-center gap-1.5">
          <span className="muted">At</span>
          <input className="field" style={{ width: 72 }} inputMode="decimal" aria-label="Preview temperature in kelvin" aria-invalid={!valid} value={text} onChange={(e) => setText(e.target.value)} />
          <span className="muted">K</span>
        </label>
      </div>
      {values !== null &&
        PREVIEW.filter(([name]) => name in values || record.kind === "fluid").map(([name, dimension]) => {
          const value = values[name];
          return (
            <div key={name} className="flex justify-between gap-2">
              <span className="muted">{PROPERTY_LABELS[name]}</span>
              <span>{typeof value === "number" ? `${formatNumber(value, 4)} ${prettyUnit(units?.dimensions[dimension]?.si_unit ?? "")}` : "no value"}</span>
            </div>
          );
        })}
      {outside && <Note tip={`Its values are meant for ${record.T_min ?? 0} K to ${record.T_max ?? "any"} K.`}>Outside its temperature range</Note>}
      {error !== "" && (
        <span role="alert" style={{ color: "var(--danger)" }}>
          {error}
        </span>
      )}
    </div>
  );
}
