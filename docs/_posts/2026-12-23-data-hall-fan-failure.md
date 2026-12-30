---
layout: post
title: "One fan wall fails in a 1 MW data hall"
search_title: "Data centre CFD: one fan wall fails in a 1 MW hall"
description: "Ten rack rows, five fan walls, one of them dead. An AI agent finds four rows breathing air above the 27 °C limit."
tags: [AI agents, Cooling]
date: 2026-12-23 00:09:00 +1100
shown: 2026-12-13
image: /images/data-hall-poster.jpg
video:
  file: "stokes-agent-data-hall"
  width: 1600
  height: 900
  length: "3 min 25 s"
  iso: "PT3M25S"
  silent: false
  caption: "3 min 25 s, with music. The waits are fast-forwarded."
see:
  - { url: "/guides/openfoam-with-an-ai-agent-mcp.html", title: "Run OpenFOAM with an AI agent" }
  - { url: "/guides/residual-targets-and-convergence.html", title: "Residual targets and convergence" }
facts:
  - { k: "Rows over 27 °C", v: "4 of 10" }
  - { k: "Hottest row", v: "34.4 °C" }
  - { k: "Cells", v: "1,517,331" }
  - { k: "Solve", v: "22 min" }
---

The question, put to an AI agent: with one of five fan walls out, do the racks still get air below 27 °C? The hall is
20 × 4 × 28.8 m, with ten rack rows of 100 kW each and returns in the ceiling. The supply air is at 22 °C.

## How a rack is modelled

Each row is a device. It draws 7 m³/s of air in at the front and blows the same air out of the back, 12 K warmer. That matters:
a rack drawn as a hot solid block heats the still air beside it to absurd temperatures, because nothing carries the heat away.

## The answer

Mean temperature of the air entering each row, with fan wall 3 out and the other four sped up to carry the same total flow:

| Row | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| °C | 22.2 | 24.4 | 22.8 | **28.3** | **32.2** | **34.4** | **29.2** | 22.5 | 24.8 | 22.2 |

The four hot rows face the dead unit. Row 6 reaches 43 °C at its worst point. The streamlines show why: the middle aisles have no
fan wall of their own, so they pull in air that has already been through a rack.

## The run

- **Mesh:** snappyHexMesh, 200 mm cells and 100 mm at the racks. 1,517,331 cells in 8.5 min on 20 cores.
- **Solve:** OpenFOAM’s `fluid` solver with energy and k-ε turbulence, 1,500 iterations in 22 min on 20 cores.
- **Heat balance:** 1 MW in at the racks, 0.98 MW out through the returns.

## What it does not prove

- **It was not converged.** The residuals went flat near the 1e-3 target, some of them above it, and Stokes marked the run so.
- **There is no buoyancy.** Hot air rises, and this run leaves that out. In a hall that would change the picture near the
  ceiling.
- **The layout is simplified:** open aisles and no containment. It illustrates the workflow. It is not a design answer.
