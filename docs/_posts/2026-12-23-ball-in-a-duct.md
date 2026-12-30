---
layout: post
title: "A ball in a duct: GPU preview against OpenFOAM"
search_title: "Lattice Boltzmann vs OpenFOAM: flow past a ball in a duct"
description: "The same case solved twice, first as a 36 second lattice Boltzmann preview, then in OpenFOAM. The pressure drops are 4 % apart."
tags: [OpenFOAM, GPU, Lattice Boltzmann]
date: 2026-12-23 00:03:00 +1100
shown: 2026-11-22
image: /images/ball-walkthrough-poster.jpg
video:
  file: "ball-walkthrough"
  width: 1920
  height: 1080
  length: "2 min 27 s"
  iso: "PT2M27S"
  silent: true
  caption: "2 min 27 s, no sound. Modelling, preview, mesh, solve. The waits are sped up."
see:
  - { url: "/guides/reynolds-number.html", title: "The Reynolds number, live" }
  - { url: "/USAGE.html", title: "The mixing elbow, step by step" }
facts:
  - { k: "Time, Fast mode", v: "36 s" }
  - { k: "Time, OpenFOAM", v: "5 min 20 s" }
  - { k: "Pressure drop, Fast mode", v: "9.17 mPa" }
  - { k: "Pressure drop, OpenFOAM", v: "9.56 mPa" }
---

Air at 0.05 m/s flows past a 4 mm ball in a duct. The part is modelled in the app: a box, a ball, one subtraction.
Then the case is run both ways, with the same boundaries.

## Side by side

| | Fast mode | OpenFOAM |
|---|---|---|
| Method | Lattice Boltzmann | Finite volumes, snappyHexMesh with three boundary layers |
| Cells | 2.6 million | 247,932 |
| Hardware | RTX 4000 Ada | One CPU core |
| Time to a picture | 36 s | 3 min 8 s to mesh, 2 min 12 s to solve |
| Pressure drop | 9.17 mPa | 9.56 mPa |

<figure class="pic">
  <img src="{{ '/images/ball-openfoam-speed.jpg' | relative_url }}" width="630" height="250" alt="OpenFOAM: speed in the middle plane, slow in the wake behind the ball" loading="lazy">
  <figcaption>OpenFOAM’s answer, solved to a residual of 1e-5.</figcaption>
</figure>
<figure class="pic">
  <img src="{{ '/images/ball-fast-mode-speed.jpg' | relative_url }}" width="630" height="250" alt="Fast mode: speed in the same plane and colours, with the same wake" loading="lazy">
  <figcaption>Fast mode, in the same plane and colours.</figcaption>
</figure>

## What it does not prove

This is one simple laminar case on one computer. The two times also compare a GPU with a single CPU core. In passages only
a few cells wide the preview reads far too high: see [the gyroid exchanger]({{ '/blog/gyroid-heat-exchanger.html' |
relative_url }}), where it gave about twice the solved pressure drop and three times the heat. Use Fast mode to look, and OpenFOAM to
decide.
