/** Human-friendly unit strings from pint's compact form: "m**3/s" → "m³/s", "kg/m**3" → "kg/m³". */

const SUPERSCRIPT: Record<string, string> = { "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹", "-": "⁻" };

export function prettyUnit(unit: string): string {
  if (!unit) return "";
  return unit
    .replace(/\*\*(-?\d+)/g, (_, exp: string) => exp.split("").map((c) => SUPERSCRIPT[c] ?? c).join(""))
    // OpenFOAM's and the server's compact spelling: "m3/s" → "m³/s", "m2/s2" → "m²/s²", "W/m2/K" → "W/m²/K".
    .replace(/(?<=[A-Za-z])(-?\d)(?=$|[/·*\s)])/g, (exp: string) => exp.split("").map((c) => SUPERSCRIPT[c] ?? c).join(""))
    .replace(/\*/g, "·")
    .replace(/degC/g, "°C")
    .replace(/degF/g, "°F")
    .replace(/delta_/g, "Δ");
}

export function formatNumber(value: number, digits = 5): string {
  if (!Number.isFinite(value)) return String(value);
  const magnitude = Math.abs(value);
  if (magnitude !== 0 && (magnitude >= 1e6 || magnitude < 1e-4)) return value.toExponential(Math.max(1, digits - 2));
  return Number(value.toPrecision(digits)).toString();
}

/** "2 m/s" → "2 m/s"; "1996 Pa" stays; "0.0056549 m**3/s" → "0.0056549 m³/s". */
export function prettyDisplay(display: string): string {
  const match = /^(\S+)\s+(.+)$/.exec(display.trim());
  if (!match) return display;
  return `${match[1]} ${prettyUnit(match[2])}`;
}

/** Smaller units for what a part-sized model measures, largest first: a value is written in the first one it reaches 1 in. */
const SMALLER: Record<string, readonly [number, string][]> = {
  "m³": [[1, "m³"], [1e-6, "cm³"], [1e-9, "mm³"]],
  "m²": [[1, "m²"], [1e-4, "cm²"], [1e-6, "mm²"]],
  "m³/s": [[1, "m³/s"], [1e-3, "L/s"], [1e-6, "mL/s"]],
};

/**
 * "0.00024087 m³" → "240.9 cm³", "0.0056426 m³/s" → "5.643 L/s": a volume, an area or a flow rate in SI in the
 * unit a person reads it in. Anything else (another unit system, words) comes back as it was, tidied.
 */
export function readableSi(display: string): string {
  const pretty = prettyDisplay(display);
  const match = /^(-?[\d.]+(?:e[-+]?\d+)?) (\S+)$/i.exec(pretty);
  const scale = match === null ? undefined : SMALLER[match[2]!];
  const value = match === null ? NaN : Number(match[1]);
  if (scale === undefined || !Number.isFinite(value) || value === 0) return pretty;
  const [size, unit] = scale.find(([s]) => Math.abs(value) >= s) ?? scale[scale.length - 1]!;
  return size === 1 ? pretty : `${Number((value / size).toPrecision(4))} ${unit}`;
}
