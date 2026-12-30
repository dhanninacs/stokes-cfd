---
layout: post
title: "Evening out a manifold with 16 flow solves"
search_title: "Manifold flow distribution: 16 OpenFOAM runs to even it"
description: "One inlet, four outlets, unequal flow. Stokes moved three heights on its own until the split was nearly even, then ran out of room."
tags: [OpenFOAM, Optimisation]
date: 2026-12-23 00:02:00 +1100
shown: 2026-11-15
image: /images/manifold-before-after.jpg
see:
  - { url: "/guides/mesh-a-step-file.html", title: "Mesh a STEP file" }
  - { url: "/guides/residual-targets-and-convergence.html", title: "Residual targets and convergence" }
facts:
  - { k: "Flow solves", v: "16" }
  - { k: "Time", v: "84 min" }
  - { k: "Worst outlet, before", v: "2.27 points off" }
  - { k: "Worst outlet, after", v: "1.02 points off" }
---

A manifold feeds four outlets from one inlet. With a header of constant height the first two outlets take too much and
the last too little. The question for the optimiser: which header heights give each outlet a quarter of the flow?

## The set-up

- **Flow:** laminar air, 0.2 m/s at the inlet, equal pressure at the four outlets.
- **Shape:** three header heights, each free to move between 6 and 26 mm, starting at 16 mm.
- **Mesh:** snappyHexMesh at 1 mm, about 72,000 cells to begin with.
- **Method:** the gradient by finite differences, so every cycle is a handful of ordinary OpenFOAM runs. Four cycles took
  16 solves.

## The result

| | Heights (mm) | Outlet 1 | Outlet 2 | Outlet 3 | Outlet 4 |
|---|---|---|---|---|---|
| Start | 16, 16, 16 | 26.4 % | 26.6 % | 24.2 % | 22.7 % |
| End | 26, 26, 26 | 25.1 % | 26.0 % | 24.9 % | 24.0 % |

The measure of unevenness fell by 81 %. Repeating the start and the end on a finer mesh, up to 184,000 cells, moved every
share by less than 0.08 points.

<figure class="pic">
  <img src="{{ '/images/manifold-flow-split.png' | relative_url }}" width="1950" height="615" alt="Charts of the optimisation: the objective falling, the three heights rising to 26 mm and the four outlet shares closing on 25 percent" loading="lazy">
  <figcaption>The objective, the heights and the outlet shares over the cycles.</figcaption>
</figure>

<figure class="pic">
  <img src="{{ '/images/manifold-before-after.jpg' | relative_url }}" width="1600" height="918" alt="The manifold at the start and at the end, with streamlines and speed on the middle plane, and each outlet's share" loading="lazy">
  <figcaption>Start above, end below, on the same scale: streamlines on the left, speed on the middle plane on the right.</figcaption>
</figure>

## What it does not prove

The target was one point, and it was missed by 0.02. All three heights ended at their 26 mm limit, so the limit decided
the answer. A better split needs a taller header, or something else to change. It was also run on a shared laptop, so the
84 minutes is not a benchmark.
