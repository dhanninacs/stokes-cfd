# Fast mode turbulence, plan 1: validate the turbulent preview against published correlations

Date: 2026-11-25. Repository: the private development repository. ADR: `docs/adr/ADR-0047-fast-mode-gpu-preview.md`
(read its addenda 1 to 5 first, above all addendum 4's closure tables and "The OpenFOAM 14 options" table).

## Why

Fast mode's turbulent preview (an LES closure on a coarse D3Q19 lattice: `auto` = shear-improved below a cell
Reynolds number of 30, Smagorinsky above; `wale` and `vreman` by hand) has only been judged for stability and
noise. No turbulent case has been compared with a published friction factor or Nusselt number. Plans 2 (wall
function) and 3 (Spalart-Allmaras) need a yardstick to show they improve anything. This plan builds it and
records today's numbers as the baseline.

## Cases (public, synthetic geometry only; never a company geometry)

| Case | Geometry | Reynolds numbers (hydraulic diameter, bulk speed) | Reference |
|---|---|---|---|
| Turbulent pipe | round pipe, D = 10 mm, L >= 40 D (read over the last half) | 10,000, 20,000, 50,000 | Darcy f: Petukhov `f = (0.790 ln Re - 1.64)^-2`; Blasius `0.316 Re^-0.25` (Re < 1e5) for comparison. Nu (Pr = 0.7 and water ~6): Gnielinski `Nu = (f/8)(Re-1000)Pr / (1 + 12.7 sqrt(f/8)(Pr^(2/3)-1))` |
| Turbulent square duct | 10 x 10 mm, L >= 40 Dh | 10,000, 20,000, 50,000 | Same correlations on the hydraulic diameter (state the known ~10 % square-duct deviation) |
| Laminar control | the square duct and pipe at Re 300 | | fRe 14.227 (square, Shah & London) and 16 (pipe): must stay within today's +0.33 % / +0.08 % |

Fluid: air (nu 1.516e-5 m2/s, rho 1.204) and water (nu 1.0e-6), so the inlet speed is what the Reynolds number
asks. Heat: walls at a fixed temperature, inlet colder, `thermal` on (the temperature step exists, ADR addendum 2).

The developing length matters: friction and Nu are read where the flow is developed (state how that was judged:
the wall shear or the pressure gradient constant along the reading window to 2 %). A periodic duct is not
available, so the length is the cost; say what fidelity and length each case used and why.

## What to build

1. `tests/fast_validation/` (or `scripts/fast_validation.py` if a test is the wrong shape for a minutes-long GPU
   run): a harness that builds each case with the existing implicit primitives (`implicit_primitive` box /
   cylinder through `Session.execute`, as `tests/test_fast_gpu.py` and `tests/test_fast_round4_gpu.py` do), runs
   Fast mode to steady (or a stated averaging window for a turbulent preview that never reports steady), and
   reads: pressure gradient -> Darcy f; wall heat flux and bulk temperature -> Nu. Reuse the reductions the
   existing GPU tests use; add a helper only where none exists.
2. Average turbulent frames over a window (the preview never settles): state the window in flow-through times.
3. A results table for every case x closure (`auto`, `smagorinsky`, `shear_improved`, `wale`, `vreman`) x
   fidelity (at least 2 and 4): f and Nu against the correlation in %, cell Reynolds number, y+ of the first
   cell (estimate from the correlation's wall shear), runtime.
4. One fast `gpu`-marked pytest (under ~60 s) that pins the baseline of ONE turbulent case (pipe, Re 20,000,
   `auto`, fidelity 2) to a tolerance band around today's measured error, so plans 2 and 3 cannot silently
   regress it, plus the laminar controls. Mark the long sweep `slow` and `gpu`.

## Deliverables

- The harness, the fast regression test, and `docs/plans/FAST-TURB-1-VALIDATION.md` (this plan) with a
  "Results (baseline)" section holding the table, what limits each number, and the y+ of the first cell.
- An ADR-0047 addendum 6 paragraph: "Turbulent accuracy, measured" with the baseline table.
- No change to the solver's numerics in this plan. If a bug is found, record it, do not fix it here.

## Done means

- The table exists for every case and closure listed (or each gap is stated with its reason).
- The fast regression test and the laminar controls pass.
- Gates: `ruff check . && ruff format --check .`, `mypy stokes`, `pytest -q tests/test_fast*` (and the new tests),
  `python tools/check_forbidden_imports.py`, `python tools/check_ip.py`. No CHANGELOG line (not user-visible),
  unless a user-visible fix is made.

## Results (baseline), 2026-11-25

Measured on the RTX 4000 Ada with the harness in `tests/fast_validation/` (`python -m tests.fast_validation
sweep`; the table is its `report`). Another agent used the GPU throughout, so the seconds mean nothing; the
accuracy does not depend on them. Cases are built as `FastCase` directly with the implicit `box` and
`cylinder` fields, as `tests/test_fast_gpu.py` does (not through `Session.execute`, which needs the
implicit mesher and OCP for tagging; the solver sees the same case).

### What was measured and how

- Pipe D = 10 mm and square duct 10 x 10 mm, both 400 mm (40 D) long, uniform inlet, outlet at the far end;
  air (nu 1.516e-5, Pr 0.71) and water (nu 1e-6, Pr 6.98); walls at 350 K, inlet 300 K, `thermal` on.
- Eight cross-sections between 0.5 L and 0.92 L (20 D to 37 D). The display plane is moved from section to
  section, one per frame, so every section is sampled across the whole window (16 to 50 frames per section at
  fidelity 2, up to 520 at fidelity 4). Darcy f = 2 D (-dp/dx) / U^2 from the line through the
  sections' area-mean kinematic pressures; Nu = Re Pr/4 * D * (-d ln(Tw - Tb)/dx) from the mixing-cup
  temperature Tb = sum(Ux T)/sum(Ux) of the time-averaged sections. "Nu mean" is the length-averaged Nu from
  the outlet's mixing-cup temperature and the log-mean difference, against Gnielinski times (1 + (D/L)^(2/3)).
- Windows (a flow-through is L/U, 25,600 lattice steps at fidelity 2 and 51,200 at fidelity 4): fidelity 2,
  2.0 flow-throughs of warm-up then 1.5 read; fidelity 4 at Re 5,000, warm-started from the coarse pass
  (the product's default) 1.0 then 1.0 read; fidelity 4 at Re 10,000 (no coarse pass: fidelity 2 and 3 are
  refused, so the run starts on the fine lattice) 2.0 then 1.0.
- "Developed" was judged as the plan asks: f and Nu read over each half of the sections. The two halves differ by
  1 to 8 % (column "halves differ"; the Vreman duct at fidelity 2, 13 % and 40 %, is unsettled), so **the 2 % criterion is met by only a few rows**: the uniform inlet's
  development (about 25 D at these Reynolds numbers) and a window of one or two flow-throughs both limit it.
- `auto` is Smagorinsky at every cell Reynolds number run here (all above 30), so the plan's `smagorinsky` and
  `auto` columns are the same simulation and one row stands for both (the "(used)" columns say which).
- Reference: Petukhov f and Gnielinski Nu for the pipe; the square duct is read on its hydraulic diameter
  against the same correlations (a known deviation of about 10 %, so a duct figure within +-10 % of zero is no
  better than that). y+ is the first cell's centre (dx/2 from the wall) with the wall shear velocity from
  Petukhov's f; with the measured f it is up to 1.8 times larger (`y_plus_measured` in the JSON).

### The Reynolds numbers the plan names cannot be run

A cell Reynolds number is the Reynolds number over the cells across the duct, whatever its size, and the
lattice refuses a preview above 200 (`RE_CELL_MAX`). The finest fidelity has 96 cells across, so the highest
Reynolds number the product takes is 19,200: **Re 20,000 and 50,000 are refused at every fidelity** (pinned by
`test_the_cell_reynolds_limit_caps_a_turbulent_preview_below_twenty_thousand`), and Re 10,000 needs fidelity 4
(a fidelity-2 request is raised to it by the runner; the table's "(used)" column). The sweep therefore runs
Re 5,000 (fidelity 2 and 4) and Re 10,000 (fidelity 4). I did not lift `RE_CELL_MAX` to look at Re 20,000
and 50,000 (that is not today's product, and the numbers would be outside the lattice's measured range).
The regression test pins Re 5,000 at fidelity 2 instead of the plan's Re 20,000.

### Table

| Shape | Fluid | Re | Closure (used) | Fidelity (used) | Cell Re | y+ first cell | f | f vs Petukhov | f vs Blasius | f halves differ | Nu | Nu vs Gnielinski | Nu halves differ | Nu mean vs Gnielinski | s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pipe | air (Pr 0.71) | 5000 | auto (smagorinsky) | 2 (2) | 156 | 5.4 | 0.1199 | +210.4 % | +219.0 % | 2.6 % | 29.0 | +72.8 % | 4.4 % | +59.7 % | 122 |
| pipe | air (Pr 0.71) | 5000 | shear_improved (shear_improved) | 2 (2) | 156 | 5.4 | 0.0646 | +67.2 % | +71.9 % | 2.2 % | 31.0 | +85.1 % | 4.4 % | +75.8 % | 71 |
| pipe | air (Pr 0.71) | 5000 | wale (wale) | 2 (2) | 156 | 5.4 | 0.0584 | +51.1 % | +55.3 % | 1.0 % | 30.7 | +83.0 % | 1.6 % | +70.9 % | 131 |
| pipe | air (Pr 0.71) | 5000 | vreman (vreman) | 2 (2) | 156 | 5.4 | 0.0646 | +67.3 % | +72.0 % | 1.7 % | 31.5 | +87.8 % | 0.3 % | +75.3 % | 138 |
| pipe | water (Pr 6.98) | 5000 | auto (smagorinsky) | 2 (2) | 156 | 5.4 | 0.1182 | +206.0 % | +214.4 % | 2.7 % | 80.9 | +100.6 % | 3.1 % | +86.0 % | 126 |
| duct | air (Pr 0.71) | 5000 | auto (smagorinsky) | 2 (2) | 156 | 5.4 | 0.0654 | +69.3 % | +74.0 % | 2.2 % | 11.8 | -29.9 % | 8.1 % | -32.7 % | 229 |
| duct | air (Pr 0.71) | 5000 | shear_improved (shear_improved) | 2 (2) | 156 | 5.4 | 0.0815 | +111.0 % | +116.8 % | 2.9 % | 16.1 | -3.9 % | 5.0 % | -5.0 % | 179 |
| duct | air (Pr 0.71) | 5000 | wale (wale) | 2 (2) | 156 | 5.4 | 0.0850 | +120.1 % | +126.2 % | 3.0 % | 16.7 | -0.2 % | 7.2 % | -4.1 % | 168 |
| duct | air (Pr 0.71) | 5000 | vreman (vreman) | 2 (2) | 156 | 5.4 | 0.0476 | +23.3 % | +26.8 % | 12.6 % | 12.7 | -24.2 % | 39.7 % | -39.9 % | 163 |
| duct | water (Pr 6.98) | 5000 | auto (smagorinsky) | 2 (2) | 156 | 5.4 | 0.0646 | +67.2 % | +71.8 % | 6.2 % | 37.8 | -6.3 % | 2.2 % | -13.1 % | 200 |
| pipe | air (Pr 0.71) | 5000 | auto (smagorinsky) | 4 (4) | 78 | 2.7 | 0.0707 | +83.0 % | +88.1 % | 2.7 % | 25.1 | +49.7 % | 1.0 % | +36.6 % | 774 |
| pipe | air (Pr 0.71) | 10000 | auto (smagorinsky) | 4 (4) | 156 | 4.9 | 0.0652 | +107.2 % | +106.4 % | 3.9 % | 41.0 | +36.2 % | 2.5 % | +21.9 % | 890 |
| duct | air (Pr 0.71) | 5000 | auto (smagorinsky) | 4 (4) | 78 | 2.7 | 0.0456 | +18.1 % | +21.3 % | 5.9 % | 15.3 | -8.4 % | 7.2 % | -23.7 % | 879 |
| duct | air (Pr 0.71) | 10000 | auto (smagorinsky) | 4 (4) | 156 | 4.9 | 0.0441 | +40.0 % | +39.4 % | 2.0 % | 22.0 | -26.9 % | 2.6 % | -31.8 % | 1211 |
| pipe | water (Pr 6.98) | 10000 | auto (smagorinsky) | 4 (4) | 156 | 4.9 | 0.0654 | +107.7 % | +106.9 % | 3.7 % | 130.1 | +63.8 % | 2.0 % | +47.8 % | 1009 |
| duct | water (Pr 6.98) | 10000 | auto (smagorinsky) | 4 (4) | 156 | 4.9 | 0.0435 | +38.0 % | +37.5 % | 2.0 % | 71.4 | -10.0 % | 4.1 % | -17.7 % | 1528 |

Seconds are wall time on the shared GPU. Fidelity 3 and 5, and the closures other than `auto` at fidelity 4,
were not run: 13 to 25 minutes each at fidelity 4 under contention. Re 10,000 at fidelity 2 does not exist,
see above. Water stands for Pr 7, air for Pr 0.71.

Laminar controls (Re 300, `auto` = shear-improved, no temperature, 40 D, same sections):

| Shape | Fidelity | fRe | Reference | Error | Halves differ |
|---|---|---|---|---|---|
| square duct | 2 | 14.342 | 14.227 | +0.81 % | 1.0 % |
| pipe | 2 | 16.059 | 16 | +0.37 % | 0.4 % |

These are not the addendum's +0.33 % and +0.08 %. Why they differ is not established here (the addendum does not
state where it read the gradient; a hypothesis is the reading position and window). **Part of every laminar figure
here is entrance bias**: laminar flow at Re 300 is developed only after about 0.06 Re D = 18 D, and the sections lie
20 D to 37 D from the inlet (15 D to 28 D in the fast test), so these are regression figures of a developing-flow
reading, not a measure of the closure's laminar bias alone. The fast test pins fidelity 1 over 30 D instead, for
time (duct +2.33 %, pipe +1.61 %, 11 to 17 s each).

### What the numbers say, and what limits them

1. **Friction is wrong by large, resolution-dependent amounts.** Pipe, Re 5,000, fidelity 2: plain Smagorinsky
   +210 %, shear-improved and Vreman +67 %, WALE +51 %; at fidelity 4 Smagorinsky +83 %, at Re 10,000 +107 %. The
   square duct reads +18 % to +120 % (the one Vreman figure, +23 %, is not settled: its pressure swings 180 % over
   the window and its halves differ 13 %; treat it as an outlier). The duct and the pipe differ by a factor of 2
   to 3 at the same cell Reynolds number, which the correlations' own error (about 10 %) cannot explain.
2. **Nusselt number is wrong in sign as well as size**: the pipe reads +36 % to +101 %, the duct -30 % to
   0 %. The Prandtl number moves it (pipe, Re 10,000, fidelity 4: air +36 %, water +64 %).
3. **Wall resolution**: the first cell centre is at y+ 2.7 to 5.4 by the correlation's wall shear (up to 9.6 by the
   measured), so the viscous sublayer is not resolved at fidelity 2 and barely at 4, and there is no wall
   function. I found no turbulent (eddy) diffusivity in the temperature step: it reads each zone's molecular
   conductivity (`stokes/fast/wgsl.py`, `thermal_shader`), so the temperature sees the closure only through the
   velocity. Both are consistent with the errors above; this plan does not separate them.
4. **Envelope**: Re <= 200 x cells across (above). Cell Reynolds number 156 at Re 5,000 / fidelity 2 and
   10,000 / fidelity 4, 78 at Re 5,000 / fidelity 4.
5. **Not fully developed**: the halves differ 1 to 8 % (the Vreman duct 13 % and 40 %); a 40 D duct with a uniform inlet is only just developed
   from 20 D on. The mean-Nu column (entrance included) shows the same errors.
6. **Run-to-run scatter** of the pinned case is 0.5 % in f and 1 % in Nu (two repeats), small against every error above.

### Bugs and limits found (recorded, not fixed)

- **The run-away rule failed this long turbulent start-up** (fixed 2026-12-24, ADR-0047 addendum 5: the rule now
  tells a ringing that dies away; what follows is as found). Pinned configuration: air, pipe 40 D, Re 5,000,
  fidelity 2 (cell Reynolds number 156), no warm start. As shipped the run ends in `fast.unstable` (reason
  `imbalance`) after two restarts at half the lattice speed (`details.restarts` is 2; asserted by
  the test of that day, now `test_a_long_turbulent_start_that_rings_is_not_taken_for_a_runaway`). Evidence from the same case with the rule's
  imbalance limit lifted (`Spec.lift_health`, this process only): the outflow overshoots the inflow by 67 % after
  the inlets' ramp (`imbalance_overshoot_max` 0.672; earlier probes saw +60 to +80 %), the guard idle (`guard_max`
  0), no NaN, and the run then settles to 0.2 % rms imbalance in the read window (`imbalance_rms` 0.0019, one
  re-run of the sweep's pipe row). The start-up is an acoustic ring that decays over about two flow-throughs.
  Addendum 5's `settling()` deliberately treats a swing through balance as an oscillating runaway, so the rule
  doing this is by design; the finding is that it fails this start-up, which settles without help. The square duct
  at the same Reynolds number and fidelity was also lost in probe runs (with and without the temperature), but no
  test pins it. Because the lifted rule also disables the balance checks inside `unstable`, `unstable_frames == 0`
  says nothing about balance in the pinned tests; they assert `imbalance_rms < 0.05` instead.
- The runner's `fidelity` argument is a floor, not the fidelity run (Re 10,000 at 2 runs at 4); the status says
  which (`grid.fidelity`).

### Regression tests

`tests/test_fast_validation.py`: the pinned turbulent baseline (pipe, Re 5,000, `auto`, fidelity 2, 20 D, air:
f 0.123 to 0.125, Nu 31 to 32, y+ 5.4; bands +-8 %; **developing-flow regression figures, not a comparison with
Petukhov**: its sections are 10 D to 18 D from the inlet, so the comparison is the 40 D table's +210 % and +73 %), the two laminar controls, the
run-away rule as found, and pure tests of the correlations, the case builder and the Reynolds envelope.
`tests/test_fast_validation_sweep.py` is the long sweep (`gpu`, `slow`, as are the three long tests above; set `STOKES_FAST_SWEEP=<file>`).
