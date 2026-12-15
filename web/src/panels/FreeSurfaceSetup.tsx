/**
 * Two fluids with a free surface: the second fluid, the surface tension and what is filled at the start, with the
 * contact angle and gravity under More. One block for the Guided Fluid card and the Solve settings' Model section.
 *
 * The values are the region's own parameters (the region's page shows the same fields), so the block is
 * `SchemaFields` over them; the choice itself is `fluids.free_surface`, which also picks the engine and a transient
 * run. While the block is on screen the filled shape is outlined in the view (`FillOutline`), from `fluids.status`.
 */
import { useEffect, useMemo, useState } from "react";
import type { NodeSummary, PropertySchema } from "../api/types";
import { isQuantity } from "../api/types";
import { Note } from "../components/Note";
import { Button } from "../components/ui";
import { NO_OUTLINES, useRefineOverlay } from "../state/refineOverlay";
import { findNode, useStore } from "../state/store";
import SchemaFields from "./SchemaFields.tsx";
import { findSolverSettings } from "./runPanelModel";
import { NO_STATUS, fillFields, fillOptionLabel, pairLine, pairTip, readStatus, type FreeSurfaceStatus } from "./freeSurfaceModel";

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** The two fluids as the next run takes them, asked again when the tree changes. */
function useFreeSurface(): FreeSurfaceStatus {
  const tree = useStore((s) => s.tree);
  const connected = useStore((s) => s.connected);
  const execute = useStore((s) => s.execute);
  const [status, setStatus] = useState<FreeSurfaceStatus>(NO_STATUS);
  useEffect(() => {
    if (!connected) return;
    let live = true;
    void execute("fluids.status", {}, { silent: true })
      .then((reply) => live && setStatus(readStatus(reply)))
      .catch(() => live && setStatus(NO_STATUS));
    return () => {
      live = false;
    };
  }, [tree, connected, execute]);
  return status;
}

/** Outlines what is filled at the start while it is mounted, and says which fluid is under which, or what is missing. */
export function FillOutline() {
  const status = useFreeSurface();
  useEffect(() => {
    useRefineOverlay.setState({ fill: status.outline.length === 0 ? NO_OUTLINES : status.outline });
  }, [status]);
  useEffect(
    () => () => {
      useRefineOverlay.setState({ fill: NO_OUTLINES });
    },
    [],
  );
  if (status.problem !== "")
    return (
      <p role="alert" className="guided-error" data-ws="free-surface-problem">
        {status.problem}
      </p>
    );
  const line = pairLine(status);
  return line === "" ? null : (
    <Note tip={pairTip(status)} data-ws="free-surface-pair">
      {line}
    </Note>
  );
}

/** Some of a node's parameters as fields, each committed with `parameter.set`. */
function NodeFields({ node, names, disabled, unitSystem, displays }: { node: NodeSummary; names: readonly string[]; disabled: boolean; unitSystem?: string; displays?: Record<string, string> }) {
  const schema = useStore((s) => s.nodeTypes[node.type]);
  const tree = useStore((s) => s.tree);
  const execute = useStore((s) => s.execute);
  const refresh = useStore((s) => s.refresh);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const fields = useMemo(
    () => Object.fromEntries(names.flatMap((name): [string, PropertySchema][] => (schema?.properties[name] !== undefined ? [[name, schema.properties[name]]] : []))),
    [names, schema],
  );
  const commit = async (name: string, value: unknown) => {
    setErrors((e) => ({ ...e, [name]: "" }));
    try {
      await execute("parameter.set", { node: node.id, name, value }, { silent: true });
      await refresh();
    } catch (err) {
      setErrors((e) => ({ ...e, [name]: messageOf(err) }));
      throw err;
    }
  };
  return (
    <SchemaFields
      properties={fields}
      values={node.params}
      displays={displays ?? node.displays}
      nodes={tree}
      onCommit={commit}
      onEdit={(name) => setErrors((e) => ({ ...e, [name]: "" }))}
      disabled={disabled}
      errors={errors}
      optionLabel={fillOptionLabel}
      unitSystem={unitSystem}
    />
  );
}

/** The stored angle as degrees, to the digits a person types (the server's own text is in radians). */
function angleDisplays(node: NodeSummary): Record<string, string> {
  const held = node.params.contact_angle;
  const radians = isQuantity(held) ? held.value : null;
  return radians === null ? {} : { contact_angle: `${Number(((radians * 180) / Math.PI).toPrecision(6))} deg` };
}

const MORE_REGION: readonly string[] = ["fill_with", "contact_angle"];
const MORE_SETTINGS: readonly string[] = ["gravity", "max_surface_courant"];

/** The block itself; `region` is the fluid region's id. */
export default function FreeSurfaceSetup({ region, disabled = false }: { region: string; disabled?: boolean }) {
  const node = useStore((s) => findNode(s.tree, region));
  const settings = useStore((s) => findSolverSettings(s.tree));
  const [more, setMore] = useState(false);
  const fill = String(node?.params.fill ?? "level");
  const names = useMemo(() => ["second_material", "surface_tension", "fill", ...fillFields(fill)], [fill]);
  if (node === null) return null;
  return (
    <div className="guided-options" data-ws="free-surface-setup">
      <NodeFields node={node} names={names} disabled={disabled} />
      <FillOutline />
      <Button aria-expanded={more} className="self-start" onClick={() => setMore(!more)} data-ws="free-surface-more">
        {more ? "Less" : "More"}
      </Button>
      {more && (
        <>
          {/* An angle is read in degrees, whatever the project's units. */}
          <NodeFields node={node} names={MORE_REGION} disabled={disabled} unitSystem="mm" displays={angleDisplays(node)} />
          {settings !== null && <NodeFields node={settings} names={MORE_SETTINGS} disabled={disabled} />}
        </>
      )}
    </div>
  );
}

/** The only fluid region's id, or null: a free surface is solved in one region. */
export function onlyFluidRegion(tree: NodeSummary | null): string | null {
  const regions = tree?.children?.find((c) => c.path === "/regions")?.children ?? [];
  const fluids = regions.filter((r) => r.type === "region" && r.params.kind !== "solid");
  return fluids.length === 1 ? fluids[0]!.id : null;
}
