/**
 * What an inlet's or an outlet's number means, by the unit beside it: a speed, a volume flow, a mass flow or a
 * total pressure in; a pressure, a mass flow or a share of the inflow out.
 *
 * The unit picks the boundary kind, so a person who knows a fan's airflow or a pump's L/min types that and
 * never meets the word "kind". The value goes to the server as text with its unit; the server converts it.
 *
 * Import rule: no React, no store, no DOM.
 */
export interface InletUnit {
  /** What the list shows. */
  label: string;
  /** The unit as the server's quantities write it. */
  unit: string;
  kind: "velocity_inlet" | "volume_flow_inlet" | "mass_flow_inlet" | "pressure_inlet";
  param: "velocity" | "volume_flow" | "mass_flow" | "total_pressure";
  /** What the number is called in a message. */
  word: string;
}

const flow = { kind: "volume_flow_inlet", param: "volume_flow", word: "flow rate" } as const;

export const INLET_UNITS: readonly InletUnit[] = [
  { label: "m/s", unit: "m/s", kind: "velocity_inlet", param: "velocity", word: "speed" },
  { label: "m³/h", unit: "m**3/h", ...flow },
  { label: "m³/s", unit: "m**3/s", ...flow },
  { label: "L/min", unit: "L/min", ...flow },
  { label: "ft³/min", unit: "ft**3/min", ...flow },
  { label: "kg/s", unit: "kg/s", kind: "mass_flow_inlet", param: "mass_flow", word: "mass flow" },
  { label: "Pa total", unit: "Pa", kind: "pressure_inlet", param: "total_pressure", word: "total pressure" },
];

/** What an outlet's number means. A share of the inflow is typed in percent and kept as a fraction. */
export interface OutletUnit {
  label: string;
  kind: "pressure_outlet" | "mass_flow_outlet";
  word: string;
}

export const OUTLET_UNITS: readonly OutletUnit[] = [
  { label: "Pa", kind: "pressure_outlet", word: "pressure" },
  { label: "kg/s", kind: "mass_flow_outlet", word: "mass flow" },
  { label: "% inflow", kind: "mass_flow_outlet", word: "share of the inflow" },
];

export function outletUnit(label: string): OutletUnit {
  return OUTLET_UNITS.find((u) => u.label === label) ?? OUTLET_UNITS[0]!;
}

/** The boundary values of an outlet's number, or what is wrong with it. */
export function outletValue(n: number | null, unit: OutletUnit): Record<string, unknown> | string {
  if (unit.kind === "pressure_outlet") return n === null ? "The outlet needs a pressure in Pa (0 is ambient)." : { pressure: n };
  if (unit.label === "kg/s") return n === null || n <= 0 ? "The outlet needs a mass flow above zero, in kg/s." : { outlet_flow: "mass_flow", mass_flow: `${n} [kg/s]` };
  return n === null || n <= 0 || n >= 100 ? "The outlet needs a share between 0 and 100 %." : { outlet_flow: "fraction", flow_fraction: n / 100 };
}

export function inletUnit(label: string): InletUnit {
  return INLET_UNITS.find((u) => u.label === label) ?? INLET_UNITS[0]!;
}

/** The boundary values of an inlet's number, or what is wrong with it. */
export function inletValue(n: number | null, unit: InletUnit): Record<string, unknown> | string {
  if (n === null || n <= 0) return `The inlet needs a ${unit.word} above zero, in ${unit.label}.`;
  return { [unit.param]: `${n} [${unit.unit}]` };
}

/** The face groups a conjugate case couples by itself, in a few words; "" when there are none. */
export function sharedText(shared: readonly { with: string; faces: number }[] | undefined): string {
  if (shared === undefined || shared.length === 0) return "";
  const faces = shared.reduce((sum, s) => sum + s.faces, 0);
  const names = shared.length > 2 ? `${shared.length} bodies` : shared.map((s) => s.with).join(" and ");
  return `${faces} ${faces === 1 ? "face" : "faces"} shared with ${names} · coupled`;
}
