---
layout: post
title: "snappyHexMesh vs cfMesh vs StokesMesh: ten boundary layers compared"
description: "Ten boundary layers, also called inflation or prism layers, on a motorbike and a CPU cooler: snappyHexMesh, the cfMesh way and StokesMesh’s fills, in pictures."
tags: [Boundary layers, Meshing, snappyHexMesh, cfMesh, StokesMesh]
date: 2026-12-30 03:30:00 +1100
shown: 2026-12-30
image: /images/stokesmesh/motorbike-layers.jpg
see:
  - { url: "/stokesmesh/", title: "StokesMesh, the mesher" }
  - { url: "/wiki/filling.html", title: "Filling from a surface mesh" }
  - { url: "/wiki/first-mesh.html", title: "Your first mesh" }
facts:
  - { k: "Layers asked for", v: "10" }
  - { k: "Parts", v: "2" }
  - { k: "Best on the motorbike", v: "98 %" }
  - { k: "snappyHexMesh there", v: "under 1 %" }
---

Slow air on a wall needs thin cells, often ten of them on top of each other. They are called boundary layers, inflation layers
or prism layers, and there are three ways to make them.
`snappyHexMesh` meshes the volume first, then pushes that mesh back from the wall and puts layers in the space, leaving them
out where they would make bad cells. StokesMesh’s `cartesianMesh`, `tetMesh` and `pMesh` work as cfMesh does: they put one row
of cells on the wall and slice it into layers, so all ten have to fit in that row. StokesMesh’s fills go the other way round.
They start from a mesh of the surface, grow the layers off it one by one, and then fill the space that is left.

Layers are easy on a flat plate and hard in a corner. So we asked every method for ten on a motorbike and on a CPU cooler, and
counted how many were left. We did not run cfMesh itself: StokesMesh is a fork of it, and its `cartesianMesh`, `tetMesh` and
`pMesh` stand for the cfMesh way here.

**Six of StokesMesh’s seven methods kept most of the ten on both parts. One, `pMesh`, flattened them on the motorbike.**

- **The fills and `cartesianMesh`** kept all ten layers on 95 to 99.99 % of a cooler with 0.9 mm gaps, and on 91 to 98 % of a
  motorbike.
- **`tetMesh`** keeps them but squeezes them on the bike.
- **`pMesh`** keeps them on the cooler with the right setting, and flattens them on the bike.
- **`snappyHexMesh`**, with the settings we used, kept all ten on 17 to 29 % of the cooler and on under 1 % of the bike. Where
  layers do not fit, it takes them away.

<figure class="pic"><img src="{{ '/images/stokesmesh/motorbike-layers.webp' | relative_url }}" alt="Two motorbikes coloured by layers. With snappyHexMesh most is grey, with none, and the rest red, with one or a few. With StokesMesh nearly all is amber, with all ten, and small grey patches sit at the footpeg, fork and exhausts." width="1800" height="860">
<figcaption>Ten layers asked for on OpenFOAM’s own motorbike. Grey has none, red has one, amber has all ten.</figcaption></figure>

## Three things layers can do

<figure class="pic"><img src="{{ '/images/stokesmesh/layers-corner.webp' | relative_url }}" alt="Three drawings of layers in a corner: they stop before it, they flatten into it, or they go round it." width="1800" height="640" loading="lazy">
<figcaption>A drawing, not a mesh.</figcaption></figure>

snappyHexMesh does the first. When a stack would make bad cells, it is taken away, so the layers stop, step down and start again.
Most of StokesMesh’s methods do the third.

## Round a helmet

<figure class="pic"><img src="{{ '/images/stokesmesh/motorbike-cut.webp' | relative_url }}" alt="A cut through the rider's helmet in four meshes. snappyHexMesh has one to three thick layers with gaps. The StokesMesh meshes have an even band of ten all the way round." width="1800" height="1424" loading="lazy">
<figcaption>The same cut in four meshes. The band on the wall is the layers, dark red at the wall and amber at the top.</figcaption></figure>

This is an easy, smooth shape, and the difference is already there: a few thick layers that come and go, or an even band of ten.

## At the end of a narrow gap

The cooler has 24 curved fins, and the gaps between them close to 0.9 mm. Ten layers are 0.26 mm, so two stacks fit with room to
spare.

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler-layers.webp' | relative_url }}" alt="Three coolers coloured by layers. snappyHexMesh's is patchy, with bare fin edges. StokesMesh's are amber nearly everywhere." width="1800" height="720" loading="lazy">
<figcaption>The edges of the fins are what snappyHexMesh loses first. cartesianMesh loses a thin line where the fins meet the board.</figcaption></figure>

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler-gap.webp' | relative_url }}" alt="The closed end of one gap in six meshes. snappyHexMesh's layers step down to one or none. The five StokesMesh meshes carry ten round the end." width="1800" height="1134" loading="lazy">
<figcaption>The closed end of one gap. StokesMesh’s cartesianMesh keeps its layers and rounds the corners off; the fills keep the corners.</figcaption></figure>

## When they cannot fit

Then we asked for too much: ten layers of 0.52 mm in all, so two stacks need 1.04 mm of a 0.9 mm gap.

<figure class="pic"><img src="{{ '/images/stokesmesh/cooler-squeeze.webp' | relative_url }}" alt="The same gap with layers twice as thick. snappyHexMesh drops layers near the end. StokesMesh's get thinner and keep going round." width="1800" height="716" loading="lazy">
<figcaption>Something has to give. snappyHexMesh drops layers. StokesMesh makes them thinner and keeps ten.</figcaption></figure>

The fills still had all ten on 99.6 % of the metal, with 12 % of it squeezed below four fifths of the height asked for, and
0.25 % below 30 %.

A squeezed layer is still a layer, but its first cell is thinner than you asked for, so look at [y⁺]({{ '/guides/y-plus-first-layer-height.html' | relative_url }}) after a run.

## Where StokesMesh’s layers go flat

<figure class="pic"><img src="{{ '/images/stokesmesh/motorbike-flat.webp' | relative_url }}" alt="The helmet again, in pMesh and tetMesh. pMesh's ten layers are a thin dark line. tetMesh's band changes in thickness." width="1800" height="743" loading="lazy">
<figcaption>The same helmet. pMesh’s ten layers are squashed into the dark line on the wall. tetMesh’s band comes and goes in height.</figcaption></figure>

On the motorbike, `pMesh` pressed its layers below 30 % of the height asked for on 61 % of the surface. Layers that flat are not worth having. `tetMesh` does better,
but three quarters of its surface has squeezed layers.

The row of cells that these methods slice is about half a cell high. When the ten need more, they are squashed. There is
a setting that makes room first, `exactFirstLayerThickness yes;`, and on the cooler it made the difference:

<figure class="pic"><img src="{{ '/images/stokesmesh/grid-squash.webp' | relative_url }}" alt="One gap in three meshes. pMesh as it comes has thin layers. With the exact first height they are twice as thick. tetMesh with the same setting looks alike." width="1800" height="598" loading="lazy">
<figcaption>On the cooler pMesh goes from under half the height asked for to 92 % of it, on average.</figcaption></figure>

## Where the better methods give way

<figure class="pic"><img src="{{ '/images/stokesmesh/motorbike-weak.webp' | relative_url }}" alt="The motorbike's engine close up in two StokesMesh meshes. The poly-hexcore fill has bare grey patches on the exhausts, chain bars and footpeg. cartesianMesh has small red spots and has closed the slim gap between the bars." width="1800" height="860" loading="lazy">
<figcaption>Behind the engine, the hardest place on the bike.</figcaption></figure>

- **The fills leave bare patches** in the tightest corners, 6 to 8 % of the bike: no layers there at all, much as
  snappyHexMesh would do.
- **`cartesianMesh`** has layers nearly everywhere, but squeezes a quarter of them, and it blurs detail:
  slim gaps between the bars are closed and sharp edges are rounded.

## The numbers

<figure class="pic"><img src="{{ '/images/stokesmesh/layers-bars.webp' | relative_url }}" alt="Bars of the share of surface with ten layers at full height, ten squeezed, one to nine, and none, for each method on the motorbike and the cooler." width="1800" height="780" loading="lazy">
<figcaption>Share of the surface. “Squeezed” is under four fifths of the height asked for, “nearly flat” under 30 %.</figcaption></figure>

| Method | Bike: all ten | Bike: cells | Cooler: all ten | Cooler: cells |
|---|---|---|---|---|
| `snappyHexMesh` | 0.1 % | 0.49&nbsp;M | 16.6 % | 1.88&nbsp;M |
| `snappyHexMesh`, easier settings | 0.6 % | 0.49&nbsp;M | 29.3 % | 2.20&nbsp;M |
| StokesMesh `pMesh` | 81.6 % | 0.85&nbsp;M | 94.0 % | 4.57&nbsp;M |
| StokesMesh `tetMesh` | 97.8 % | 2.53&nbsp;M | 91.2 % | 11.29&nbsp;M |
| StokesMesh `cartesianMesh` | 98.4 % | 0.47&nbsp;M | 95.1 % | 1.82&nbsp;M |
| StokesMesh fill, tetrahedra | 93.1 % | 0.83&nbsp;M | 99.99 % | 7.10&nbsp;M |
| StokesMesh fill, hexcore | 93.2 % | 0.92&nbsp;M | 99.99 % | 4.88&nbsp;M |
| StokesMesh fill, polyhedra | 91.0 % | 0.52&nbsp;M | 99.98 % | 2.24&nbsp;M |
| StokesMesh fill, poly-hexcore | 91.0 % | 0.60&nbsp;M | 99.98 % | 2.08&nbsp;M |

The three grid methods, `cartesianMesh`, `tetMesh` and `pMesh`, had the exact first height on for the cooler and not for the bike.

## Which to use

- **Narrow gaps and sharp edges:** a fill, `poly-hexcore` or `polyhedra`. They need the fewest cells of the four.
- **Rough, busy shapes:** `cartesianMesh` first, since it left the least of the bike bare and squeezed less than `tetMesh`.
- **`tetMesh` and `pMesh`:** turn on `exactFirstLayerThickness`, and look at the layers before you trust them.
- **After any of them:** `stokesmesh check`, then `stokesmesh layers-seen`, which counts the layers that are really there.

## What this does not prove

- **This compares layers, not mesh quality.** We are still working on the quality of the motorbike meshes, so run
  `stokesmesh check` on your own mesh before you solve on it.
- **snappyHexMesh can do better than this.** We used Stokes’ settings and one easier set, with an absolute first height
  and a final limit of 75° or 85°. Someone who tunes it for one part, or asks for fewer or thicker layers, will get more.
- **We make StokesMesh**, and we chose the parts and counted the layers. Nobody else has checked the figures yet.
- It is two parts, one run of each setting, and no flow was solved on these meshes. A layer that is there is not yet a right answer.
- All meshes of a part had the same sizes: 20 mm cells and a first layer of 0.4 mm on the bike; 0.3 mm cells and 0.01 mm (0.02 mm
  in the tight case) on the cooler; growth 1.2. The bike was first wrapped into one closed surface, and every method got
  that surface.

## Try it

StokesMesh is free and open source, and comes with
[FoamWin](https://github.com/dhanninacs/foamWin) for Windows. The commands for the surface, the layers and the fill are in
[Filling from a surface mesh](https://github.com/dhanninacs/StokesMesh/blob/main/docs/FILLING.md). An earlier post meshes
[a harder cooler in ten ways]({% post_url 2026-12-27-cpu-cooler-boundary-layers %}), with five layers.

The motorbike is from OpenFOAM’s tutorials. OPENFOAM® is a registered trade mark of OpenCFD Limited, which has not approved or
endorsed this.
