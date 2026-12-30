---
layout: post
title: "An AI agent sets up a wind study"
search_title: "An AI agent sets up a CFD wind study of a city block"
description: "One request, and an agent builds fourteen buildings, picks a wrong outlet, is caught, fixes it, meshes a million cells and solves them on a GPU."
tags: [AI agents, GPU, Wind]
date: 2026-12-23 00:07:00 +1100
shown: 2026-12-11
image: /images/agent-poster.jpg
video:
  file: "stokes-agent-city-block"
  width: 1920
  height: 1080
  length: "1 min 37 s"
  iso: "PT1M37S"
  silent: true
  caption: "1 min 37 s, no sound. Left, the agent’s session; right, Stokes. The waits are fast-forwarded."
see:
  - { url: "/guides/openfoam-with-an-ai-agent-mcp.html", title: "Run OpenFOAM with an AI agent" }
  - { url: "/guides/openfoam-gui-comparison.html", title: "OpenFOAM GUIs compared" }
facts:
  - { k: "Cells", v: "1,060,460" }
  - { k: "Mesh", v: "10.3 min" }
  - { k: "Solve", v: "248 s" }
  - { k: "Iterations", v: "600" }
---

The request was one paragraph: a 1:1000 city block in a wind tunnel, fourteen buildings including a 120 m tower, air at
5 m/s, preview it, then mesh it and solve it on the GPU. Everything after that is the agent calling Stokes’ tools, with the
window updating as each call runs.

## The mistake worth watching

The agent first took faces 0 and 3 as the two ends of the tunnel. On a plain box they would be. After the buildings were cut
out the numbering had changed, and face 3 was the front of a building. Stokes answered:

> Warning: the outlet (face 3) faces back into the body: a hole’s or a recess’s wall, not an opening on the outside

The agent undid the step, asked where every face is, and set face 0 and face 39.

## The run

- **Preview:** Fast mode on 2.3 million cells, developed after 121 s. It ran at 0.6 m/s, because 5 m/s was too fast for that
  grid.
- **Mesh:** snappyHexMesh at 5 mm, 1,060,460 cells, on 20 CPU cores.
- **Solve:** 600 iterations of gpuSimpleFoam with k-ε turbulence on one RTX 4000 Ada.

<figure class="pic">
  <img src="{{ '/images/city-results-slice.jpg' | relative_url }}" width="1280" height="800" alt="Speed on a horizontal slice through the city block" loading="lazy">
  <figcaption>The wind at street level, 12.5 mm above the floor: jets between the front buildings, a long calm wake behind the tower.</figcaption>
</figure>

## What it does not prove

- **It was not converged.** The run stopped at its 600 iterations, short of the residual target of 1e-3, and Stokes marked
  it so.
- **The film’s last card is wrong about two numbers.** It says 5.7 Pa and 900 g/s. Both leave out the density of air. The
  solver’s 5.75 m²/s² is about 6.9 Pa at 1.2 kg/m³, and the flow is about 1.08 kg/s.
- **It is a model at 1:1000.** The tunnel is closed and the wind arrives at one speed at every height. Real wind does not.

To connect an agent of your own, see [the MCP guide]({{ '/guides/openfoam-with-an-ai-agent-mcp.html' | relative_url }}).
