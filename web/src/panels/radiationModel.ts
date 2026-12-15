/**
 * Thermal radiation's words and choices: the models as Guided offers them, the sets of ray directions, the
 * server's advice (`solve.radiation_advice`) and the heat balance (`results.heat_balance`) as rows. The server
 * computes every number; this only reads and words them.
 *
 * Import rule: no React, no store, no DOM.
 */

/** The engine that solves radiation. */
export const RADIATION_ENGINE = "of14.fluid";

/** The settings that mean something only while radiation is on. */
export const RADIATION_FIELDS: readonly string[] = ["absorption_coefficient", "wall_emissivity", "radiation_azimuthal", "radiation_polar", "radiation_interval"];
/** Of those, the ones only the ray model reads. */
const RAY_FIELDS: readonly string[] = ["radiation_azimuthal", "radiation_polar"];

/** Whether a radiation setting applies: the choice itself wants its engine and the energy equation, the rest the choice. */
export function radiationIncluded(name: string, context: { energy: boolean; engine?: string; radiation?: string }): boolean {
  const offered = context.energy && (context.engine === undefined || context.engine === RADIATION_ENGINE);
  if (name === "radiation") return offered || radiationOn(context.radiation);
  if (!radiationOn(context.radiation)) return false;
  return !RAY_FIELDS.includes(name) || context.radiation === "fvDOM";
}

export function radiationOn(model: unknown): boolean {
  return typeof model === "string" && model !== "" && model !== "none";
}

/** Guided's three choices. P1 cannot solve a transparent gas, so choosing it also needs an absorption coefficient. */
export const RADIATION_CHOICES = [
  { value: "none", label: "Off", sub: "convection only" },
  { value: "fvDOM", label: "Rays", sub: "any gas" },
  { value: "P1", label: "Diffusion", sub: "absorbing gas" },
] as const;

/** The sets of directions Guided offers, by their azimuthal and polar counts. */
export const RAY_CHOICES: readonly { value: string; label: string; sub: string; azimuthal: number; polar: number }[] = [
  { value: "coarse", label: "Coarse", sub: "48 rays", azimuthal: 3, polar: 4 },
  { value: "medium", label: "Medium", sub: "72 rays", azimuthal: 3, polar: 6 },
  { value: "fine", label: "Fine", sub: "288 rays", azimuthal: 6, polar: 12 },
];

/** The offered set these counts are, or null for the user's own. */
export function rayChoice(params: Record<string, unknown>): string | null {
  return RAY_CHOICES.find((c) => c.azimuthal === params.radiation_azimuthal && c.polar === params.radiation_polar)?.value ?? null;
}

export interface RadiationAdvice {
  verdict: string;
  suggestion: string;
  /** How the comparison was made, for the tooltip; empty when there was none. */
  detail: string;
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** The advice, or null when it says nothing. */
export function readAdvice(raw: unknown): RadiationAdvice | null {
  if (!isRecord(raw) || typeof raw.suggestion !== "string" || raw.suggestion === "") return null;
  const verdict = typeof raw.verdict === "string" ? raw.verdict : "unknown";
  const h = num(raw.radiation_coefficient);
  const span = Array.isArray(raw.convection_coefficient) ? raw.convection_coefficient.map(num) : [];
  const sources = isRecord(raw.sources) ? raw.sources : {};
  const detail =
    h === null || span[0] == null || span[1] == null
      ? ""
      : `Between ${sig(num(raw.cold) ?? 0)} and ${sig(num(raw.hot) ?? 0)} K radiation is worth ${sig(h, 3)} W/m²/K (${String(sources.radiation)}), convection ${span[0]} to ${span[1]} W/m²/K (${String(sources.convection)}). An estimate: check it.`;
  return { verdict, suggestion: raw.suggestion, detail };
}

/** A surface's heat as a row: its name and its parts in W, "-" for a part an opening does not have. */
export interface HeatRow {
  key: string;
  name: string;
  convective: string;
  radiative: string;
  total: string;
}

export interface HeatBalance {
  rows: HeatRow[];
  /** How the walls and openings agree with what the gas gained, one sentence per region that can say. */
  lines: string[];
}

function sig(v: number, digits = 4): string {
  return String(Number(v.toPrecision(digits)));
}

const watts = (v: unknown): string => {
  const n = num(v);
  return n === null ? "-" : `${n > 0 ? "+" : ""}${sig(n)} W`;
};

/** The command's answer, read defensively; null when there is nothing to show. */
export function readHeatBalance(raw: unknown): HeatBalance | null {
  if (!isRecord(raw) || !Array.isArray(raw.surfaces)) return null;
  const surfaces = raw.surfaces.filter(isRecord).filter((s) => typeof s.name === "string");
  if (surfaces.length === 0) return null;
  const regions = Array.isArray(raw.regions) ? raw.regions.filter(isRecord) : [];
  const several = regions.length > 1;
  return {
    rows: surfaces.map((s) => ({
      key: `${String(s.region ?? "")}:${String(s.name)}`,
      name: several && s.region ? `${String(s.region)}: ${String(s.name)}` : String(s.name),
      convective: watts(s.convective),
      radiative: watts(s.radiative),
      total: watts(s.total),
    })),
    lines: regions.flatMap((r) => {
      const off = num(r.imbalance);
      return off === null ? [] : [`${several && r.region ? `${String(r.region)}: heat` : "Heat"} agrees with the gas to ${sig(off * 100, 2)} %`];
    }),
  };
}

/** Whether a run solved radiation: its residuals hold the incident radiation (P1) or the rays (fvDOM), under any region. */
export function solvedRadiation(run: { last: readonly { name: string }[] } | undefined): boolean {
  return run?.last.some((f) => /(^|\.)(G|ILambda)$/.test(f.name)) === true;
}
