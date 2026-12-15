/**
 * Boundaries changed together (ADR-0022 addendum 2026-12-15): the Details pane's fields for several chosen
 * boundaries of one kind, and the "Copy to…" list a single boundary's page and the Guided card share.
 *
 * A value the boundaries disagree on shows an empty field marked "mixed"; typing one gives it to all of them
 * in one undo step (`boundary.set_many`). The rules are `boundaryTogether.ts`.
 */
import { useMemo, useState } from "react";
import type { NodeSummary } from "../api/types";
import { Note } from "../components/Note";
import { KIND_WORDS, readSetupContext } from "../setup/basicSets";
import { useStore } from "../state/store";
import { boundaryNodes, copyCall, copyChoices, optionWords, setCall, sharedFields, sharedValues } from "./boundaryTogether";
// The `.tsx` is required: `./SchemaFields` would case-match `schemaFields.ts` on Windows and macOS.
import SchemaFields from "./SchemaFields.tsx";

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** The list that copies a boundary's kind and values to another, or to every other one of its kind. */
export function CopyToSelect({ node, disabled = false, onError }: { node: NodeSummary; disabled?: boolean; onError?: (message: string) => void }) {
  const tree = useStore((s) => s.tree);
  const word = KIND_WORDS[String(node.params.kind ?? "")] ?? "boundary";
  const choices = useMemo(() => copyChoices(node, boundaryNodes(tree), word), [node, tree, word]);
  const [busy, setBusy] = useState(false);
  if (choices.length === 0) return null;
  const copy = async (index: number) => {
    const choice = choices[index];
    if (choice === undefined || busy) return;
    setBusy(true);
    onError?.("");
    const s = useStore.getState();
    const call = copyCall(node.id, choice.to);
    try {
      await s.execute(call.command, call.params, { silent: onError !== undefined });
      await s.refresh();
      s.pushToast("ok", `${node.name} copied to ${choice.to.length === 1 ? choice.label : `${choice.to.length} boundaries`}`);
    } catch (err) {
      onError?.(messageOf(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <select
      className="field"
      aria-label={`Copy the values of ${node.name} to another boundary`}
      title="Gives another boundary this one's kind and values. Its faces, partner and mesh sizes stay its own."
      value=""
      disabled={disabled || busy}
      onChange={(e) => void copy(Number(e.target.value))}
      data-ws="boundary-copy-to"
    >
      <option value="" disabled>
        Copy to…
      </option>
      {choices.map((choice, index) => (
        <option key={`${choice.label}:${index}`} value={index}>
          {choice.label}
        </option>
      ))}
    </select>
  );
}

/** The Details pane's fields for several chosen boundaries. */
export default function BoundaryBulk({ ids }: { ids: readonly string[] }) {
  const tree = useStore((s) => s.tree);
  const kinds = useStore((s) => s.conditionKinds);
  const physics = useMemo(() => readSetupContext(tree), [tree]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const nodes = useMemo(() => {
    const wanted = new Set(ids);
    return boundaryNodes(tree).filter((node) => wanted.has(node.id));
  }, [ids, tree]);
  const kindId = nodes[0]?.params.kind;
  const one = nodes.every((node) => node.params.kind === kindId);
  const kind = one ? kinds.find((k) => k.id === kindId) : undefined;
  const fields = useMemo(() => (kind === undefined ? {} : sharedFields(kind, nodes, physics)), [kind, nodes, physics]);
  const shared = useMemo(() => sharedValues(nodes, Object.keys(fields)), [nodes, fields]);
  // A choice they differ in shows "mixed" as its value, so every one of its options can still be chosen.
  const values = useMemo(() => {
    const out = { ...shared.values };
    for (const name of shared.mixed) if (fields[name]?.enum !== undefined) out[name] = "mixed";
    return out;
  }, [shared, fields]);
  if (nodes.length < 2) return null;
  if (!one) {
    return (
      <Note tip="Choose boundaries of one kind to edit their values together, or open one and use its Copy to list." data-ws="many-boundary-kinds">
        Different kinds of boundary
      </Note>
    );
  }
  const commit = async (name: string, value: unknown) => {
    const call = setCall(nodes.map((node) => node.id), name, value);
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      await useStore.getState().execute(call.command, call.params, { silent: true });
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  if (Object.keys(fields).length === 0) return null;
  return (
    <div className="mt-2" data-ws="many-boundary">
      <SchemaFields
        key={nodes.map((node) => node.id).join(",")}
        properties={fields}
        values={values}
        displays={shared.displays}
        onCommit={commit}
        onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))}
        nodes={tree}
        errors={errors}
        optionLabel={optionWords}
        labelAction={(name) => (shared.mixed.has(name) ? <span className="muted text-[11px]">mixed</span> : null)}
      />
    </div>
  );
}
