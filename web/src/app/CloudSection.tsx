import { useCallback, useEffect, useState } from "react";
import { Cloud, ExternalLink, Loader2, LogIn, LogOut, RefreshCw, Search } from "lucide-react";
import { Button } from "../components/ui";
import { Note } from "../components/Note";
import { useStore } from "../state/store";
import { dollars, duration } from "../util/money";
import { creditLine, free, hoursFor, keepLine, machineLine, most as mostFor, offerLine, readCloudOffers, readCloudStatus, type CloudOffer, type CloudStatus } from "./cloudModel";

const HOURS = [0.5, 1, 2, 4, 6];
const REFRESH_MS = 10_000;

/**
 * Run on Stokes Cloud with the credit of one's account (ADR-0078): sign in, see the credit, start a
 * machine, give it back. Signing in and buying credit happen on the account site, in the user's own
 * browser: no password and no card is ever typed here. Nothing is sent until a button is pressed.
 */
export default function CloudSection() {
  const execute = useStore((s) => s.execute);
  const connected = useStore((s) => s.connected);
  const client = useStore((s) => s.client);
  const [status, setStatus] = useState<CloudStatus | null>(null);
  const [offers, setOffers] = useState<CloudOffer[] | null>(null);
  const [offer, setOffer] = useState("");
  const [hours, setHours] = useState(2);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [forceEnd, setForceEnd] = useState(false);
  const [page, setPage] = useState("");

  const refresh = useCallback(() => {
    if (!connected) return;
    void execute("service.status", {}, { silent: true })
      .then((reply) => setStatus(readCloudStatus(reply)))
      .catch(() => undefined);
  }, [connected, execute]);
  useEffect(refresh, [refresh]);

  const machine = status?.machine ?? null;
  const open = machine !== null && machine.state !== "ended";
  useEffect(() => {
    if (!open) return;
    const timer = window.setInterval(refresh, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [open, refresh]);
  useEffect(() => client?.onEvent((event) => event === "service.changed" && refresh()), [client, refresh]);

  const run = async (command: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    setProblem("");
    setBusy(true);
    try {
      return await execute(command, params, { silent: true });
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
      return null;
    } finally {
      setBusy(false);
      refresh();
    }
  };
  /** The page opens in the browser; where there is none to open, its address is shown instead. */
  const show = async (command: string, params: Record<string, unknown> = {}) => {
    const reply = (await run(command, params)) as { opened?: boolean; page?: string } | null;
    setPage(reply !== null && reply.opened !== true ? (reply.page ?? "") : "");
  };

  if (status === null || !status.offered) return null;
  const account = status.account;
  const picked = offers?.find((o) => o.id === offer);
  const most = picked === undefined ? 0 : mostFor(picked, hours);
  const short = account !== null && picked !== undefined && most > free(account);

  const buys = account !== null && picked !== undefined && short ? hoursFor(picked, free(account), HOURS[HOURS.length - 1]!) : 0;

  const look = async () => {
    setOffers(null);
    setOffer("");
    const reply = await run("service.offers");
    if (reply !== null) setOffers(readCloudOffers(reply));
  };
  const start = async () => {
    if (picked === undefined) return;
    const reply = await run("service.start", { offer: picked.id, max_price: picked.price, hours });
    if (reply !== null) setOffers(null);
  };
  const end = async () => {
    const reply = await run("service.end", { force: forceEnd });
    // Refused because something runs there: the next click says so and means it.
    setForceEnd(reply === null);
  };

  return (
    <section className="flex flex-col gap-2" data-ws="cloud-section">
      <h3 className="flex items-center gap-2 text-[12.5px] font-semibold">
        <Cloud size={13} aria-hidden="true" /> Stokes Cloud
      </h3>
      <Note tip="A computer with a large GPU is started for you alone, used like any other host and destroyed afterwards. It is paid from the credit in your account. Your own computer stays the default.">
        Run on our computers, with your credit.
      </Note>

      {!status.signedIn ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" className="ws-small" disabled={busy} onClick={() => void show("service.sign_in")}>
            {status.signingIn ? <Loader2 size={12} className="spin" /> : <LogIn size={12} />} {status.signingIn ? "Waiting for your browser" : "Sign in"}
          </Button>
          <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void show("service.open", { page: "about" })}>
            <ExternalLink size={12} /> What it is
          </Button>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-[12.5px]" data-ws="cloud-account">
            <span className="flex-1">
              {account === null ? <span className="muted">Signed in</span> : <strong>{creditLine(account)}</strong>}
              {account !== null && account.label !== "" && <span className="muted block">{account.label}</span>}
            </span>
            <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void run("service.status", { refresh: true })}>
              <RefreshCw size={12} /> Check credit
            </Button>
            <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void show("service.open", { page: "credit" })}>
              <ExternalLink size={12} /> Add credit
            </Button>
            <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void run("service.sign_out")}>
              <LogOut size={12} /> Sign out
            </Button>
          </div>
          {account !== null && account.held !== "" && (
            <p className="text-[12px]" role="status">
              {account.held}
            </p>
          )}

          {open && machine !== null ? (
            <div className="flex items-center gap-2 text-[12.5px]" data-ws="cloud-machine" role="status">
              <span className="flex-1">
                <strong>{machine.card}</strong> <span className="muted">{[machine.host, machine.supplier, machine.country].filter(Boolean).join(" · ")}</span>
                <br />
                {machineLine(machine)}
              </span>
              <Button className="ws-small" disabled={busy || machine.state === "ending" || machine.state === "saving"} onClick={() => void end()}>
                {forceEnd ? "End anyway" : "End now"}
              </Button>
            </div>
          ) : (
            <>
              {status.canStart ? (
                <div>
                  <Button className="ws-small" disabled={busy} onClick={() => void look()}>
                    {busy ? <Loader2 size={12} className="spin" /> : <Search size={12} />} Look for machines
                  </Button>
                </div>
              ) : (
                <Note tip="This version of Stokes does not hold the key that proves a machine is ours, so it starts none.">Update Stokes to start a machine.</Note>
              )}
              {offers !== null && offers.length === 0 && <p className="muted text-[12px]">No machine fits this run now.</p>}
              {offers !== null && offers.length > 0 && (
                <>
                  <div className="flex max-h-[180px] flex-col overflow-y-auto" role="radiogroup" aria-label="Machines">
                    {offers.map((o) => (
                      <label key={o.id} className="flex items-center gap-2 py-0.5 text-[12px]">
                        <input type="radio" name="cloud-offer" disabled={!o.available} checked={o.id === offer} onChange={() => setOffer(o.id)} /> {offerLine(o)}
                      </label>
                    ))}
                  </div>
                  <label className="flex items-center gap-2 text-[12px]">
                    <span className="muted w-[90px] shrink-0">At most</span>
                    <select className="field ws-small" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                      {(HOURS.includes(hours) ? HOURS : [...HOURS, hours].sort((a, b) => a - b)).map((h) => (
                        <option key={h} value={h}>
                          {duration(h * 3600)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <Note tip="This much credit is held while the machine runs. You pay for the time it was there, or the least shown beside its price, and the rest is free again. It ends by itself after 10 idle minutes.">You pay for the time used.</Note>
                  {picked !== undefined && <Note tip={keepLine(picked).why}>{keepLine(picked).text}</Note>}
                  <div className="flex flex-wrap items-center gap-2">
                    <Button variant="primary" className="ws-small" disabled={busy || picked === undefined || short || (account?.held ?? "") !== ""} onClick={() => void start()}>
                      {picked === undefined ? "Start" : `Start for up to ${dollars(most)}`}
                    </Button>
                    {short && <span className="text-[12px]">Not enough credit{buys > 0 ? " for that long." : "."}</span>}
                    {buys > 0 && (
                      <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => setHours(buys)}>
                        Use {duration(buys * 3600)}
                      </Button>
                    )}
                  </div>
                </>
              )}
              {machine !== null && (
                <p className="muted text-[11.5px]">
                  {machine.card}. {machineLine(machine)}
                  {machine.keptUntil > 0 && (
                    <Button variant="ghost" className="ws-small" disabled={busy} onClick={() => void show("service.open", { page: "results" })}>
                      <ExternalLink size={12} /> Results, until {new Date(machine.keptUntil * 1000).toLocaleDateString()}
                    </Button>
                  )}
                </p>
              )}
            </>
          )}
        </>
      )}
      {page !== "" && (
        <p className="break-all text-[11.5px]">
          Open this page in your browser: <code>{page}</code>
        </p>
      )}
      {(problem !== "" || status.problem !== "") && (
        <p className="text-[11.5px]" style={{ color: "var(--danger)" }} role="alert">
          {problem !== "" ? problem : status.problem}
        </p>
      )}
    </section>
  );
}
