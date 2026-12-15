# ADR-0058 · Thermal radiation in the gas: P1 and fvDOM on of14.fluid

**Status:** accepted · 2026-12-15 · (relies on ADR-0022, ADR-0027, ADR-0042)

## Context

With surfaces hundreds of degrees apart, or in still air, radiation carries as much heat as convection or
more, and Stokes solved none of it. OpenFOAM 14 ships the models (`libradiationModels`: P1, fvDOM, viewFactor),
but three things make them easy to get wrong: the temperature conditions ignore the radiative flux `qr` unless
told to read it, a wall that is not held at a temperature takes `qr` in explicitly and diverges in still air, and
the library is named with `libs`, which the case lint refuses.

## Decision

1. **Where.** `of14.fluid`, one region or several, steady or transient, any flow model and density model it has.
   Every other engine refuses radiation by its own name (`solve.configure`, `solve.check`, `case_for`). Changing to
   such an engine, or turning energy off, turns radiation off.
2. **Settings.** `radiation` (none, P1, fvDOM), `absorption_coefficient` (1/m, 0 is a transparent gas),
   `wall_emissivity`, `radiation_azimuthal` and `radiation_polar` (fvDOM's directions: 4 x azimuthal x polar in 3D,
   4 x azimuthal on a planar 2D mesh), `radiation_interval`, `relax_radiation`. A wall may have its own `emissivity`,
   an opening a `radiation_temperature`, a solid region an `emissivity`, a fluid region its absorption or
   `radiates: false` (a liquid). Openings are black. The gas is grey and does not scatter.
3. **Refused:** P1 with a transparent gas (its diffusion coefficient is 1/(3a); the message names fvDOM); fvDOM with
   an odd number of polar angles; fvDOM with a symmetry plane (a scalar's `symmetry` is zero gradient, so a ray
   passes on and is not mirrored) or a wedge (fvDOM itself stops on one).
4. **An even number of polar angles.** With an odd one the middle band has no z component, and a wall facing z
   emits and receives 9.5 % too little at 5 bands, the count of OpenFOAM's own tutorial (computed from the sum of
   `n . dAve` over the outgoing directions).
5. **Every wall that is not held at a temperature reads `qr`.** Adiabatic, heat-flux and convection walls are written
   as `externalTemperature` with `qr qr`; the fluid side of a conjugate wall as `coupledTemperature` with `qr qr`; the
   other side with `qrNbr qr`, a fluid left out of the radiation included.
6. **The wall's under-relaxation is worked out for each wall** (`stokes.run.radiation`): `0.3 / ((1 + G) interval)`
   with `G = 4 e sigma T^3 delta / k`, T the hottest temperature the set-up can reach, delta half the base cell, k
   the still fluid's conductivity (and the solid's). The answer does not depend on it. `relax_radiation` overrides.
7. **The agent loads the library** (`jobs.wants_radiation`) when a case's `fvModels` has `type radiation;`. The
   lint's function list gains the exact name `wallHeatFlux`.
8. **Results:** incident radiation `G` in the volume; `radiativeHeatFlux` on the surfaces (`-qr`, positive into the
   fluid like `wallHeatFlux`); `results.heat_balance`, from the solver's own face values; the directions' residuals
   fold into one line.
9. **`solve.radiation_advice`** compares `h_r = e sigma (T1 + T2)(T1^2 + T2^2)` at the hottest and coldest
   temperatures set with the usual span of a gas's convection coefficient. It suggests and changes nothing.

## Measured (FoamWin win.19, 2026-12-15)

| Case | Result | Reference |
|---|---|---|
| P1, black plates 1000 / 500 K, a L = 1 and 10, 40 cells | 30,378 and 6,254 W/m² | `sigma dT4 / (1 + 3aL/4)`: within 0.01 % |
| fvDOM, transparent, e = 1/1, 0.8/0.5, 0.3/0.2 | 53,160; 23,627; 7,249 W/m² | `sigma dT4 / (1/e1 + 1/e2 - 1)`: 0.001 % |
| fvDOM, black plates, a L = 1, 2x2, 3x5, 4x8 angles | -5.0, -1.8, -0.9 % | Heaslet and Warming's 0.5532 |
| same, a L = 10 | -10.3, -2.8, -1.3 % | 0.1167 |
| same, a L = 1, 3x5, 10 / 20 / 40 / 80 cells | -1.5, -1.7, -1.8, -1.8 % | the mesh hardly matters, the directions do |
| fvDOM, square cavity, two black and two adiabatic walls, 12 / 24 / 48 directions | -2.2, -0.3, -0.01 % | crossed strings, 0.6844; the cavity's walls sum to zero within 1e-5 |
| Heated duct with openings at their own temperatures, P1 and fvDOM | the gas's heat within 0.01 % of the walls' and openings' | 0.05 % ideal gas, 0.3 % k-omega SST |
| Two gas gaps and a solid, 800 to 300 K | 5,287.8 in, 5,287.7 W/m² out | 5,287.7 by hand |
| same, with the solid's side not reading `qr`; with neither | 10,368 in, 4,804 out; 12,121 in, 3,250 out | the mistake decision 5 prevents |
| The duct through the agent on 2 processes | heat balance closes to 0.03 % | |

Heaslet and Warming's values are quoted from memory of the standard table and are to be checked by a person, as is
every formula and typical value here.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A fixed relaxation of 0.1 | Infinite at iteration 9 in a 600 K air cavity; a value small enough everywhere would crawl elsewhere. |
| `qrRelaxation` on external walls | It relaxes the flux, which starts far from its answer; relaxing the temperature starts from the start field. |
| viewFactor (surface to surface) | Needs `faceAgglomerate` and `viewFactorsGen` as job steps with dictionaries of their own, and covers only what fvDOM does with no absorption. Not tried. |
| A table of surface emissivities | The public tables looked at disagree (polished steel 0.08 to 0.60); none is offered until a source is checked. |
| Radiation on `of14.multicomponentFluid` | Its absorption follows the composition; a constant would be a guess. |

## Consequences

- fvDOM writes one intensity field per direction at every write, so a fine set on a large mesh fills the disk and
  slows the reconstruction of a parallel run.
- With `radiation_interval` above 1 the residual test can pass between two radiation solves.
- In a multi-region run the surface map of `radiativeHeatFlux` is not shown (the merge keeps cell values only); the heat
  balance has every wall, the conjugate ones included.
- A heat source in a solid can take a wall above the hottest temperature set, which decision 6 does not know: lower
  `relax_radiation` then.
