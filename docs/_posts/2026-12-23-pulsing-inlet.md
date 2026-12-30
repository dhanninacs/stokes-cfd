---
layout: post
title: "An inlet that breathes twice a second"
search_title: "Pulsating inlet flow in OpenFOAM: a transient case"
description: "Air pulses past a ball at 0.3 ± 0.15 m/s. One second of flow, 50 saved frames, and a time slider to play them."
tags: [Transient flow]
date: 2026-12-23 00:05:00 +1100
shown: 2026-11-25
image: /images/pulse-results-time.jpg
see:
  - { url: "/guides/reynolds-number.html", title: "The Reynolds number, live" }
  - { url: "/guides/residual-targets-and-convergence.html", title: "Residual targets and convergence" }
facts:
  - { k: "Cells", v: "72,618" }
  - { k: "Mesh", v: "23 s" }
  - { k: "Simulated", v: "1 s" }
  - { k: "Solve", v: "3 min 45 s" }
---

Most first cases have a constant inlet. Real ones often do not: pumps pulse, fans cycle, valves open. In Stokes a boundary
value can follow a table, a sine or a pulse. Here the inlet speed is a sine with a mean of 0.3 m/s, an amplitude of
0.15 m/s and a frequency of 2 Hz.

<figure class="pic">
  <img src="{{ '/images/pulse-speed-peak.jpg' | relative_url }}" width="1100" height="584" alt="Speed at 0.62 s, fast jets above and below the ball" loading="lazy">
  <figcaption>t = 0.62 s, the inlet near its peak: up to 0.70 m/s round the ball.</figcaption>
</figure>
<figure class="pic">
  <img src="{{ '/images/pulse-speed-trough.jpg' | relative_url }}" width="1100" height="584" alt="Speed at 0.88 s on the same colour scale, much slower everywhere" loading="lazy">
  <figcaption>t = 0.88 s, near the trough: up to 0.28 m/s. The colour scale covers every saved time, so the frames compare.</figcaption>
</figure>

## The run

- **Mesh:** snappyHexMesh with the Fast profile, 72,618 cells in 23 s on 8 cores.
- **Time:** 1 s of flow in 2,452 steps, the step size adapting as it goes. 3 min 45 s on 8 cores.
- **Saved:** 50 frames, one every 0.02 s. That is 25 a period, a little more than the 20 or so Stokes suggests.

The set-up check warns when a run is too short, or saves too rarely, for the inlet’s own rhythm.

## What it does not prove

Two periods show the effect. They are not enough to say the flow has settled into a repeating cycle, and nothing here was
compared with a measurement.
