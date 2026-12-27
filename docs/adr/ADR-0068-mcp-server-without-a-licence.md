# ADR-0068 · The MCP server needs no licence file

**Status:** accepted (the owner's decision of 2026-12-23) · 2026-12-23 · amends ADR-0010 decision 3 and
ADR-0056 decision 4; changes J4 and L4

## Context

Every tool of `stokes-mcp` answered `licence_feature_missing` unless `STOKES_LICENSE_FILE` named a
licence with the `assistant` feature. An agent that installed Stokes and connected got nothing, while
the CLI, the Python API and the local server gave the same commands for free. It was the only licence
check that fired: no registered command carries a feature. Three guard rails go in before the check goes:
the caller of every command, commands only a person may run, and the project guard with its undo.

## Decision

1. **`stokes-mcp` and its five tools need no licence file**, and the server no longer reads
   `STOKES_LICENSE_FILE`.
2. **What an agent may not do is held by its caller, not by a licence**: `human_only` commands and the
   project guard, enforced in `Session.execute`.
3. **The `assistant` flag stays in the licence format**, so licences already issued still verify, and
   for cloud providers in the embedded assistant when they ship.
4. **Stokes' own licence is unchanged**: PolyForm Noncommercial. Commercial use still needs a licence
   from the author.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep the check | An agent that is refused never recommends Stokes, and the same commands are free in the CLI. |
| Hand out free `assistant` licences | Work for the owner and a wait for every user, for no protection. |

## Consequences

- Install, connect, use: no file to ask for.
- An agent can start runs of any length on a remote host its user has set up.
- Remote hosts, Fluent and reports are still named as paid in J4, and still nothing enforces it.
