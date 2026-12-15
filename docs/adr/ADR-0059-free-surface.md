# ADR-0059 · Two fluids with a free surface: the `of14.incompressibleVoF` engine

**Status:** proposed · 2026-12-15 · relies on ADR-0011 (engine catalogue, `solver_settings`),
ADR-0018 (materials), ADR-0022 (boundaries, starting fields), ADR-0023 (monitors), ADR-0026
(iso-surfaces), ADR-0052 (the last engine added, whose shape this one follows)

## Context

Filling, draining, sloshing, dam breaks, jets into air and drops need two fluids that do not mix and
the surface between them. No engine here solved more than one fluid in a region. FoamWin 14 ships
OpenFOAM 14's `incompressibleVoF` solver module (volume of fluid: one velocity, one pressure and the
volume fraction of one fluid, kept sharp by interface compression) and `setFields`.

## Decision

1. **One engine, `of14.incompressibleVoF`**, `foamRun -solver incompressibleVoF`: always transient,
   laminar, constant densities and viscosities, one region, the pressure on the CPU. The writer is
   `stokes/compile/of14/vof.py`, its checks and the fill `vof_setup.py`.
2. **The second fluid belongs to the region** (`second_material`), beside `surface_tension`
   (0.072 N/m by default: water against air at 25 degC, IAPWS R1-76) and `contact_angle` (90 degrees;
   a wall may have its own). **Which fluid is the heavier is read from the densities**, never asked.
   OpenFOAM's phases are always `heavy` and `light`, so the field is `alpha.heavy` whatever the
   materials are called and renaming one does not make a run stale.
3. **What is filled at the start** is a level along gravity, a box, sphere or cylinder in the
   vocabulary of a mesh refinement (`refinements.shape_of`), a body of the model, or nothing. Either
   fluid may be the one inside. `setFields` fills the cells whose centre is inside, as a step of its
   own before any decomposition; the agent pins it to **no argument**. A resumed run and one started
   from another free-surface run skip the step, because the surface is already there.
4. **Openings say which fluid comes in**: `phase_fraction` at inlets (1: the heavier) and
   `backflow_phase_fraction` at pressure outlets (0: the lighter). An opening holds its static
   pressure where the flow leaves and its total pressure where it comes back (`prghTotalPressure`), the
   same on every face: an outlet well below the surface needs the pressure of the liquid outside it.
5. **`fluids.free_surface` is the one press**: it sets the region's values, the engine, a transient run
   with an adaptive step and gravity when there is none (9.81 m/s2 down y, the viewport's vertical)
   in one undo step. `fluids.status` answers the fluids by name and the filled shape in metres,
   which is what the viewport outlines, so the picture before the run is what the solver is given.
6. **The step adapts to three limits**: `maxCo` (0.5), `maxAlphaCo` near the surface
   (`max_surface_courant`, 0.5), and the explicit surface tension's own, sqrt((rho1 + rho2) dx3 /
   (4 pi sigma)) (Brackbill, Kothe and Zemach 1992), as `maxDeltaT`. Without the last a drop at rest,
   which has no Courant number, lets the step grow without end.
7. **Volume conservation is always monitored.** Two ordinary monitors nobody asks for, the heavier
   fluid's volume and its outflow (`alphaPhi.heavy`, the solver's own flux), give `run.phase_volume`
   the change that no opening explains; the cards say it in words ("water volume changed 0.02 %").
8. **Results**: `alpha.heavy` is an ordinary field ("Share of water"), the free surface is its
   iso-surface at 0.5, and `results.liquid_level` reads its height on the vertical through a point
   (off a plane cut) or how far up a wall it reaches. A monitor may follow `liquid_level` at a point
   (`interfaceHeight`) and `phase_fraction`. **The viewport's iso-surface now follows the time shown**:
   it was cut once and stayed when the time moved, on every transient run.
9. **Refused by name**: steady, energy, species, perfect gas and Boussinesq, turbulence, several
   regions, the GPU pressure solvers (and by their own lists the GPU and coupled engines), a
   non-Newtonian fluid, potential flow or the inlets as the start, zero gravity, equal densities,
   mass-flow outlets and devices, and a pressure that varies in time.

## What was measured (FoamWin 14 win.19, 2026-12-15)

All built, run and read through Stokes' commands; 2D, one cell thick, water and air at 300 K.

| Case | Expected | Got |
|---|---|---|
| Closed tank at rest, 100 x 100 mm, 1,681 cells, 2 s | rho g h over the tank for the level the cells hold (48.78 mm): 465.41 Pa | 465.42 Pa; greatest speed 1.4 mm/s, level from 1.25 s on, 1.1 mm/s at 2 s; volume unchanged |
| Dam break, a = 57.15 mm, n2 = 2, a/20 cells | front against T, Martin and Moyce (1952), Table 2 | -2 to +5 % in T from Z = 1.67 to 5.00, times aligned at Z = 1.44 as the authors did |
| The same, a/40 cells, 4 ranks | the same | -2 to +5 %: the mesh is not what is left |
| Static drop, R = 10 mm, sigma 0.072 N/m, R/20 cells | sigma / R = 7.20 Pa | **10 to 18 % low** (12 % on average after 0.03 s), with spurious currents up to 0.25 m/s |
| The same, R/40 cells | the same | 10 to 15 % low, spurious currents up to 0.39 m/s |
| Meniscus, 30 mm wide, contact angle 45 deg | rise at the wall sqrt(2 sigma (1 - sin 45) / (rho g)) = 2.08 mm (wide tank) | sloshes between 1.2 and 2.9 mm, 2.0 mm on average over 0.6 s |
| Tank filled from the side, 3 ranks, stopped and resumed | the inflow | volume agrees to 1e-5 % across the stop |

- **The dam break's numbers are the printed table's**, not digitised from a figure (Phil. Trans. R.
  Soc. A 244, p. 317, the column of means for a = 2 1/4 in; transcribed from the scanned page, to be
  checked by a person). At Z = 1.11, before the alignment point, the two differ by 0.3 in T (70 %):
  the paper does not know when its dam gave way, which is why it aligns the records. The raw computed
  front, from the instant of release, is 0.16 to 0.36 in T ahead of the table from Z = 1.44 on. The computed front
  is 6 % faster than the measured one between Z = 2.11 and 5.00.
- **The static drop is a known weakness of the method**, not of this case: the surface tension is made
  from the gradient of a smeared fraction, whose curvature does not converge, so refining the mesh does
  not help and the currents grow. Eight variants were run (explicit MULES, PLIC and MPLIC reconstruction,
  a quarter and a tenth of the step); none was better than 12 % and PLIC and MPLIC were worse
  (16 to 17 %). Where surface tension drives the flow (small drops, capillary rise) read pressures and
  slow velocities with that in mind; where gravity or inertia does, it does not matter.
- **The level is filled to whole cells**: the tank asked for 50 mm and got 48.78 (41 cells). The
  readings give the level there is.

## Alternatives considered

| Alternative | Why not |
|---|---|
| `internalField { type zonal; ... }` in `0/alpha`, as version 14's own tutorials now do | No extra step, but the field file at time zero then holds a rule and not values, so the first frame of every result cannot be read by the viewer. |
| Phases named after the materials (`alpha.water`) | A name from a project file would reach dictionaries, file names and every reader of a result, and a rename would change the run's basis. The label is kept in the run's record. |
| A second region for the second fluid | Two regions are two meshes with a wall between them; here the surface moves through one mesh. |
| Asking which fluid is the heavier | The densities already say it, and a wrong answer would fill the tank upside down. |
| `rho` per cell for the dynamic pressure and wall forces after a run | The solver does not write `rho`; a force monitor evaluated while solving uses its own field and is right, so `results.forces` refuses and says so. |

## Consequences

- `setFields` is on the agent's allow-list, run with FoamWin's generic patch fields (`SPLITTERS`): a
  wall's `contactAngle` is in the solver's library, which `setFields` does not load.
- Starting from another run takes a dimensionless field now: version 14 writes `dimensions [];`, which
  `start_fields` read as "other units" and left alone, so the second run began empty (measured).
- A resumed transient run whose last step stopped just short of the end time reads "done": the solver's
  own `End` counts.
- **Open:** turbulence (kOmegaSST and k-epsilon build in this solver; none is validated here), an inlet
  partly filled to a height (`variableHeightFlowRate`), outlets below the surface with a hydrostatic
  pressure, more than two fluids, phase change, cavitation, and a pressure level pinned in the gas of a
  closed tank (it is pinned at cell 0, so only differences mean something there).
