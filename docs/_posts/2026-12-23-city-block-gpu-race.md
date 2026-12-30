---
layout: post
title: "One GPU against 20 CPU cores"
search_title: "GPU vs 20 CPU cores: a city block wind study, timed"
description: "The same city block on the same mesh. The GPU reached the settled street-level wind in 74 s and the CPUs in 206 s, 0.15 % apart."
tags: [GPU, Wind]
date: 2026-12-23 00:08:00 +1100
shown: 2026-12-11
image: /images/gpu-race-poster.jpg
video:
  file: "city-block-gpu-race"
  width: 1920
  height: 1080
  length: "33 s"
  iso: "PT33S"
  silent: true
  caption: "33 s, no sound. The clock runs ten times faster than real time."
see:
  - { url: "/foamwin/", title: "FoamWin, OpenFOAM 14 for Windows" }
  - { url: "/guides/openfoam-14-on-windows-without-wsl.html", title: "Run OpenFOAM 14 on Windows without WSL" }
facts:
  - { k: "One GPU", v: "74 s" }
  - { k: "20 CPU cores", v: "206 s" }
  - { k: "Difference", v: "0.15 %" }
  - { k: "Cells", v: "1.69 million" }
---

How long until you know which streets are windy? Three solvers got the same block of fourteen buildings at 1:1000, with air
at 5 m/s, and one clock.

## The three

| | OpenFOAM | gpuSimpleFoam | Fast mode |
|---|---|---|---|
| Hardware | 20 cores of two Xeon Silver 4510 | RTX 4000 Ada | RTX 4000 Ada |
| Cells | 1.69 million | the same mesh | 2.34 million, its own grid |
| Turbulence | steady, k-ε | steady, k-ε | large eddies, in time |
| Answer after | 206 s | 74 s | 107 s |

“Answer” means the speed at street level is within 1 % of that run’s final field. Both OpenFOAM runs got there after about 400
iterations, so the GPU won on time per iteration alone. Over 3,000 iterations it was 4.5 times faster per iteration.

## Why the two agree

[gpuSimpleFoam](https://github.com/dhanninacs/gpuSimpleFoam) follows OpenFOAM’s equations term by term, so the same mesh and
settings should give the same field. Here they were 0.15 % apart. It ships with
[FoamWin]({{ '/foamwin/' | relative_url }}), where there are timings at other sizes.

## What it does not prove

- **The GPU does not always win.** It pays from about a million cells. On small meshes the CPU can be as fast or faster.
- **Fast mode answered a different question.** It ran at 0.6 m/s, not 5, and its mean speed is 26 % away from the steady
  answer. It shows the gusts, and does not replace the solve.
- **Agreement is not accuracy.** Two solvers with the same turbulence model share its errors. Nothing here was checked against
  a wind tunnel.
