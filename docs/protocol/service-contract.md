# The Stokes Cloud contract

What the app sends to Stokes Cloud and what it accepts back (ADR-0078). The client is `stokes/cloud`;
`tests/cloud_stand_in.py` is a small service that keeps to this page. The service itself is not part
of this repository. A machine of the service is a host like any other: what it must provide is in
[host-contract.md](host-contract.md).

Everything here is version 1 and is a draft until the service is open.

## 1. Addresses

| What | Address | For a test system |
|---|---|---|
| The API | `https://api.stokescfd.com` | `STOKES_CLOUD_API` (`off` hides Stokes Cloud) |
| The account site | `https://account.stokescfd.com` | `STOKES_CLOUD_ACCOUNT` |
| The machines | names under `hosts.stokescfd.com` | `STOKES_CLOUD_HOSTS` |
| Who signs the machines | public keys in the app (`HOST_AUTHORITIES`) | `STOKES_CLOUD_HOST_CA` |

HTTPS only, with the system's certificates; plain HTTP is accepted from `127.0.0.1` for tests. The app
follows no redirect, sends no cookie, waits 30 seconds at most and reads a bounded reply.

Until the app holds a signer's public key it refuses to start a machine, before anything is paid.

## 2. Signing in

The authorization code flow with PKCE, in the user's own browser (RFC 6749, 7636, 8252, 9207).
**The app never sees a password or a card.**

Before it opens the browser the app asks `GET /v1/status`, which needs no token: `{"open": true}`, or
`{"open": false, "message": "one sentence for the user"}` while nobody can sign in. Without an answer the
app says so and opens nothing.

1. The app listens on `http://127.0.0.1:<port>/signed-in` and opens
   `<account>/oauth/authorize` with `response_type=code`, `client_id=stokes-app`, `redirect_uri`,
   `scope=runs`, `state`, `code_challenge` and `code_challenge_method=S256`. The service accepts that
   redirect with any port and no other address.
2. The account site answers at the redirect with `code`, `state` and `iss`, or `error`, `state` and
   `iss`. `iss` is the account site's address, exactly. An answer with another `state` or `iss` is let
   go, and the app goes on waiting, for five minutes.
3. The app posts to `<api>/oauth/token`, as a form: `grant_type=authorization_code`, `client_id`,
   `code`, `redirect_uri`, `code_verifier`. A code works once.

The reply, here and when renewing:

```json
{"access_token": "...", "refresh_token": "...", "expires_in": 600}
```

**Renewing**: `grant_type=refresh_token`, `client_id`, `refresh_token`. Every use gives a new renewing
token. An old one that comes back means a copy is about, so the service ends the sign-in. It allows
for a reply that was lost: for a short time the previous token may be used once more, by which the
client gets the same successor.

**Signing out**: `POST /oauth/revoke` with `client_id` and `token`. It ends the sign-in and its access
tokens.

The renewing token is kept in Windows' Credential Manager or the desktop's secret store, never in a
file. Where there is no store it is held in memory until Stokes closes. The access token is only ever
in memory.

**What the token may do** (`runs`): read the credit, see the offers, start, watch and end machines. It
cannot buy credit, change the account or read payment details.

## 3. Requests

JSON, with `Authorization: Bearer <access token>`. Money is a whole number of millionths of a US
dollar, times are seconds, memory is bytes.

An error has a status of 4xx or 5xx and `{"error": "a_code", "message": "one sentence for the user"}`.
401 means the access token is over: the app renews it once and asks again. 402 is for credit and
limits, 404 for a machine that is not this account's, 409 for an offer that is gone or dearer than
agreed, 429 for asking too often. Unknown fields are ignored.

### `GET /v1/account`

| Field | Meaning |
|---|---|
| `label` | The account as the user knows it, already masked (`d•••@example.com`) |
| `balance` | The credit; below zero after a refund of credit that was spent |
| `reserved` | The part of it held for a machine |
| `spent_today`, `daily_limit` | Today's spending and the most for a day |
| `held` | Why nothing may be started now, as a sentence, or `""` |

### `GET /v1/offers`

`{"offers": [...]}`, each with `id`, `card`, `memory`, `price` (an hour), `country` and `available`.
The price is the whole price of the machine: there is no other charge for running on it.

### `POST /v1/machines`

With an `Idempotency-Key` header: the same key again gives the same machine and never a second one.

| Field | Meaning |
|---|---|
| `offer` | The offer's id |
| `max_price` | The most an hour the user agreed to; dearer is refused with 409 |
| `seconds` | How long it may exist, 900 to 21600. The credit for it is held |
| `idle_seconds` | How long it may do nothing before it is ended, 60 to 3600 |
| `public_key` | One `ssh-ed25519` line, made for this machine alone |

One machine for an account at a time in this version. The reply is the machine.

### `GET /v1/machines/{id}`

| Field | Meaning |
|---|---|
| `id` | Letters, digits, `_` and `-`, up to 64 |
| `state` | `starting`, `ready`, `ending` or `ended` |
| `card`, `country`, `price` | As offered |
| `supplier` | The company whose computer it is, once it is known |
| `cost`, `reserved` | Charged so far, and the credit still held |
| `left` | Seconds until it is ended whatever it does |
| `reason` | Why it ended, as a sentence |
| `address`, `port` | Only when `ready` |

### `DELETE /v1/machines/{id}`

Ends it now, destroys it with everything on it, and frees what was held and not used. Doing it again
is not an error.

**The service ends a machine by itself** when it has been idle for `idle_seconds` or its `seconds` are
over, also with the user's computer switched off. A machine that never became usable is not charged.

## 4. A machine

- It keeps to [host-contract.md](host-contract.md), with the account `stokes` and the interpreter
  `/opt/stokes-agent/bin/python`, and is made for one machine order: nobody else's work has been or
  will be on it.
- It lets in the `public_key` of its order and no other key of the customer's.
- **It proves itself with a certificate.** Its `ed25519` host key has an OpenSSH host certificate
  signed by the service, whose principal is the machine's name under `hosts.stokescfd.com` and which
  ends no later than the machine. The app trusts the signer for that one name and port
  (`@cert-authority` in Stokes' own `known_hosts`), connects with `StrictHostKeyChecking=yes`, and
  removes the line with the machine. An address outside the service's names is never connected to.
- Meshes, cases and results go between the user's computer and the machine over SSH. They do not pass
  through the API.

## 5. What the app sends, and when

Nothing until the user signs in. Opening the settings sends nothing. After that: the requests above,
when the user looks for machines or starts one, and a look at an open machine every ten seconds while
it exists. The project's name, its geometry and its results are in none of them.
