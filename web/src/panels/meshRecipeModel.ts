/** What `mesh.recipe` and `mesh.apply_recipe` answer, and the names a kept recipe may have. */

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

function texts(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

export function savedOf(reply: unknown): string[] {
  return texts(record(reply).saved);
}

/** One line after a recipe was used: what this model had no place for, or nothing. */
export function leftOutOf(reply: unknown): string {
  const left = texts(record(reply).left_out);
  return left.length === 0 ? "" : `Left out: ${left.join("; ")}`;
}

/** A typed name as the server takes it: letters, digits and underscores. */
export function recipeName(typed: string): string {
  return typed.trim().replace(/[^A-Za-z0-9_]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 64);
}
