# ADR-0052 · Species transport and combustion: the `of14.multicomponentFluid` engine

**Status:** proposed · 2026-12-05 · relies on ADR-0011 (engine catalogue, `solver_settings`),
ADR-0018 (materials: Cantera in the worker process), ADR-0022 (boundaries), ADR-0024 (runs, results
and fields), ADR-0027 (energy: the `of14.fluid` gas path this engine extends)

## Context

`docs/00-open-questions.md` F1 put species in v1.5 and ADR-0018 slice 5 deferred mixtures. The owner
asked for species transport and combustion to be wired through the GUI from setup to results.
FoamWin 14 runs it: OpenFOAM 14's `multicomponentFluid` solver, its laminar and EDC reaction models,
the `seulex` stiff ODE solver and `chemkinToFoam` all ship in it. They were measured on FoamWin 14
(the session of 2026-12-05):

- The one-step and premixed flames are bit-identical to Linux.
- GRI-Mech 3.0 is within the ODE tolerance of Linux once FoamWin takes `exp`, `log` and `pow` from
  the Windows UCRT (FoamWin `perf/ucrt-math`). Before that, chemistry ran 4.9x slower than on Linux.

**A mechanism is the data a reacting case needs:** species, NASA-7 thermo, transport and reactions.
OpenFOAM's tutorials carry mechanisms, but the repository may hold no OpenFOAM content
(`tools/check_no_foam_content.py`). Cantera (BSD-3, already a dependency of the materials worker)
ships GRI-Mech 3.0 (`gri30.yaml`, 53 species, 325 reactions) and a hydrogen-oxygen subset
(`h2o2.yaml`, 10 species, 29 reactions). It reads any YAML mechanism a user has and writes CHEMKIN
(`Solution.write_chemkin`).

## Decision

1. **One engine, `of14.multicomponentFluid`** ("OpenFOAM 14 · Species and combustion").
   - It is `foamRun -solver multicomponentFluid` on an ideal-gas mixture: `hePsiThermo`,
     `multicomponentMixture`, `janaf` thermo, `sutherland` transport and `sensibleEnthalpy`.
   - Gravity is zero, as on `of14.fluid`'s gas path.
   - It accepts laminar and the RAS models. It always solves energy: the settings' `energy` switch
     is implied.
   - The writer is `of14.fluid`'s gas path with a `species` block on the snapshot. Without that block
     the fluid writer's output is byte-identical, so earlier runs keep their basis.
2. **The mechanism is chosen, not typed.** `solver_settings.mechanism` is one of:
   - `gri30`: Cantera's GRI-Mech 3.0, for methane and natural gas.
   - `h2o2`: Cantera's hydrogen-oxygen mechanism.
   - `file`: a Cantera YAML file the user names in `mechanism_file`. The path must resolve inside
     the project folder or the user's home; at most 4 MiB is read.

   Every source is converted in the materials worker, the only process that imports Cantera:
   - Cantera writes CHEMKIN.
   - Stokes rewrites the CHEMKIN into the dialect `chemkinToFoam` reads:
     - no `!` comments;
     - `THERMO ALL` with the default temperatures right-justified in 3F10;
     - upper-case element symbols;
     - `MOLES`.
   - It fits Sutherland's law per species to Cantera's pure-species viscosity over 300 to 2500 K
     (worst deviation 4.7 % on GRI-Mech).
   - The result (species, molar masses, element and reaction counts, the three files' text and
     their SHA-256) is cached per source and file stamp.
3. **`chemkinToFoam` runs on the engine as the case's first step.** It reads
   `constant/chemkin/{chem.inp,therm.dat,transport}` and writes `constant/reactions` and
   `constant/thermo`, which `physicalProperties` and `chemistryProperties` include. The agent allows
   it with exactly those five arguments and nothing else.

   **Verified (2026-12-05):** the converted GRI-Mech reactions, swapped into FoamWin's
   `counterFlowFlame2D_GRI` with its own thermo and transport, matched the shipped mechanism within
   0.18 % of each field's range after 20 steps. With Stokes's per-species Sutherland transport the
   flame differs by up to 17 % of the CH4 range, because the tutorial gives every species one
   air-like viscosity. That is a transport model choice, and Stokes's per-species fit is the more
   faithful one.
4. **Settings** (`solver_settings`, used only by this engine):
   - `reactions` (on: finite-rate chemistry; off: inert mixing).
   - `combustion_model` (`laminar`: the cell's own kinetics; `EDC`: the eddy-dissipation concept,
     RAS only).
   - `inert_specie` (default `N2`).
   - `composition_basis` (`mass` or `mole`).
   - `initial_composition` (default `O2: 0.233, N2: 0.767`).
   - `initial_temperature` (zero takes the material's reference temperature). A flame needs a hot
     start or a hot inlet to ignite.
5. **A composition is text with a closed grammar:** `NAME: number` pairs separated by commas or
   semicolons, where a name is one of the mechanism's species.
   - Fractions are non-negative and are normalised to sum to one; a sum off by more than 1 % is
     refused rather than silently rescaled.
   - Mole fractions become mass fractions with the mechanism's molar masses.
   - The parser is `stokes.physics.species.composition`.
6. **Boundaries:**
   - Inlets take `composition`, which is empty for the initial composition.
   - Pressure outlets take `backflow_composition`.
   - Walls and constraints are `zeroGradient` or the constraint.
   - Every species with a non-zero value anywhere gets its own `0/<species>`; the rest are
     `0/Ydefault`.
7. **Results:**
   - The residual parser folds the species' `Solving for` rows into one `Yi` series ("Species,
     max") when the step names its species (`parse_params.species`), so a 53-species log is one
     line rather than 53.
   - `extract` reads `U`, `p`, `T` and each species field of a `multicomponentFluid` job. Species
     fields are listed in the results catalogue's "Species" group as "CH4 mass fraction" and so on
     (symbol `Y_CH4`), dimensionless.
   - `T` keeps its legend.
8. **Temperatures stay inside the mechanism's thermo range.** OpenFOAM clips the JANAF
   polynomials outside `Tlow..Thigh` and warns on every cell of every step. Measured: a hydrogen
   flame with 293 K inlets against h2o2's 300 K floor wrote 64 MiB of log in 2.4 ms of flow time
   and the agent stopped it. So:
   - the converted thermo lowers each species' `Tlow` by 10 K (`LOW_MARGIN`) in the file
     OpenFOAM reads, so round-off undershoot at an inlet on the floor stays silent (the NASA low
     polynomial is smooth across 10 K);
   - the mechanism reports the range OpenFOAM will read (`temperature_range`: GRI-Mech 290 to
     3000 K, h2o2 290 to 3500 K), and the writer refuses an initial, inlet, outlet or wall
     temperature outside it, naming the setting.
9. **The GUI** (web): choosing the engine shows a "Species and combustion" settings section
   (mechanism with its species, reaction count and temperature range from `species.mechanism`;
   the file field only for a file mechanism) and hides the energy switch, density model and molar
   mass the engine fixes. Inlets show a composition box beside their temperature, in the guided
   Boundaries card and in Details; an outlet's backflow composition is under Advanced. The
   residual plot labels `Yi` "Species (max)". A bad composition reaches the Run card as the
   check's finding ("the composition of 'fuel': 'CH4' is not a species of this mechanism").
   With the engine chosen, the mechanism (and its file), the combustion model, the initial
   composition and the initial temperature are Basic fields of the run page, beside the engine and
   the flow model: the run cannot be set up without them, and they had sat under Advanced. The
   setup check's "needs physics" row names species transport only for an inlet whose composition
   is set (an empty one is the initial mixture), and the species engine counts as solving energy.
   Boundary pressures stay gauge, relative to the operating pressure, as for every engine.

**Verified end to end (2026-12-05):** `tests/engine/test_species_counterflow_engine.py` builds a
20 x 20 mm planar box through the commands (hydrogen at x min, air at x max, 0.1 m/s and 300 K,
pressure outlets on the y sides, 0.5 mm blockMesh), starts from air at 2000 K with h2o2, and runs
`run.start` on native FoamWin: `chemkinToFoam`, then `multicomponentFluid` to 0.005 s (1,755 steps,
2 min 36 s). The flame holds at 2,359 K with H2O up to 0.250 and OH up to 0.0096; the `Yi`
residual, the species fields and their "Species" variables reach `run.residuals`, `run.fields` and
`results.variables`. The same case built, run and inspected in the app gives the same.
That first run set the outlets to "1e5 Pa", read as gauge, so they sat 1 bar above the operating
pressure (2 bar absolute); the figures above are from it. With the outlets at 0 Pa gauge the same
test passes in 15 s, the larger time steps no longer held back by the pressure transient.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Convert Cantera reactions to OpenFOAM dictionaries in Python | Every reaction type (three-body, Lindemann, Troe, SRI, PLOG, explicit reverse, orders) would be re-implemented and re-verified. `chemkinToFoam` already does it and was verified above. |
| Ship OpenFOAM's tutorial mechanisms | OpenFOAM content in the repository (Non-negotiable 1, `check_no_foam_content`). |
| A built-in one-step methane mechanism | The published one-step rate sets carry fractional or negative orders that are singular at zero concentration in OpenFOAM's form. GRI-Mech is exact and, with the UCRT fix, fast enough on 2D cases (72 s for the 4,000-cell counter-flow flame to 0.02 s). Deferred, with TDAC. |
| One Sutherland viscosity for every species | It is what the tutorial does, but hydrogen's viscosity is half of air's. |

## Consequences

- A reacting run needs the engine's `chemkinToFoam` (every FoamWin and Linux OpenFOAM 14 has it).
- A GRI-Mech run is chemistry-bound: about 97 % of the time is the per-cell ODE solve.
  `parallel` helps almost linearly (8 ranks: 18.6 s to 3.3 s).
- **Known gap:** the wall shear stress is not derived for this engine (its `physicalProperties`
  carries no single `mu`).
- **Open:** TDAC, a one-step global mechanism, species-specific Lewis numbers, radiation, a
  spark or patch ignition (now a hot start or a hot inlet), and surface reactions.

## Addendum (2026-12-06): a reacting run's step is capped

A reacting run whose step adapts writes `maxDeltaT 2e-5` (`species.REACTING_MAX_DELTA_T`); the species run basis carries `species/2`, so earlier reacting runs read stale. The Courant limit alone let a hydrogen swirl burner at a tenth of its speeds grow its step to 1e-4 s at Co 0.8, and the operator-split chemistry overshot to 6200 K on the first such step (over the 3500 K thermo table, which filled the agent's log limit); 8.5e-5 s ran, and so did a run held near 3.5e-5 s by Co 0.25. OpenFOAM's flame tutorials hold their step down with a low `maxCo` (counterFlowFlame2D 0.4, reverseBurner 0.2, aachenBomb 0.1); the cap does the same without overriding the user's Courant number. Inert mixing, a fixed step and a steady run are unchanged.
