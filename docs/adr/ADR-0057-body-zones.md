# ADR-0057 · Body zones: heat sources, porous zones and rotating zones

**Status:** proposed · 2026-12-15 · (ADR-0022, ADR-0024, ADR-0027, ADR-0042, ADR-0044, ADR-0054, ADR-0055)

## Context

A chip that gives off heat, a filter that resists the flow and a fan that turns are conditions on a
volume, and the set-up had conditions on faces only. OpenFOAM 14 has all three (`heatSource`,
`porosityForce`, MRF), each on a cell zone. The mesh had no zone to give them: **a mesh region is a
body** (ADR-0042), two fluids that touch are refused, and a body that lies in another is meshed as
neither. A porous block or a rotor's volume is not a region of its own: the flow passes through its
faces.

## Decision

1. **A zone is a node under a region**: `/regions/<region>/zones/<name>`, of type `heat_source`,
   `porous_zone` or `rotating_zone`, naming one body. `zone.kinds`, `create`, `set`, `delete`, `list`.
2. **Where the body is decides what the zone covers, and the region tags say where.** A body a
   region holds is a whole mesh region, and the zone covers it. A body **no** region holds is a
   volume inside the region's flow. Nothing else is stored, so the tags, the mesh and the zone cannot
   disagree, and every reader of "which bodies are regions" is right without knowing about zones.
   `zone.create` works it out from the geometry and takes a body that lies in its own region's flow
   out of the region in the same undo step.
3. **An inside zone is a `faceZone` and a `cellZone` of the fluid's own mesh, made by
   snappyHexMesh**, so its faces are snapped onto the body and stay internal. Its triangles that lie
   on the fluid's walls are left out (a zone surface on a wall makes the wall a baffle, ADR-0042);
   the surface is then open and its cells are found by a walk from a point inside, else by the closed
   surface. blockMesh, cfMesh, Gmsh and 2D meshes refuse an inside zone by name.
4. **In a mesh of several regions the zone is folded into its region before the split and written
   as a cell zone of the region's mesh after it** (`stokes_agent/inner_zones.py`): snappyHexMesh gives
   a cell one zone and `splitMeshRegions` makes a region of every zone. The fold takes the host from
   the mesh itself, as the pieces between the regions' walls that hold the zone's body: the host's own
   walk stops at the body, and the walk out of the body names a solid it touches after the fluid.
   Either step failing fails the job.
5. **The power given is the power put in**: `heatSource` with `Q` divides by its own cells' volume.
6. **A porous zone is `d` and `f` along two directions and their normal**, or comes from a measured
   curve (relative least squares, neither coefficient negative, the fit and its worst point shown) or
   from a thin sharp-edged perforated plate's open area (Idelchik, diagram 8-1). The last two are
   worked out when the case is made, from the region's material, so a change of fluid changes them.
7. **A rotating zone is a multiple reference frame** (frozen rotor; the mesh does not move). Every
   no-slip wall whose cells are in it turns (`MRFnoSlip`) unless it is listed as standing still. A wall
   partly in it is refused, because the condition turns a whole patch; a zone with no turning wall is
   refused, because it would do nothing.
8. **Engines are gated by what their sources read** (`stokes/physics/zones/support.py`): OpenFOAM's
   own take all three (heat needs the energy equation); coupledSimpleFoam and gpuSimpleFoam take porous
   zones in one region, and heat sources in the solids of several; the adjoint takes none; Fast mode
   takes none. coupledSimpleFoam ignores an `MRFProperties` file without a word, so this has to be a
   refusal.

## Measured

FoamWin 14 win.19, `tests/engine/test_zones_engine.py` (bodies, zones, mesh and run through the
commands; the GPU rows on an RTX 4000 Ada, by hand with the same test's cases):

| Case | Expected | Got |
|---|---|---|
| Porous block filling a frictionless duct, snappyHexMesh, 13 k cells | 2745.3 Pa, the law at the flow there is | 2740.5 Pa (-0.2 %) |
| The whole duct porous, blockMesh, 5 k cells | 7116.6 Pa | 7165.3 Pa (+0.7 %, the inlet's end effect) |
| Shaft turning in a cylinder, the frame out to half the gap, 57 k cells | `A r + B / r` | mean error 0.6 % of the shaft's speed, largest 3.6 % |
| The same on coupledSimpleFoam, gpuSimpleFoam (SIMPLE) and gpuSimpleFoam (coupled) | 7116.6 Pa | 7164.0, 7168.7, 7164.0 Pa (+0.7 %) |
| Chip of 20 W, smaller than the channel's top, over a porous block that fills the channel, foamMultiRun, 13 k cells | 20 W into the water | 20.001 W |
| The same chip without the block, on coupledSimpleFoam and gpuSimpleFoam | 20 W | 20.000 W on both |
| Slab with uniform heat, both faces held | `q L^2 / 8k` = 12.5 K | 12.5 K, largest error 0.02 % |

**The formulas are to be checked by a person**: the fit and the plate in
`stokes/physics/zones/resistance.py`. The plate's correlation is tested by hand arithmetic only, not
against a measurement.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A `placement` parameter on the zone | Two places to say where a body is, which can disagree; every reader of the region tags would need it |
| Cell zones from `topoSet` after any mesher | A stair-step edge: wrong for a rotating frame, whose edge must be a surface of revolution |
| The porous block as a region of its own with a coupled flow | OpenFOAM couples temperature across regions, not flow |
| Guessing the thickness, axis or directions at run time | A stored value the user sees; `zone.create` fills it from the body's box |

## Consequences

- A body that only **touches** the fluid (a duct cut in three) is refused with the way on: unite the
  fluid bodies and lay the block over them. Meshing touching fluids as one region is not built.
- An inside zone whose body lies on walls and whose flow is in several pieces is refused.
- Nothing checks that a rotating zone is round about its axis; one that is not gives a wrong flow
  through its edge.
- Several regions are still solved steady, so heat that varies in time is not offered.
- **CAD bodies with flat faces now mesh as several regions.** A face of two triangles was judged by
  their two centres: a chip in the middle of a channel's top was refused ("shares no wall"), and two
  equal boxes face to face got no interface and stopped the solver. Such faces are cut along the
  other body first (`stokes/mesh/wall_cuts.py`), and a few large triangles count as a wall by their
  area (`conjugate.WALL_SHARE`). Finely tessellated bodies are read as before.
- Left: anisotropic resistance from two curves, porous heat transfer and conductivity, time-varying
  power.

## Addendum, 2026-12-26: a sliding mesh

`motion: sliding` on a rotating zone turns the zone's cells instead of its frame, so blades pass what stands beside them. It is
OpenFOAM 14's non-conformal coupling (`stokes/compile/of14/sliding.py`, from the tutorials `mixerVessel2D` and `propeller`).

- **Before the solve, in its own copy of the mesh**: `createBaffles` on the zone's face zone, `splitBaffles`,
  `createNonConformalCouples`, then the decomposition. The kept mesh is the frozen rotor's, so changing the motion does not
  mesh again. The agent takes the three programs with pinned arguments, and loads `libpointMeshMovers` itself: a case file still may
  not name a library.
- **Taken only where it was solved**: the OpenFOAM 14 incompressible engine, one region, a transient run, one sliding zone.
  Everything else is refused by name. The body is to be round about its axis, as for a frozen rotor.
- **Results.** The surfaces that are drawn come from the mesh, once. The field artifact says how far the mesh had turned, and the
  viewport and `results.*` turn a blade's surface with it. An end wall lies partly in the rotor and covers the same place at every
  angle, so its values are taken at the drawn points from the nearest three of the run's (`stokes_agent/turned.py`). Slices and
  iso-surfaces are cut from the mesh where it is.

**Checked.** Water between a turning shaft and a casing against the exact profile, across the zone's edge, after 46 degrees: mean
error 1.5 % of the shaft's speed at 2 mm cells, on one core and on four (the frozen rotor has 0.6 % at 1 mm). A paddle turned by
45 degrees is where it should be, with the fastest water at its tips.

**Known limit.** The solver treats part of the viscous stress explicitly, so in slow viscous flow a step much longer than a small
cell's diffusion time (`h^2 / nu`) grows without bound: 0.5 s on 1 mm cells of water did, 0.2 s on 2 mm cells did not. The time
step is the user's.

## Addendum, 2026-12-26: heat exchangers

A fourth kind, `heat_exchanger`: a core that heats or cools the flow by its conductance UA, spread evenly over the flow's volume in the
body. It is OpenFOAM's `heatTransfer` source, partly implicit; the agent loads its library. The strength is given as UA, or as an
effectiveness at a rated flow, from which UA = -ln(1 - e) m cp. Its pressure drop is a porous zone on the same body.

- **The other side has one temperature.** That is right for a fluid that boils or condenses or whose flow is large, and says too much
  heat for the rest. A core with both flows meshed is a case of several regions instead.
- **`effectivenessHeatExchanger` was tried first and is not used.** It spreads the heat by each cell's temperature below the warmest in
  the core, so a flow that starts at one temperature divides nothing by nothing and the energy is not a number from the first step.
- The flow's volume is the body's, less the share outside the flow, counted on a grid (1 %).

**Checked.** A core of effectiveness 0.6 filling a duct of water, with a porous zone on the same body: the water leaves with +1.0 % of
the law's heat on snappyHexMesh's cells and -0.1 % on structured ones, on one core and on four.

**The other side may change temperature** (the same day). With its flow, its specific heat and this side's flow, the heat is
e Cmin (T_in - t_in), with e from the NTU and the arrangement (crossflow with neither side mixed, or counterflow). The solver still has a
side of one temperature: it is given the conductance that passes the same heat to it. That is exact at the flows entered and needs no
iteration; where this side's flow comes out of the run and differs, enter the one found and run again.
