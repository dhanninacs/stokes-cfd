/** The pure half of `view.show` (ADR-0056): laying a partial view over the one on screen. */
type Obj = Record<string, unknown>;
export const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);

/** `partial` laid over `base`: top-level settings replace, `looks` and `extras` merge key by key. */
export function mergeView(base: unknown, partial: unknown): Obj {
  const b = isObj(base) && isObj(base.stokes) ? base.stokes : {};
  const p = isObj(partial) && isObj(partial.stokes) ? partial.stokes : {};
  const looks = { ...(isObj(b.looks) ? b.looks : {}), ...(isObj(p.looks) ? p.looks : {}) };
  const extras = { ...(isObj(b.extras) ? b.extras : {}), ...(isObj(p.extras) ? p.extras : {}) };
  const stokes: Obj = { ...b, ...p, looks };
  if (Object.keys(extras).length > 0) stokes.extras = extras;
  return { ...(isObj(base) ? base : {}), stokes };
}

