/**
 * A boundary's other values, under its row: what the Guided card keeps out of sight until "More" is pressed.
 *
 * The row shows the kind's lead value; this shows the rest of what the kind uses now (a wall's motion,
 * roughness and heat, an inlet's direction, profile, swirl and turbulence, what an outlet takes), without what
 * the run's physics makes meaningless. The fields are the Details pane's own (`SchemaFields`), so a value reads
 * and refuses the same in both modes. With several rows chosen an edit goes to all of them.
 */
import { useMemo, useState } from "react";
import type { ConditionKind, NodeSummary } from "../../api/types";
import { CopyToSelect } from "../../panels/BoundaryBulk";
import { moreRowFields, optionWords, setCall } from "../../panels/boundaryTogether";
import type { PhysicsContext } from "../../panels/conditions";
// The `.tsx` is required: `SchemaFields` would case-match `schemaFields.ts` on Windows and macOS.
import SchemaFields from "../../panels/SchemaFields.tsx";
import { useStore } from "../../state/store";
import { messageOf } from "../commands";
import { ErrorLine } from "../controls";

export default function BoundaryMore({ node, kind, inRow, physics, targets }: { node: NodeSummary; kind: ConditionKind; inRow: readonly string[]; physics: PhysicsContext; targets: readonly string[] }) {
  const tree = useStore((s) => s.tree);
  const fields = useMemo(() => moreRowFields(kind, node, inRow, physics), [kind, node, inRow, physics]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [copyError, setCopyError] = useState("");
  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    const call = setCall(targets, name, value);
    try {
      await useStore.getState().execute(call.command, call.params, { silent: true });
      await useStore.getState().refresh();
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  return (
    <div className="guided-more-fields" data-ws="guided-boundary-more-fields">
      {Object.keys(fields).length > 0 && (
        <SchemaFields
          properties={fields}
          values={node.params}
          displays={node.displays}
          onCommit={commit}
          onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))}
          nodes={tree}
          errors={errors}
          optionLabel={optionWords}
        />
      )}
      <CopyToSelect node={node} onError={setCopyError} />
      <ErrorLine text={copyError} />
    </div>
  );
}
