---
layout: post
title: "A mixing elbow, from STEP file to streamlines"
search_title: "OpenFOAM mixing elbow, from STEP file to streamlines"
description: "Cold water meets hot in a two-inlet elbow. The whole case in one window: import, boundaries, mesh, an OpenFOAM run and the results."
tags: [OpenFOAM, Heat transfer]
date: 2026-12-23 00:01:00 +1100
shown: 2026-11-09
image: /images/video-poster.jpg
video:
  file: "elbow-walkthrough"
  width: 1280
  height: 720
  length: "1 min 29 s"
  iso: "PT1M29S"
  silent: true
  caption: "1 min 29 s, no sound. The waits are sped up."
see:
  - { url: "/USAGE.html", title: "The mixing elbow, step by step" }
  - { url: "/guides/mesh-a-step-file.html", title: "Mesh a STEP file" }
facts:
  - { k: "Cells", v: "27,492" }
  - { k: "Mesh", v: "37 s" }
  - { k: "Solve", v: "32 s" }
  - { k: "Pressure drop", v: "35.5 Pa" }
---

This is the first complete case shown in Stokes. Water enters one end of a bend at 0.4 m/s and 293 K. Hot water
joins through a small side inlet at 1.2 m/s and 313 K. The part is half an elbow, cut along its symmetry plane, and it
arrives as a STEP file.

## The set-up

- **Physics:** water, k-ε turbulence, heat transfer on.
- **Boundaries:** two inlets, one outlet at 0 Pa, a symmetry plane. Every other face is a wall by default.
- **Mesh:** snappyHexMesh at 10 mm with three boundary layers, built on one core.
- **Run:** OpenFOAM on one core. It converged in 161 iterations, to a residual target of 1e-3.

## What it shows

The hot jet is bent along the outer wall, and a slow wake sits inside the bend. The hot streak is still visible at the
outlet, so the two streams have not finished mixing.

<figure class="pic">
  <img src="{{ '/images/elbow-7-temperature.jpg' | relative_url }}" width="1600" height="900" alt="Temperature on a slice through the elbow, the hot streak running along the outer wall to the outlet" loading="lazy">
  <figcaption>Temperature on the symmetry plane, from the finer run described below.</figcaption>
</figure>

## What it does not prove

This mesh is coarse, chosen to keep the film short. A finer one, 5 mm cells and 81,749 of them, was run for 1,500
iterations with a tighter target. It stopped at the limit with residuals just above 1e-4, and Stokes labelled it *not
converged*. Neither run is a mesh study, so read the 35.5 Pa as a first answer.

To build the case yourself, follow [the elbow step by step]({{ '/USAGE.html' | relative_url }}).
