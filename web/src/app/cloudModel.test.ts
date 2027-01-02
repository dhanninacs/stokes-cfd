import { describe, expect, it } from "vitest";
import { cloudNotice, creditLine, free, hoursFor, keepLine, machineLine, most, offerLine, readCloudOffers, readCloudStatus, readMachine } from "./cloudModel";

const row = { machine: "M1", host: "cloud-m1", state: "ready", card: "RTX A6000", country: "Sweden", supplier: "Example GPUs", price: 0.89, cost: 0.12, left: 3900, reason: "" };

describe("service.* readers", () => {
  it("offers nothing unless the server says so", () => {
    expect(readCloudStatus(null)).toEqual({ offered: false, canStart: false, signedIn: false, signingIn: false, problem: "", account: null, machine: null });
    expect(readCloudStatus({ offered: 1, signed_in: "yes" }).signedIn).toBe(false);
  });

  it("counts held credit as spent", () => {
    const account = readCloudStatus({ account: { balance: 20, reserved: 1.78, label: "d•••@example.com" } }).account!;
    expect(free(account)).toBeCloseTo(18.22);
    expect(creditLine(account)).toBe("US$18.22 of credit · US$1.78 held for the machine");
    expect(creditLine({ ...account, balance: -3, reserved: 0 })).toBe("-US$3.00 of credit");
  });

  it("says what a machine is doing and costs", () => {
    expect(machineLine(readMachine(row)!)).toBe("Ready · US$0.12 so far · ends within 1 h 05 min");
    expect(machineLine(readMachine({ ...row, state: "ended", reason: "it was idle" })!)).toBe("Ended: it was idle · US$0.12");
    expect(readMachine({ ...row, state: "odd" })).toBeNull();
  });

  it("puts the run's cost beside the price, and says when none is free", () => {
    const [a, b] = readCloudOffers({ offers: [{ offer: "a", card: "L40S", memory: 48e9, price: 0.99, country: "Norway", available: true, run: { seconds: 1500, cost: 0.41 } }, { offer: "b", card: "L4", memory: 24e9, price: 0.4, run: null }, 7] });
    expect(offerLine(a)).toBe("L40S · 48 GB · Norway · US$0.99/h · this run 25 min, about US$0.41");
    expect(offerLine(b)).toBe("L4 · 24 GB · US$0.40/h · none free now");
  });

  it("says the most it can cost, what the credit buys and what becomes of the results", () => {
    const [o] = readCloudOffers({ offers: [{ offer: "a", card: "L40S", memory: 48e9, price: 1.2, minimum: 1, keep_days: 7, available: true }] });
    expect(offerLine(o)).toBe("L40S · 48 GB · US$1.20/h, US$1.00 at least");
    expect(most(o, 0.5)).toBe(1);
    expect(most(o, 2)).toBeCloseTo(2.4);
    expect(hoursFor(o, 4, 6)).toBeCloseTo(3 + 4 / 12);
    expect(hoursFor(o, 100, 6)).toBe(6);
    expect(hoursFor(o, 0.9, 6)).toBe(0);
    expect(keepLine(o).text).toBe("Results are kept for 7 days.");
    expect(keepLine({ ...o, keepDays: 0 }).text).toBe("Results not brought back are lost.");
  });

  it("tells a refusal that came later, and that the end is near", () => {
    const refused = { ...row, state: "ended", cost: 0, reason: "there is not enough credit", reason_code: "not_enough" };
    expect(cloudNotice({ machine: refused })).toEqual({ kind: "error", text: "No cloud machine was started: there is not enough credit" });
    expect(cloudNotice({ machine: row, warning: "the cloud machine ends in about 14 min" })).toEqual({ kind: "error", text: "The cloud machine ends in about 14 min" });
    expect(machineLine(readMachine({ ...row, state: "saving" })!)).toBe("Saving the work · US$0.12 so far");
  });

  it("speaks up when signed in, ready, ended or in trouble", () => {
    expect(cloudNotice({ signed_in: true, problem: "" })?.text).toBe("Signed in to Stokes Cloud");
    expect(cloudNotice({ signed_in: false, problem: "the sign-in was cancelled" })?.kind).toBe("error");
    expect(cloudNotice({ machine: row })?.text).toBe("cloud-m1 is ready (RTX A6000, US$0.89/h)");
    expect(cloudNotice({ machine: { ...row, state: "ended", reason: "it was idle" } })?.text).toBe("The cloud machine has ended: it was idle · US$0.12");
    expect(cloudNotice({ machine: { ...row, state: "starting" } })).toBeNull();
    expect(cloudNotice({ signed_in: false, problem: "" })).toBeNull();
  });
});
