/**
 * `service.status`, `service.offers` and the `service.changed` event on the wire: the readers and the
 * words (ADR-0078). Credit, prices and limits are the service's; nothing is decided here.
 * Import rule: no React, no store.
 */
import { dollars, duration } from "../util/money";

export type MachineState = "starting" | "ready" | "ending" | "ended";

export interface CloudMachine {
  id: string;
  /** Its name in the host list; "" once it has ended. */
  host: string;
  state: MachineState;
  card: string;
  country: string;
  supplier: string;
  /** US$ an hour. */
  price: number;
  /** US$ so far. */
  cost: number;
  /** Seconds until the service ends it whatever it does. */
  left: number;
  reason: string;
}

export interface CloudAccount {
  label: string;
  balance: number;
  reserved: number;
  spentToday: number;
  dailyLimit: number;
  /** Why nothing may be started now; "" when something may. */
  held: string;
}

export interface CloudStatus {
  /** False in an installation that has Stokes Cloud switched off. */
  offered: boolean;
  /** Whether this version can check the service's machines. */
  canStart: boolean;
  signedIn: boolean;
  signingIn: boolean;
  problem: string;
  account: CloudAccount | null;
  machine: CloudMachine | null;
}

export interface CloudOffer {
  id: string;
  card: string;
  memory: number;
  price: number;
  country: string;
  available: boolean;
  /** What this project's run would take and cost there, when it can be estimated. */
  run: { seconds: number; cost: number } | null;
}

const STATES: readonly MachineState[] = ["starting", "ready", "ending", "ended"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);

export function readMachine(payload: unknown): CloudMachine | null {
  if (!isRecord(payload)) return null;
  const state = STATES.find((s) => s === payload.state);
  if (state === undefined || text(payload.machine) === "") return null;
  return {
    id: text(payload.machine),
    host: text(payload.host),
    state,
    card: text(payload.card),
    country: text(payload.country),
    supplier: text(payload.supplier),
    price: num(payload.price),
    cost: num(payload.cost),
    left: num(payload.left),
    reason: text(payload.reason),
  };
}

export function readCloudStatus(payload: unknown): CloudStatus {
  const reply = isRecord(payload) ? payload : {};
  const a = reply.account;
  return {
    offered: reply.offered === true,
    canStart: reply.can_start === true,
    signedIn: reply.signed_in === true,
    signingIn: reply.signing_in === true,
    problem: text(reply.problem),
    account: isRecord(a)
      ? { label: text(a.label), balance: num(a.balance), reserved: num(a.reserved), spentToday: num(a.spent_today), dailyLimit: num(a.daily_limit), held: text(a.held) }
      : null,
    machine: readMachine(reply.machine),
  };
}

export function readCloudOffers(payload: unknown): CloudOffer[] {
  const list = isRecord(payload) && Array.isArray(payload.offers) ? payload.offers.filter(isRecord) : [];
  return list.map((o) => ({
    id: text(o.offer),
    card: text(o.card),
    memory: num(o.memory),
    price: num(o.price),
    country: text(o.country),
    available: o.available === true,
    run: isRecord(o.run) ? { seconds: num(o.run.seconds), cost: num(o.run.cost) } : null,
  }));
}

/** What can still be spent: credit that no machine holds. */
export function free(account: CloudAccount): number {
  return account.balance - account.reserved;
}

export function creditLine(account: CloudAccount): string {
  const held = account.reserved > 0 ? ` · ${dollars(account.reserved)} held for the machine` : "";
  return `${dollars(free(account))} of credit${held}`;
}

/** One line for a machine: what it is doing, then what it costs. */
export function machineLine(machine: CloudMachine): string {
  const money = `${dollars(machine.cost)} so far`;
  switch (machine.state) {
    case "starting":
      return `Starting · ${money}`;
    case "ready":
      return `Ready · ${money} · ends within ${duration(machine.left)}`;
    case "ending":
      return `Ending · ${money}`;
    case "ended":
      return `Ended${machine.reason === "" ? "" : `: ${machine.reason}`} · ${dollars(machine.cost)}`;
  }
}

export function offerLine(offer: CloudOffer): string {
  const size = `${Math.round(offer.memory / 1e9)} GB`;
  const run = offer.run === null ? "" : ` · this run ${duration(offer.run.seconds)}, about ${dollars(offer.run.cost)}`;
  return `${offer.card} · ${size}${offer.country === "" ? "" : ` · ${offer.country}`} · ${dollars(offer.price)}/h${run}${offer.available ? "" : " · none free now"}`;
}

/** What to say when something changes while the settings are closed; null for nothing. */
export function cloudNotice(data: unknown): { kind: "ok" | "error"; text: string } | null {
  if (!isRecord(data)) return null;
  const problem = text(data.problem);
  if (problem !== "") return { kind: "error", text: problem };
  if (data.signed_in === true) return { kind: "ok", text: "Signed in to Stokes Cloud" };
  const machine = readMachine(data.machine);
  if (machine?.state === "ready") return { kind: "ok", text: `${machine.host} is ready (${machine.card}, ${dollars(machine.price)}/h)` };
  if (machine?.state === "ended") return { kind: "ok", text: `The cloud machine ${machineLine(machine).replace("Ended", "has ended")}` };
  return null;
}
