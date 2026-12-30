---
layout: post
title: "The wake of a ring"
search_title: "Flow past a ring: vortices in a lattice Boltzmann run"
description: "Air at 0.95 m/s through and round a 24 mm ring, on 1.75 million cells. The picture on the home page, with its other fields."
tags: [Lattice Boltzmann, Vortices]
date: 2026-12-23 00:10:00 +1100
shown: 2026-12-22
image: /images/site/ring-wake.webp
see:
  - { url: "/guides/reynolds-number.html", title: "The Reynolds number, live" }
  - { url: "/guides/openfoam-gui-comparison.html", title: "OpenFOAM GUIs compared" }
facts:
  - { k: "Speed", v: "0.95 m/s" }
  - { k: "Ring", v: "24 mm" }
  - { k: "Cells", v: "1.75 million" }
  - { k: "Solver", v: "Fast mode" }
---

A ring has two edges to shed from. Vortices peel off the inner and the outer edge, travel side by side for a while, then tangle
into a turbulent wake.

This one was solved in Fast mode, Stokes’ lattice Boltzmann preview, with no mesh to build.

<figure class="pic">
  <img src="{{ '/images/site/ring-wake.webp' | relative_url }}" width="2400" height="1100" alt="Vortex rings leaving the inner and outer edges of a ring and tangling downstream" loading="lazy">
  <figcaption>Surfaces wrapped round the vortices (Q-criterion). They start just behind the ring, so you can see it.</figcaption>
</figure>
<figure class="pic">
  <img src="{{ '/images/site/ring-vorticity.webp' | relative_url }}" width="2400" height="1000" alt="Vorticity on a slice: mirrored pairs of pink and green eddies" loading="lazy">
  <figcaption>Vorticity on a slice through the middle: pink spins one way, green the other.</figcaption>
</figure>
<figure class="pic">
  <img src="{{ '/images/site/ring-speed.webp' | relative_url }}" width="2400" height="1000" alt="Speed on the same slice: a fast jet through the hole" loading="lazy">
  <figcaption>Speed at the same instant: a jet through the hole, and slow air behind the ring itself.</figcaption>
</figure>

## What it does not prove

It is a preview, and a picture. The case was not repeated in OpenFOAM, and no number from it has been checked. The fields
come from Stokes, but they were drawn in this site’s colours outside the app.
