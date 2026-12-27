/** A material of one's own, without a renderer: what the form asks for each kind and what it sends to `material.create`. */

export type NewKind = "liquid" | "gas" | "solid";

/** The properties each kind asks for, as `material.create` names them. A gas's density follows from its molar mass. */
export const ASKS: Readonly<Record<NewKind, readonly { name: string; label: string; dimension: string }[]>> = {
  liquid: [
    { name: "density", label: "Density", dimension: "density" },
    { name: "viscosity", label: "Viscosity", dimension: "dynamic_viscosity" },
    { name: "specific_heat", label: "Specific heat", dimension: "specific_heat" },
    { name: "thermal_conductivity", label: "Conductivity", dimension: "thermal_conductivity" },
  ],
  gas: [
    { name: "molar_mass", label: "Molar mass", dimension: "molar_mass" },
    { name: "viscosity", label: "Viscosity", dimension: "dynamic_viscosity" },
    { name: "specific_heat", label: "Specific heat", dimension: "specific_heat" },
    { name: "thermal_conductivity", label: "Conductivity", dimension: "thermal_conductivity" },
  ],
  solid: [
    { name: "density", label: "Density", dimension: "density" },
    { name: "specific_heat", label: "Specific heat", dimension: "specific_heat" },
    { name: "thermal_conductivity", label: "Conductivity", dimension: "thermal_conductivity" },
  ],
};

/** What a property left empty is taken from. */
export const STAND_IN: Readonly<Record<NewKind, string>> = { liquid: "water", gas: "air", solid: "aluminium" };

const BARE = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

/** A name as the tree takes it: "Gear oil 220" becomes `Gear_oil_220`. */
export function nodeNameOf(text: string): string {
  const plain = text.trim().replace(/[^A-Za-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
  return /^\d/.test(plain) ? `m_${plain}` : plain;
}

/** The `material.create` call, a bare number in the unit its field shows; properties left empty are not sent. */
export function createCall(kind: NewKind, name: string, texts: Readonly<Record<string, string>>, unitOf: (dimension: string) => string): Record<string, unknown> {
  const properties: Record<string, string> = {};
  for (const { name: property, dimension } of ASKS[kind]) {
    const text = (texts[property] ?? "").trim();
    if (text === "") continue;
    const unit = unitOf(dimension);
    properties[property] = BARE.test(text) && unit !== "" ? `${text} [${unit}]` : text;
  }
  return { name: nodeNameOf(name), kind: kind === "solid" ? "solid" : "fluid", template: kind, properties };
}
