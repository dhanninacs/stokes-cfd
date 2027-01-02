import { describe, expect, it } from "vitest";
import { cloudNotice, creditLine, free, machineLine, offerLine, readCloudOffers, readCloudStatus, readMachine } from "./cloudModel";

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

  it("speaks up when signed in, ready, ended or in trouble", () => {
    expect(cloudNotice({ signed_in: true, problem: "" })?.text).toBe("Signed in to Stokes Cloud");
    expect(cloudNotice({ signed_in: false, problem: "the sign-in was cancelled" })?.kind).toBe("error");
    expect(cloudNotice({ machine: row })?.text).toBe("cloud-m1 is ready (RTX A6000, US$0.89/h)");
    expect(cloudNotice({ machine: { ...row, state: "ended", reason: "it was idle" } })?.text).toBe("The cloud machine has ended: it was idle · US$0.12");
    expect(cloudNotice({ machine: { ...row, state: "starting" } })).toBeNull();
    expect(cloudNotice({ signed_in: false, problem: "" })).toBeNull();
  });
});
