---
layout: post
title: "Ten ways to mesh a CPU cooler"
search_title: "CPU cooler mesh: snappyHexMesh vs cfMesh vs StokesMesh"
description: "Boundary layers in fin gaps of 0.9 mm, made with StokesMesh, snappyHexMesh and cfMesh at the same cell sizes. Times, cells, pictures and what went wrong."
tags: [Boundary layers, Meshing, snappyHexMesh, cfMesh, StokesMesh]
date: 2026-12-27 20:00:00 +1100
shown: 2026-12-27
image: /images/stokesmesh/cooler-poster.jpg
see:
  - { url: "/blog/ten-boundary-layers.html", title: "snappyHexMesh vs cfMesh vs StokesMesh: ten boundary layers compared" }
  - { url: "/stokesmesh/", title: "StokesMesh, the mesher" }
  - { url: "/wiki/new-settings.html", title: "What StokesMesh adds to meshDict" }
facts:
  - { k: "Gap between fins", v: "0.9 mm" }
  - { k: "Layers asked for", v: "5" }
  - { k: "Meshers", v: "10" }
  - { k: "Passed the check", v: "7" }
---

Heat leaves a cooler through a very thin film of slow air on the metal. To get the heat right, a CFD mesh needs thin cells in
that film, everywhere, and that is hard where two walls are less than a millimetre apart. So we made a cooler that is mostly
narrow gaps, and meshed it in ten ways.

## The part

A round cooler, 72 mm across, with 44 curved fins 1 mm thick. The gaps close to about 0.9 mm at the core. Every mesher was
asked for the same: 0.3 mm cells on the metal, 1.2 mm far away, and five boundary layers that start at 0.04 mm and grow by 1.2,
0.30 mm in all. Two sets of layers in a 0.9 mm gap leave 0.3 mm of free space between them.

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler.webp' | relative_url }}" alt="The CPU cooler: a solid round core with 44 thin curved fins" width="1019" height="747"></figure>

## What came back

| Mesher | Check | Cells | Time | Metal with all 5 layers | In the gaps |
|---|---|---|---|---|---|
| StokesMesh, cubes and polyhedra | passes | 3.46&nbsp;M | 111 s | 99.5 % | 99.3 % |
| StokesMesh, polyhedra | passes | 3.32&nbsp;M | 85 s | 99.5 % | 99.3 % |
| StokesMesh, cubes and tetrahedra | passes | 8.59&nbsp;M | 66 s | 99.2 % | 98.0 % |
| StokesMesh, tetrahedra | passes | 9.82&nbsp;M | 47 s | 99.2 % | 98.0 % |
| StokesMesh `cartesianMesh` | passes | 3.95&nbsp;M | 111 s | 95.7 % | 88.9 % |
| `snappyHexMesh`, easier layer settings | passes | 2.93&nbsp;M | 224 s | 73.6 % | 64.6 % |
| `snappyHexMesh`, usual settings | passes | 2.88&nbsp;M | 310 s | 70.8 % | 62.2 % |
| cfMesh `cartesianMesh` | 17 faces inside out | 3.95&nbsp;M | 277 to 306 s | 98.3 % | 99.0 % |
| cfMesh `tetMesh` | 297 faces inside out | 31.3&nbsp;M | 1,390 s | not measured | not measured |
| cfMesh `pMesh` | no mesh after 25 min | | | | |

“In the gaps” is the metal within 20 mm of the middle. Every time is from up to 8 cores of an Intel i9-13900. StokesMesh’s are
from one run each.

**Correction, 28 December:** the times of the first four are probably for the fill alone. They need a mesh of the surface first,
and that step runs on one core. At this size it took 280 s on a slow, busy four-core PC, and it has not been timed on the i9. So
compare speeds with StokesMesh’s `cartesianMesh`, which does the whole job in its 111 s.

## Look at the end of a gap

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler-gaps.webp' | relative_url }}" alt="The same cut through the closed end of two gaps in three meshes. snappyHexMesh's layers stop early, cfMesh's pinch together, StokesMesh's go round the end." width="1800" height="652" loading="lazy">
<figcaption>The same place in three of the meshes. The metal is red.</figcaption></figure>

- **snappyHexMesh** drops layers where they do not fit, so they stop before the core and one corner is cut off. The mesh
  passes the check all the same.
- **cfMesh** keeps its layers all the way in, but squeezes them to 0.22 mm and pinches them together at intervals. That
  is where its faces turn inside out.
- **StokesMesh** starts from a mesh of the metal’s surface, grows the layers from it, and fills what is left. The layers go
  round the end.

You can [drag through eight of these meshes yourself]({{ '/stokesmesh/#look' | relative_url }}), side by side.

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler-fills.webp' | relative_url }}" alt="The end of the gaps in StokesMesh's four fills: tetrahedra, hexcore, polyhedra and poly-hexcore" width="1391" height="1485" loading="lazy">
<figcaption>StokesMesh’s four fills in the same place. Polyhedra need about a third of the cells that tetrahedra do.</figcaption></figure>

## Does it change the answer?

Air blew on four of the meshes from above at 2 m/s, solved the same way each time.

| Mesh | Heat carried away, relative | Pressure loss, m²/s² |
|---|---|---|
| StokesMesh, cubes and polyhedra | 1.455 | 5.09 |
| StokesMesh `cartesianMesh` | 1.452 | 5.08 |
| cfMesh `cartesianMesh` | 1.451 | 5.11 |
| `snappyHexMesh`, usual settings | 1.378 | 5.00 |

Three agree within 0.3 %. On snappyHexMesh’s mesh the air carries away 5 % less heat. The missing layers are the likely reason,
but only a much finer mesh could show which number is right.

## Which would I pick?

Polyhedra, or cubes with polyhedra when there is a lot of open air around the part. They kept the layers and had about a third of
the cells of the tetrahedra, so the solver has less to do. Tetrahedra are the quickest to fill, for a first look.

## What it does not prove

- **It is one part.** We made it up to be hard on boundary layers, and we write StokesMesh. On another shape the order may change.
- **The settings are ordinary ones.** Someone who knows snappyHexMesh or cfMesh well may get more from them.
- **StokesMesh failed here first.** Its polyhedra passed only after this cooler showed us a fault, which we
  [fixed](https://github.com/dhanninacs/StokesMesh/pull/49) the same day.
- **The air flow is unchecked.** Nobody else has gone over its settings, and there is no real cooler to compare with.
- **“cfMesh” here is a fork,** cfMesh-OpenFOAM13, not the original release.

## Try it

[StokesMesh]({{ '/stokesmesh/' | relative_url }}) is free and open source, and comes with
[FoamWin]({{ '/foamwin/' | relative_url }}), OpenFOAM 14 for Windows. The
[full comparison](https://github.com/dhanninacs/StokesMesh/blob/main/docs/COMPARISONS.md) also has a ship’s propeller, where
StokesMesh’s own `tetMesh` and `pMesh` still fail.
