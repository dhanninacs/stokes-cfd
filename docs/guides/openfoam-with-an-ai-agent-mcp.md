---
title: Run OpenFOAM with an AI agent over MCP
description: Connect Claude Code or another MCP client to Stokes so an AI agent can build geometry, set boundaries, mesh, run OpenFOAM 14 and read the results on your own Windows or Linux computer.
---

Yes, an AI agent can set up and run an OpenFOAM case. [Stokes](../) comes with a local MCP
server, `stokes-mcp`, that puts every command of the workbench within an agent's reach: geometry,
materials, boundaries, mesh, solver, results. The agent never writes OpenFOAM dictionaries. It
edits the same model you see in the window, and Stokes writes the case from it.

## What you need

- Stokes installed from source, on [Windows](../INSTALL-WINDOWS.md) or
  [Linux](../INSTALL-LINUX.md), with OpenFOAM Foundation 14.
- A Stokes licence file that includes the `assistant` feature, with `STOKES_LICENSE_FILE` set to
  its path. Without it every tool answers with a "feature missing" error. Ask for one through
  [Get in touch](../#get-in-touch).
- An MCP client. These steps use Claude Code.

## 1. Add the server

```bash
claude mcp add stokes -- stokes-mcp
```

The server is a local program that talks over standard input and output. It opens no network
listener.

## 2. Add the plugin (optional)

The plugin is a skill, text only, that tells Claude Code when to reach for Stokes:

```
/plugin marketplace add dhanninacs/stokes-cfd
/plugin install stokes-cfd@stokes-cfd
```

## 3. Ask for a study

Describe the case the way you would to a colleague: the shape and its size, the fluid, the speed
or flow rate, and what you want to know. For example:

> Water flows at 0.4 m/s through a 20 mm duct that is 200 mm long. Mesh it, run it steady, and
> tell me the pressure drop and whether the run converged.

## The tools

| Tool | What it does |
|---|---|
| `stokes_search` | Finds commands by what they do |
| `stokes_describe` | Gives a command's parameters and result |
| `stokes_run` | Runs a command on the open project |
| `stokes_events` | Reads progress and events, such as residuals from a running solve |
| `stokes_wait` | Waits for a mesh or a run to finish, then returns the outcome |

Five tools cover the whole command API, so the agent's context is not filled with hundreds of
definitions.

## How far to trust it

Check an agent's case as you would a new colleague's. Stokes helps: it warns when an outlet looks
back into the body, checks every mesh, and labels a run that hit its iteration limit "not
converged". The result is still only as good as the mesh, the model and the boundary values, so
open the project in the window and look before you use a number.

## Common questions

**Does the case leave my computer?** Stokes runs OpenFOAM on your machine or on a host you
configure, and its MCP server sends nothing over the network. Tool results do go to the AI client
you use, under that client's terms.

**Does it work on Windows without WSL?** Yes, through [FoamWin](openfoam-14-on-windows-without-wsl.md),
a native Windows build of OpenFOAM 14.

**Can I take over by hand?** Yes. The agent's project is an ordinary Stokes project.

---

OPENFOAM® is a registered trade mark of OpenCFD Limited. Stokes is not approved
or endorsed by OpenCFD Limited or the OpenFOAM Foundation.
