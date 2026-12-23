---
title: OpenFOAM GUIs compared (2026)
description: Six graphical interfaces for OpenFOAM side by side. Stokes, SimFlow, BARAM, CfdOF, HELYX and SplashFOAM by platform, licence, price, limits and AI agent support, with sources and when to pick each.
---

OpenFOAM has no graphical interface of its own, so several projects supply one. This page sets out
the ones we could check, from their own pages, in December 2026. **We make Stokes**, so read the
table with that in mind; every claim about another product links to where it is stated.

## The short answer

- **You want free software with an installer, for any use:** [BARAM](https://github.com/nextfoam/baram).
- **You already work in FreeCAD:** [CfdOF](https://github.com/jaheyns/CfdOF).
- **You need a vendor to call, and have a budget:** [HELYX](https://engys.com/products/helyx) or
  [SimFlow](https://sim-flow.com/).
- **You want an AI agent to set up and run cases, or OpenFOAM's solvers on an NVIDIA GPU, and your use
  is noncommercial:** [Stokes](../).
- **You want only the agent, with no window:** [Foam-Agent](https://github.com/csml-rpi/Foam-Agent),
  which is not a GUI.

## Side by side

<div class="wide-table" markdown="1">

| | Runs on | Licence and price | OpenFOAM it uses | Limits stated |
|---|---|---|---|---|
| **Stokes** | Windows 10 and 11 without WSL, Linux | Source available, free for noncommercial use; commercial by arrangement | Foundation 14, installed separately ([FoamWin](../foamwin/) on Windows) | Pre-alpha, no installer |
| **[SimFlow](https://sim-flow.com/pricing-plans/)** | Windows, Linux, macOS | Proprietary. Free version; Pro 8,000 EUR a year | OpenFOAM libraries | Free version: 200,000 mesh nodes, [one core, no case import or export](https://help.sim-flow.com/faq) |
| **[BARAM](https://github.com/nextfoam/baram)** | Windows 10 or later, Linux, macOS | GPL-3.0, free | NEXTFOAM's own modified OpenFOAM solvers | None found |
| **[CfdOF](https://github.com/jaheyns/CfdOF)** | Windows and Linux, inside FreeCAD | LGPL-3.0, free | Foundation 9 to 13 or OpenCFD 2006 to 2512; on Windows, blueCFD-Core by default | None found |
| **[HELYX](https://engys.com/products/helyx)** | Windows and Linux | Commercial, [per user](https://engys.com/products/comparison); the interface is proprietary, its engine GPL | HELYX-Core, ENGYS's own open-source engine | Price on request |
| **[SplashFOAM](https://github.com/cfddose/Splash)** | Ubuntu, with notes for WSL | LGPL-3.0, free | Any ESI or Foundation version, by its README | None found |

</div>

HELYX-OS, the free interface many older lists recommend, is
[deprecated by its makers](https://github.com/ENGYS/HELYX-OS). Its last version was written for
OpenFOAM 4.1 and v1606+.

## AI agents

As far as we could find, two of these projects document a server that an AI client such as Claude
Code can connect to over MCP: Stokes, whose five tools reach every command of the app, and
Foam-Agent, which has no graphical interface and builds on Linux or in Docker. The other project
pages we read do not mention one. That is not proof that they have none.

In Stokes the agent and the window share one project, so you can watch it work and take over. The
[agent guide](openfoam-with-an-ai-agent-mcp.md) shows how to connect one, and what it needs.

## On Windows

OpenFOAM is developed for Linux, and running it on Windows often means WSL or Docker. Native
builds exist: [blueCFD-Core](https://bluecfd.github.io/Core/), which CfdOF installs by default,
BARAM's own, and [FoamWin](../foamwin/), which Stokes uses and which builds OpenFOAM Foundation 14.

## When not to pick Stokes

- Your work is commercial and you want to start today. You would need a licence from us first.
- You need a signed installer or a support contract. Stokes is pre-alpha and runs from source.
- You use macOS, or the openfoam.com (ESI) line of OpenFOAM.

## How this was checked

On 23 December 2026 we read the GitHub pages of BARAM, CfdOF, SplashFOAM, HELYX-OS and Foam-Agent.
For SimFlow and HELYX we used search extracts of the makers' own pages, some of them months old, so
check the price before you rely on it. We have not benchmarked these programs against each other.
Something wrong or out of date? [Tell us](../#get-in-touch) and we will correct it.

---

OPENFOAM® is a registered trade mark of OpenCFD Limited. Stokes is not approved
or endorsed by OpenCFD Limited or the OpenFOAM Foundation. Other names belong to their owners.
