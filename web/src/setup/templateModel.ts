/**
 * The set-up template dialog's data: `template.list` and `template.preview` read into what is drawn, and the edits
 * made to the plan. The plan itself (`raw`) is the server's JSON and goes back whole; an edit makes a new one.
 * Pure but for `usePending`, which remembers the template chosen when a project was made until it has a body.
 */
import { create } from "zustand";

export interface TemplateInfo {
  id: string;
  label: string;
  summary: string;
  own: boolean;
}

/** What a value is or was typed as: quantity text, a number, a switch, a vector, or null while it is missing. */
export type Entry = string | number | boolean | number[] | null;

export interface Value {
  name: string;
  label: string;
  /** SI, as the server spells it. */
  unit: string;
  value: Entry;
  required: boolean;
  choices: { id: string; label: string }[];
  why: string;
}

export interface FaceMember {
  part: string;
  faces: number[];
}

export interface PlanBoundary {
  name: string;
  role: string;
  kind: string;
  include: boolean;
  faces: FaceMember[];
  count: number;
  why: string;
  values: Value[];
}

export interface Plan {
  label: string;
  bodies: { role: string; id: string }[];
  choices: { id: string; name: string }[];
  materials: { body: string; name: string; template: string }[];
  settings: Value[];
  boundaries: PlanBoundary[];
  mesh: Value[];
  monitors: { name: string; include: boolean; why: string }[];
  /** The server's plan with the edits in it: what `template.apply` takes. */
  raw: Record<string, unknown>;
}

type Json = Record<string, unknown>;

function isRecord(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const records = (value: unknown): Json[] => (Array.isArray(value) ? value.filter(isRecord) : []);

export function readTemplates(reply: unknown): TemplateInfo[] {
  if (!isRecord(reply)) return [];
  return records(reply.templates).flatMap((t) => (text(t.id) !== "" ? [{ id: text(t.id), label: text(t.label), summary: text(t.summary), own: t.own === true }] : []));
}

function entryOf(value: unknown): Entry {
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return value;
  if (Array.isArray(value) && value.every((v) => typeof v === "number")) return value;
  return null;
}

function valueOf(v: Json): Value {
  return {
    name: text(v.name),
    label: text(v.label) || text(v.name),
    unit: text(v.unit),
    value: entryOf(v.value),
    required: v.required === true,
    choices: records(v.choices).map((c) => ({ id: text(c.id), label: text(c.label) })),
    why: text(v.why),
  };
}

function facesOf(value: unknown): FaceMember[] {
  return records(value).map((m) => ({ part: text(m.part), faces: Array.isArray(m.faces) ? m.faces.filter((f): f is number => typeof f === "number") : [] }));
}

export function readPlan(raw: unknown): Plan | null {
  if (!isRecord(raw) || !isRecord(raw.bodies)) return null;
  return {
    label: text(raw.label),
    bodies: Object.entries(raw.bodies).map(([role, id]) => ({ role, id: text(id) })),
    choices: records(raw.choices).map((c) => ({ id: text(c.id), name: text(c.name) })),
    materials: records(raw.materials).map((m) => ({ body: text(m.body), name: text(m.name), template: text(m.template) })),
    settings: records(raw.settings).map(valueOf),
    boundaries: records(raw.boundaries).map((b) => {
      const faces = facesOf(b.faces);
      return {
        name: text(b.name),
        role: text(b.role),
        kind: text(b.kind),
        include: b.include !== false,
        faces,
        count: faces.reduce((sum, m) => sum + m.faces.length, 0),
        why: text(b.why),
        values: records(b.values).map(valueOf),
      };
    }),
    mesh: records(raw.mesh).map(valueOf),
    monitors: records(raw.monitors).map((m) => ({ name: text(m.name), include: m.include !== false, why: text(m.why) })),
    raw,
  };
}

export type PlanEdit =
  | { list: "settings" | "mesh"; name: string; value: Entry }
  | { boundary: number; include: boolean }
  | { boundary: number; faces: FaceMember[] }
  | { boundary: number; name: string; value: Entry }
  | { monitor: number; include: boolean }
  | { material: string; template: string };

const MATERIAL_NAMES: Readonly<Record<string, string>> = { gas: "air", liquid: "water", solid: "aluminium" };

const withValue = (items: unknown, name: string, value: Entry): Json[] => records(items).map((v) => (v.name === name ? { ...v, value } : v));
const at = (items: unknown, index: number, change: (item: Json) => Json): Json[] => records(items).map((item, i) => (i === index ? change(item) : item));

/** The plan with one edit made. */
export function editPlan(plan: Plan, edit: PlanEdit): Plan {
  const raw = { ...plan.raw };
  if ("list" in edit) raw[edit.list] = withValue(raw[edit.list], edit.name, edit.value);
  else if ("monitor" in edit) raw.monitors = at(raw.monitors, edit.monitor, (m) => ({ ...m, include: edit.include }));
  else if ("material" in edit) raw.materials = records(raw.materials).map((m) => (m.body === edit.material ? { ...m, template: edit.template, name: MATERIAL_NAMES[edit.template] ?? m.name } : m));
  else
    raw.boundaries = at(raw.boundaries, edit.boundary, (b) => {
      if ("include" in edit) return { ...b, include: edit.include };
      if ("faces" in edit) return { ...b, faces: edit.faces, count: edit.faces.reduce((n, m) => n + m.faces.length, 0), why: "picked in the view" };
      return { ...b, values: withValue(b.values, edit.name, edit.value) };
    });
  return readPlan(raw) ?? plan;
}

/** What still has to be given, in words: the server's own rule, asked again after every edit. */
export function planMissing(plan: Plan): string[] {
  const out: string[] = [];
  for (const body of plan.bodies) if (body.id === "") out.push(body.role === "fluid" ? "Choose the body the fluid fills" : "Choose the solid body");
  for (const b of plan.boundaries) {
    if (!b.include) continue;
    if (b.count === 0) out.push(`Pick the faces of ${b.name}`);
    for (const v of b.values) if (v.required && (v.value === null || v.value === "")) out.push(`Give ${b.name} its ${v.label.toLowerCase()}`);
  }
  return out;
}

/** The faces picked in the view as a boundary's members. */
export function pickedFaces(faces: Readonly<Record<string, readonly number[]>>): FaceMember[] {
  return Object.entries(faces).flatMap(([part, ids]) => (ids.length > 0 ? [{ part, faces: [...ids].sort((a, b) => a - b) }] : []));
}

export function shownValue(value: Entry): string {
  if (value === null) return "";
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** What was typed, as the plan holds it: a vector where one was, a number in SI, else text the server reads. */
export function typedValue(typed: string, was: Value): Entry {
  const trimmed = typed.trim();
  if (trimmed === "") return null;
  if (Array.isArray(was.value) || /^[^,]+,[^,]+,[^,]+$/.test(trimmed)) {
    const parts = trimmed.split(",").map(Number);
    if (parts.length === 3 && parts.every(Number.isFinite)) return parts;
    return trimmed;
  }
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : trimmed;
}

/** The template chosen in the New project dialog, kept until that project has a body to set up. */
export const usePending = create<{ project: string; template: string }>(() => ({ project: "", template: "" }));
