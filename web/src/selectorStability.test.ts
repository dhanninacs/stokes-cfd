/**
 * No store selector may return a fresh empty array or object (`?? []`, `?? {}`, `|| []`, `|| {}`).
 *
 * A selector that builds a new value on every snapshot makes `useStore` see a change each render, and React stops
 * with error #185 ("maximum update depth"). It happened in the Residuals tab while an agent's run was starting, and
 * the repo documents the same trap in three other places; a shared constant (`const NO_LAST = []`) is the fix.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = join(__dirname);
const FRESH = /(\?\?|\|\|)\s*(\[\]|\{\})/;

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...sources(path));
    else if (/\.(tsx?|jsx?)$/.test(name) && !/\.test\./.test(name)) out.push(path);
  }
  return out;
}

/** The body of every `useStore((s) => ...)` call: a one-line arrow, or a block up to its matching brace. */
function selectors(text: string): string[] {
  const out: string[] = [];
  const start = /useStore\(\s*\(\s*s\s*\)\s*=>\s*/g;
  let m: RegExpExecArray | null;
  while ((m = start.exec(text)) !== null) {
    let i = m.index + m[0].length;
    let depth = 1; // the open paren of useStore(
    const from = i;
    while (i < text.length && depth > 0) {
      const c = text[i];
      if (c === "(" || c === "{" || c === "[") depth += 1;
      else if (c === ")" || c === "}" || c === "]") depth -= 1;
      i += 1;
    }
    out.push(text.slice(from, i - 1));
  }
  return out;
}

describe("store selectors", () => {
  it("never return a fresh empty array or object", () => {
    const offenders: string[] = [];
    for (const file of sources(ROOT)) {
      const text = readFileSync(file, "utf8");
      for (const body of selectors(text)) {
        if (FRESH.test(body)) offenders.push(`${file.slice(ROOT.length + 1)}: ${body.replace(/\s+/g, " ").slice(0, 120)}`);
      }
    }
    expect(offenders).toEqual([]);
  });
});

/**
 * No effect may return the value of a scroll call (`useEffect(() => el.scrollIntoView(...))`).
 *
 * Recent Chromium returns a Promise from scrollIntoView, scrollTo and scrollBy; React then calls that Promise as the
 * effect's cleanup and the window goes blank ("l is not a function"). It happened in the Assistant panel's chat.
 */
describe("effects", () => {
  it("do not return a scroll call's value", () => {
    const offenders: string[] = [];
    const bad = /use(Layout)?Effect\(\s*\(\)\s*=>\s*[^{\s][^\n]*\.scroll(IntoView|To|By)\(/;
    for (const file of sources(ROOT)) {
      readFileSync(file, "utf8")
        .split("\n")
        .forEach((line, i) => {
          if (bad.test(line)) offenders.push(`${file}:${i + 1}`);
        });
    }
    expect(offenders).toEqual([]);
  });
});
