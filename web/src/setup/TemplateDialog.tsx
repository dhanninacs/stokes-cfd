/**
 * The set-up template dialog: choose a kind of case, read what it would set and why, change what does not fit, fill
 * in what only you know, and apply it as one undo step.
 *
 * The plan is the server's (`template.preview`); this shows every entry of it and sends the edited plan back
 * (`template.apply`). The faces of a boundary are the ones the plan found, or the ones picked in the view: the
 * dialog sits beside the view and does not cover it, so picking works while it is open.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Trash2, X } from "lucide-react";
import { Button, IconButton } from "../components/ui";
import { openDialog } from "../panels/explore/dialogHost";
import { describeError } from "../panels/explore/commands";
import { SelectInput } from "../panels/explore/formKit";
import { findNode, useStore } from "../state/store";
import { prettyUnit } from "../util/units";
import { editPlan, pickedFaces, planMissing, readPlan, readTemplates, shownValue, typedValue, usePending, type Entry, type Plan, type TemplateInfo, type Value } from "./templateModel";
import "./template.css";

let openNow: (() => void) | null = null;

/** Open it, at `template` when one was chosen before (the New project dialog). A second press brings back the first. */
export function openTemplateDialog(template = ""): void {
  openNow?.();
  openNow = openDialog((close) => (
    <TemplateDialog
      first={template}
      onClose={() => {
        openNow = null;
        close();
      }}
    />
  ));
}

function TemplateDialog({ first, onClose }: { first: string; onClose: () => void }) {
  const execute = useStore((s) => s.execute);
  const project = useStore((s) => s.project?.path ?? null);
  const picked = useStore((s) => s.picked);
  const tree = useStore((s) => s.tree);
  const [templates, setTemplates] = useState<TemplateInfo[]>([]);
  const [chosen, setChosen] = useState(first);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const list = useCallback(async () => {
    try {
      setTemplates(readTemplates(await execute("template.list", {}, { silent: true })));
    } catch (err) {
      setError(describeError(err));
    }
  }, [execute]);
  useEffect(() => void list(), [list]);

  // The plan belongs to one project: another one opening closes it.
  const [home] = useState(project);
  useEffect(() => {
    if (project !== home) onClose();
  }, [project, home, onClose]);

  const preview = useCallback(
    async (id: string, bodies: Record<string, string> = {}) => {
      setChosen(id);
      setError("");
      if (id === "") {
        setPlan(null);
        return;
      }
      try {
        setPlan(readPlan(await execute("template.preview", { template: id, ...bodies }, { silent: true })));
      } catch (err) {
        setPlan(null);
        setError(describeError(err));
      }
    },
    [execute],
  );
  useEffect(() => {
    if (first !== "") void preview(first);
  }, [first, preview]);

  const left = useMemo(() => (plan === null ? [] : planMissing(plan)), [plan]);
  const info = templates.find((t) => t.id === chosen);

  const apply = async () => {
    if (plan === null || busy || left.length > 0) return;
    setBusy(true);
    setError("");
    try {
      await execute("template.apply", { plan: plan.raw }, { silent: true });
      usePending.setState({ project: "", template: "" });
      await useStore.getState().refresh();
      useStore.getState().pushToast("ok", `${plan.label} is set up. Undo takes it back in one step.`);
      onClose();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };
  const forget = async () => {
    try {
      await execute("template.remove", { template: chosen }, { silent: true });
      await preview("");
      await list();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const faces = pickedFaces(picked.faces);
  const change = (edit: Parameters<typeof editPlan>[1]) => setPlan((p) => (p === null ? p : editPlan(p, edit)));
  return createPortal(
    <section className="dialog glass template-dialog" role="dialog" aria-label="Set-up template" data-ws="template-dialog">
      <header className="template-head">
        <h2 className="text-[15px] font-semibold">Set-up template</h2>
        <IconButton label="Close without applying" onClick={onClose}>
          <X size={15} />
        </IconButton>
      </header>
      <div className="template-body">
        <label className="guided-field" title={info?.summary}>
          <span>Kind of case</span>
          <SelectInput id="template-choice" label="Kind of case" value={chosen} onChange={(id) => void preview(id)}>
            <option value="">Choose…</option>
            {templates.map((t) => (
              <option key={t.id} value={t.id}>
                {t.own ? `${t.label} (yours)` : t.label}
              </option>
            ))}
          </SelectInput>
          {info?.own === true && (
            <IconButton label="Delete this template of yours" onClick={() => void forget()}>
              <Trash2 size={13} />
            </IconButton>
          )}
        </label>
        {info !== undefined && <p className="muted text-[12px] leading-snug">{info.summary}</p>}
        {plan !== null && (
          <>
            <Group title="Bodies">
              {plan.bodies.map((b) => (
                <label key={b.role} className="guided-field">
                  <span>{b.role === "fluid" ? "Fluid fills" : "Solid is"}</span>
                  <SelectInput id={`template-${b.role}`} label={b.role} value={b.id} onChange={(id) => void preview(chosen, { ...Object.fromEntries(plan.bodies.filter((o) => o.id !== "").map((o) => [o.role, o.id])), [b.role]: id })}>
                    <option value="">Choose…</option>
                    {plan.choices.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </SelectInput>
                </label>
              ))}
              {plan.materials.map((m) => (
                <MaterialRow key={m.body} body={m.body} name={m.name} template={m.template} onChange={(template) => change({ material: m.body, template })} />
              ))}
            </Group>
            <Group title="Models">
              {plan.settings.map((s) => (
                <ValueRow key={s.name} value={s} onChange={(v) => change({ list: "settings", name: s.name, value: v })} />
              ))}
            </Group>
            {plan.boundaries.map((b, at) => (
              <Group key={b.role} title={b.name} aside={b.kind.replace(/_/g, " ")} include={b.include} onInclude={(include) => change({ boundary: at, include })}>
                {b.include && (
                  <>
                    <div className="template-faces" title={b.why}>
                      <span className={b.count === 0 ? "task-warning-text" : "muted"}>{b.count === 0 ? b.why : `${b.count === 1 ? "1 face" : `${b.count} faces`}: ${b.why}`}</span>
                      <Button className="ws-small" disabled={faces.length === 0} title={faces.length === 0 ? "Pick faces in the view first" : "Take the faces picked in the view"} onClick={() => change({ boundary: at, faces })} data-ws={`template-pick-${b.role}`}>
                        Use picked
                      </Button>
                    </div>
                    {b.faces.length > 0 && b.count > 0 && findNode(tree, b.faces[0]!.part) === null && <p className="task-warning-text">Its body has gone.</p>}
                    {b.values.map((v) => (
                      <ValueRow key={v.name} value={v} onChange={(value) => change({ boundary: at, name: v.name, value })} />
                    ))}
                  </>
                )}
              </Group>
            ))}
            <Group title="Mesh">
              {plan.mesh.map((m) => (
                <ValueRow key={m.name} value={m} onChange={(v) => change({ list: "mesh", name: m.name, value: v })} />
              ))}
            </Group>
            <Group title="Monitors">
              {plan.monitors.map((m, at) => (
                <label key={m.name} className="template-check" title={m.why}>
                  <input type="checkbox" checked={m.include} onChange={(e) => change({ monitor: at, include: e.target.checked })} />
                  <span>{m.name.replace(/_/g, " ")}</span>
                  <span className="muted">{m.why}</span>
                </label>
              ))}
            </Group>
          </>
        )}
      </div>
      <footer className="template-foot">
        <span className="task-warning-text" role={error ? "alert" : undefined} data-ws="template-missing">
          {error || left[0] || ""}
        </span>
        <Button variant="primary" disabled={plan === null || busy || left.length > 0} title={left.length > 0 ? left.join("\n") : "Make all of this, as one undo step"} onClick={() => void apply()} data-ws="template-apply">
          Apply
        </Button>
      </footer>
    </section>,
    document.body,
  );
}

function Group({ title, aside, include, onInclude, children }: { title: string; aside?: string; include?: boolean; onInclude?: (include: boolean) => void; children: React.ReactNode }) {
  return (
    <section className="template-group" aria-label={title}>
      <h3 className="guided-block-title">
        {onInclude !== undefined && <input type="checkbox" aria-label={`Include ${title}`} checked={include === true} onChange={(e) => onInclude(e.target.checked)} />}
        {title}
        {aside !== undefined && <span className="muted">{aside}</span>}
      </h3>
      {children}
    </section>
  );
}

/** One value with its unit and why it is what it is; an empty required one is marked. */
function ValueRow({ value, onChange }: { value: Value; onChange: (value: Entry) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const unit = prettyUnit(value.unit);
  const id = `template-value-${value.name}`;
  if (typeof value.value === "boolean")
    return (
      <label className="template-check" title={value.why}>
        <input type="checkbox" checked={value.value} onChange={(e) => onChange(e.target.checked)} />
        <span>{value.label}</span>
        <span className="muted">{value.why}</span>
      </label>
    );
  return (
    <label className="guided-field" title={value.why}>
      <span>{value.label}</span>
      {value.choices.length > 0 ? (
        <SelectInput id={id} label={value.label} value={shownValue(value.value)} onChange={onChange}>
          {value.choices.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </SelectInput>
      ) : (
        <span className="xf-unit">
          <input
            id={id}
            className={`field ${value.required && shownValue(value.value) === "" ? "error" : ""}`}
            spellCheck={false}
            autoComplete="off"
            placeholder={value.required ? "needed" : ""}
            value={draft ?? shownValue(value.value)}
            onChange={(e) => {
              setDraft(e.target.value);
              onChange(typedValue(e.target.value, value));
            }}
            onBlur={() => setDraft(null)}
            data-ws={`template-value-${value.name}`}
          />
          {unit !== "" && <span className="xf-unit-chip muted">{unit}</span>}
        </span>
      )}
      {value.why !== "" && <small className="muted">{value.why}</small>}
    </label>
  );
}

const NEW_MATERIALS: Readonly<Record<string, readonly (readonly [string, string])[]>> = {
  fluid: [
    ["gas", "Air (new)"],
    ["liquid", "Water (new)"],
  ],
  solid: [["solid", "Aluminium (new)"]],
};

function MaterialRow({ body, name, template, onChange }: { body: string; name: string; template: string; onChange: (template: string) => void }) {
  return (
    <label className="guided-field" title={template === "" ? "The body has this material already" : "Made from the built-in library; change it afterwards like any other"}>
      <span>{body === "fluid" ? "Fluid" : "Material"}</span>
      {template === "" ? (
        <span>{name}</span>
      ) : (
        <SelectInput id={`template-material-${body}`} label={`Material of the ${body}`} value={template} onChange={onChange}>
          {(NEW_MATERIALS[body] ?? []).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </SelectInput>
      )}
    </label>
  );
}
