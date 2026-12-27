/**
 * "New material…": a name, what it is, and the numbers of its data sheet. One `material.create`; anything finer
 * (a law, a table, a fit to measured points) is in the material's editor afterwards.
 */
import { useEffect, useState, type FormEvent } from "react";
import { Dialog } from "../components/Dialog";
import { Note } from "../components/Note";
import { Button, Segmented } from "../components/ui";
import { useStore } from "../state/store";
import { prettyUnit } from "../util/units";
import { callMaterial, refusal, type AddedMaterial } from "./materialApi";
import { ASKS, STAND_IN, createCall, nodeNameOf, type NewKind } from "./newMaterialModel";

const KINDS: { value: NewKind; label: string }[] = [
  { value: "liquid", label: "Liquid" },
  { value: "gas", label: "Gas" },
  { value: "solid", label: "Solid" },
];

export default function NewMaterial({ open, onClose, onMade }: { open: boolean; onClose(): void; onMade(material: AddedMaterial): void }) {
  const units = useStore((s) => s.units);
  const system = useStore((s) => s.project?.display_units ?? "si");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<NewKind>("liquid");
  const [texts, setTexts] = useState<Readonly<Record<string, string>>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setName("");
    setTexts({});
    setError("");
  }, [open]);
  const unitOf = (dimension: string) => units?.dimensions[dimension]?.display[system] ?? units?.dimensions[dimension]?.si_unit ?? "";

  const make = async (event?: FormEvent) => {
    event?.preventDefault();
    if (busy) return;
    if (nodeNameOf(name) === "") return setError("Give it a name.");
    setBusy(true);
    try {
      const call = createCall(kind, name, texts, unitOf);
      const made = (await callMaterial("material.create", call)) as { name: string };
      onMade({ name: made.name, kind: String(call.kind) });
    } catch (err) {
      setError(refusal(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      title="New material"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => void make()} disabled={busy} data-ws="new-material-create">
            Create
          </Button>
        </>
      }
    >
      <form className="space-y-2" onSubmit={(e) => void make(e)} data-ws="new-material">
        <input className="field" placeholder="Name" aria-label="Name" autoComplete="off" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <Segmented label="What it is" value={kind} onChange={setKind} options={KINDS} />
        {ASKS[kind].map((asked) => (
          <label key={asked.name} className="flex items-center gap-2 text-[12.5px]">
            <span className="min-w-0 flex-1">{asked.label}</span>
            <input
              className="field mono"
              style={{ width: 130 }}
              autoComplete="off"
              spellCheck={false}
              placeholder={`as ${STAND_IN[kind]}`}
              value={texts[asked.name] ?? ""}
              onChange={(e) => setTexts((t) => ({ ...t, [asked.name]: e.target.value }))}
            />
            <span className="muted text-[11.5px]" style={{ width: 70 }}>
              {prettyUnit(unitOf(asked.dimension))}
            </span>
          </label>
        ))}
        <Note tip="Open the material's properties afterwards to choose a law, enter a table, or fit measured points.">Add measured data later</Note>
        {error !== "" && (
          <div role="alert" className="text-[12px]" style={{ color: "var(--danger)" }}>
            {error}
          </div>
        )}
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}
