/**
 * The material panels' calls, each one API command run silently: the caller shows a refusal beside what
 * caused it. A mutation reaches the tree through the node events, as every other edit does.
 */
import { StokesApiError } from "../api/client";
import type { NodeSummary } from "../api/types";
import { host } from "../app/host";
import { useStore } from "../state/store";
import type { Evaluated, MaterialFinding, MaterialMethod, Sweep } from "./materialEditorModel";

/** The sentence of a refusal. */
export function refusal(err: unknown): string {
  return err instanceof StokesApiError || err instanceof Error ? err.message : String(err);
}

export function callMaterial(method: string, params: Record<string, unknown> = {}): Promise<unknown> {
  return useStore.getState().execute(method, params, { silent: true });
}

const METHODS = new Map<string, Promise<MaterialMethod[]>>();

/** The method catalogue of a material kind: it does not change while the app runs, so it is asked for once. */
export function methodsFor(kind: string): Promise<MaterialMethod[]> {
  const held = METHODS.get(kind);
  if (held !== undefined) return held;
  const asked = callMaterial("material.methods", { kind }) as Promise<MaterialMethod[]>;
  METHODS.set(kind, asked);
  asked.catch(() => METHODS.delete(kind));
  return asked;
}

export async function findingsOf(material: string): Promise<MaterialFinding[]> {
  return ((await callMaterial("material.check", { material })) as { findings: MaterialFinding[] }).findings;
}

/** The values of one property to plot; a library material's temperature plot has its provider's too. */
export async function curveOf(material: string, property: string, sweep: Sweep, withLibrary: boolean): Promise<Evaluated> {
  const params = { material, properties: [property], sweep, count: 61 };
  if (withLibrary && sweep === "temperature") {
    // A provider that cannot answer (not installed here) must not cost the plot its line.
    const both = await callMaterial("material.evaluate", { ...params, source: "both" }).catch(() => null);
    if (both !== null) return both as Evaluated;
  }
  return (await callMaterial("material.evaluate", params)) as Evaluated;
}

/** The material a property node belongs to, or the material itself. */
export function materialNodeOf(tree: NodeSummary | null, node: NodeSummary): NodeSummary | null {
  if (node.type === "material") return node;
  const physics = tree?.children?.find((c) => c.path === "/physics");
  const materials = physics?.children?.find((c) => c.path === "/physics/materials");
  return materials?.children?.find((m) => m.children?.some((c) => c.id === node.id)) ?? null;
}

const JSON_FILTER = "Stokes material (*.json)";

/** Save a material to a file: the desktop's save dialog, or a browser download. The name, or "" when cancelled. */
export async function exportMaterial(material: string): Promise<string> {
  const { file_name: name, record } = (await callMaterial("material.export", { material })) as { file_name: string; record: unknown };
  const text = `${JSON.stringify(record, null, 2)}\n`;
  if (host.canSaveFiles) {
    const path = await host.pickSaveFile("Export the material", name, JSON_FILTER);
    if (!path) return "";
    if (!(await host.writeTextFile(path, text))) throw new Error("The file could not be written.");
    return name;
  }
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return name;
}

/** The desktop's file picker, when it has one that can read: the text, or null when nothing was chosen. */
export async function pickMaterialText(): Promise<string | null> {
  const path = await host.pickFile("Import a material", "", JSON_FILTER);
  if (!path) return null;
  const text = await host.readTextFile(path);
  if (text === null) throw new Error("The file could not be read as text.");
  return text;
}

/** Whether `pickMaterialText` can be used; a browser uses a file input instead. */
export function canPickMaterial(): boolean {
  return host.canPickFiles && host.canSaveFiles;
}

/** The server's own limit on a material file. */
const MAX_FILE = 1024 * 1024;

export interface AddedMaterial {
  name: string;
  kind: string;
}

/** Add the material of a file's text to the project; the server checks every value in it. */
export async function importMaterialText(text: string): Promise<AddedMaterial> {
  if (text.length > MAX_FILE) throw new Error("The file is larger than a material file can be.");
  let record: unknown;
  try {
    record = JSON.parse(text);
  } catch {
    throw new Error("The file is not a material: it is not JSON.");
  }
  if (typeof record !== "object" || record === null || Array.isArray(record)) throw new Error("The file is not a material.");
  const added = (await callMaterial("material.import", { record })) as { name: string; params: { kind?: unknown } };
  return { name: added.name, kind: typeof added.params.kind === "string" ? added.params.kind : "fluid" };
}
