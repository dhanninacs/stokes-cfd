# ADR-0078: The app and Stokes Cloud

- Status: proposed
- Date: 2027-01-02
- Milestone: remote computing
- Supersedes: nothing

## Context

Stokes is local first: everything runs on the user's own computer, or on a computer they connect to.
Some runs want a larger GPU than the user has. Stokes Cloud is to offer one, paid from credit in an
account on its website.

The owner asked (2027-01-02) that the published app has what a person with an account and credit needs
to send a run from their own computer. What runs the service, and everything about payment, is
elsewhere.

## Decision

1. **The app holds a client and nothing else**: `stokes/cloud` (headless, standard library only), the
   commands `service.*`, and a section in Settings > Compute. The contract is
   `docs/protocol/service-contract.md`.
2. **A machine of the service is an ordinary host.** When it is up it is in the host list as
   `cloud-<id>`, and meshing, solving, monitors, results and export use it as they use any SSH host.
   There is no second way to run.
3. **The user starts a machine and it ends**, rather than each run being sent to a queue. The mesh, the
   solve and the results are then on one machine, and the user sees what it costs while it exists. One
   machine at a time.
4. **Signing in is in the browser**, with PKCE and a redirect to this computer. Stokes sees no
   password. Credit is bought on the website only; Stokes opens the page.
5. **The sign-in is in the system's credential store**, or in memory where there is none. The token may
   start, watch and end machines and read the credit. It cannot pay.
6. **A machine is checked by the service's signature**, an OpenSSH host certificate for that one name.
   No fingerprint is shown to the user for a machine that is made for them and gone in two hours. The
   signer's public key comes with the app, and without it no machine is started.
7. **Only a person signs in, starts a machine or opens a page** (`human_only`). An agent may look at the
   offers and the credit, use a machine that is there, and end one on which nothing runs.
8. **Limits are the service's**, and the app's are the user's own: the price an hour that was shown, and
   at most six hours. A machine dearer than agreed is given back.
9. **A run must not lose its work.** When a machine ends, the service saves first and keeps the results
   for some days. It says with each offer whether it does (`keep_days`). Where it does not, the app says
   before the start that what was not brought back is lost, and it warns once when the end is near. The
   user can have the whole case brought back by itself (`bring_back`).
10. **The price shown is the whole price**: an hour, and the least that a machine costs. What a run will
    take is an estimate, shown as one, and never what is charged.
11. **Who signs the user in may be a provider**: authorize, token and revoke are at one issuer address.
12. **Nothing is sent until the user signs in**, and no usage data at all.
    `STOKES_CLOUD_API=off` removes Stokes Cloud from an installation.

## Consequences

- The service can change what it runs on without a change of the app.
- A new signer needs a new version of the app, so the app accepts several and the service overlaps them.
- A machine left open by a closed app is ended by the service, not by the app.
- On a desktop without a secret store the user signs in again after each start.

## Alternatives considered

- **A queue of jobs.** Simpler to explain, but every job sends its mesh again, and looking at a result
  or trying a setting would be a new job.
- **An API key the user pastes.** It ends up in files and chats, and it does not expire.
- **Trusting a machine's key on first use.** It leaves the one connection that matters unchecked.
- **Paying in the app.** The app would handle payment details; it has no reason to.

## Not in this version

Fetching kept results inside the app (the account site has them), more time for a running machine, several machines at once, and a sign-in for
agents with a limit of their own.
