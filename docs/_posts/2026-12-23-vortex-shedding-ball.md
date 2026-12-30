---
layout: post
title: "Vortex shedding behind a ball"
search_title: "Vortex shedding behind a sphere at Reynolds number 530"
description: "Air at 1 m/s past an 8 mm ball, Reynolds number about 530. The wake swings about 23 times a second."
tags: [Transient flow, Vortices]
date: 2026-12-23 00:06:00 +1100
shown: 2026-11-25
image: /images/ball-wake-shedding-poster.jpg
video:
  file: "ball-wake-shedding"
  width: 1600
  height: 900
  length: "8 s"
  iso: "PT8S"
  silent: true
  caption: "8 s, no sound. It plays 0.4 s of flow, about twenty times slower than it happened."
see:
  - { url: "/guides/reynolds-number.html", title: "The Reynolds number, live" }
  - { url: "/guides/residual-targets-and-convergence.html", title: "Residual targets and convergence" }
facts:
  - { k: "Reynolds number", v: "about 530" }
  - { k: "Shedding", v: "about 23 Hz" }
  - { k: "Strouhal number", v: "0.18" }
  - { k: "Cells", v: "336,723" }
---

Put a ball in a fast enough stream and the wake stops being steady. Eddies leave one after another, and the slow region
behind the ball starts to swing. Here air at 1 m/s passes an 8 mm ball in a duct.

The film plays 0.4 s of flow through the time slider, coloured by speed in the middle plane from 0 to 1.4 m/s.

## The numbers

- **Shedding:** about 23 Hz. Multiply by the ball’s diameter and divide by the speed, and you get a Strouhal number of 0.18.
- **Mesh:** 336,723 cells.
- **Run:** 3,703 steps, the step size adapting, in 15 minutes on 12 cores.

## What it does not prove

The first part of the film is the wake growing from rest, not settled shedding. That leaves only a few cycles to read the
frequency from, so take 23 Hz as approximate. The duct walls are close enough to the ball to matter as well, so do not
expect the number for a ball in open air.
