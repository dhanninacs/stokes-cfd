---
layout: post
title: "Two water streams through a gyroid"
search_title: "Gyroid heat exchanger CFD with conjugate heat transfer"
description: "Hot and cold water wind past each other through a gyroid lattice, solved with the aluminium between them. A useful picture, and an unconverged one."
tags: [Heat transfer]
date: 2026-12-23 00:04:00 +1100
shown: 2026-11-22
image: /images/gyroid-exchanger-temperature.jpg
see:
  - { url: "/guides/residual-targets-and-convergence.html", title: "Residual targets and convergence" }
  - { url: "/guides/mesh-a-step-file.html", title: "Mesh a STEP file" }
facts:
  - { k: "Cells", v: "1.23 million" }
  - { k: "Hot stream", v: "−117.5 W" }
  - { k: "Cold stream", v: "+107.1 W" }
  - { k: "Converged", v: "No" }
---

A gyroid is a surface that splits space into two channels that never meet. Thicken it into a wall and you have a heat
exchanger: hot water on one side, cold on the other. This example has a 44 × 30 × 6 mm core with 1.2 mm aluminium walls.
Water enters at 0.1 m/s, at 350 K and 300 K.

The geometry was modelled in Stokes, and the two fluids and the solid were meshed and solved as one case.

## The streams

| | Flow | Pressure drop | Temperature | Heat |
|---|---|---|---|---|
| Hot | 3.813 g/s | 1,911 Pa | 350 to 342.6 K | −117.5 W |
| Cold | 3.817 g/s | 2,070 Pa | 300 to 306.7 K | +107.1 W |

<figure class="pic">
  <img src="{{ '/images/gyroid-exchanger-streamlines.jpg' | relative_url }}" width="1000" height="700" alt="Streamlines from both inlets winding through the gyroid core" loading="lazy">
  <figcaption>Streamlines from both inlets, coloured by temperature.</figcaption>
</figure>
<figure class="pic">
  <img src="{{ '/images/gyroid-section-geometry.jpg' | relative_url }}" width="1280" height="810" alt="Section through the plate, showing the gyroid channels between four ports" loading="lazy">
  <figcaption>The plate, cut open.</figcaption>
</figure>

## What it does not prove

**Do not size anything from this run.** It stopped at its 500-iteration limit, not converged. What the hot side loses and
the cold side gains differ by 8.8 %, and they should match. A separate flow-only run on a finer mesh did converge, and gave
2,512 Pa for a pressure drop this run puts at 1,911 Pa.

The GPU preview is further off on this shape: about twice the pressure drop and three times the heat. The channels are only
a few cells wide, which is where it struggles. Use it there for a quick
picture of where the heat goes, not for its size.
