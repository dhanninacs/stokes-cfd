# Fast mode turbulence, plan 3: Spalart-Allmaras RANS, and Fast mode following the solve's turbulence model

Date: 2026-11-25. Repository: the private development repository. ADR: `docs/adr/ADR-0047-fast-mode-gpu-preview.md` (addendum 4's
"OpenFOAM 14 options" table: "RANS SpalartAllmaras: can carry, deferred, first of the RANS models: one
transported scalar and the wall distance, which the implicit field gives exactly; the eddy viscosity goes into
the relaxation time"; and "Today Fast mode does not read the solve's turbulence model at all ... mapping the
model's name onto the table above, with the refusals, comes with the first RANS model").

Depends on plan 2 (wall function) being merged: build on that branch's state.

## Why

The LES closures resolve eddies the preview's grid cannot hold; a RANS model gives a steady mean field that a
coarse lattice can carry, which is what a preview of a turbulent duct or exchanger should show. And the preview
should follow the model the user set for the solve (laminar, realizable k-epsilon, k-omega SST), instead of its
own unrelated setting.

## Part A: Spalart-Allmaras on the lattice

- **Model:** the standard SA one-equation model (Spalart & Allmaras 1994, "A one-equation turbulence model for
  aerodynamic flows", La Recherche Aerospatiale 1; the NASA Turbulence Modeling Resource's "SA" page is the
  reference for the exact form and constants; use the "SA-noft2" or standard form and say which). Transported
  scalar nu~ with production, destruction (needs the wall distance d), diffusion and the cb2 term.
- **Discretisation:** finite volumes on the lattice's cells, the pattern the temperature step uses (addendum 2,
  `stokes/fast/zones.py`, the energy step in `stokes/fast/wgsl.py`): advection by the cell velocities, explicit in
  time on the lattice's clock with sub-cycling or an implicit source treatment if the destruction term is stiff
  near walls (state what is needed for stability, measured).
- **Wall distance d:** from the implicit field (`|phi| / |grad phi|` or a true distance where the field is a
  distance); state the error on the duct and pipe against the exact distance. Boundary values: nu~ = 0 at walls,
  inlet nu~ = 3 to 5 nu (state), zero gradient at outlets.
- **Eddy viscosity into the collision:** nu_t = nu~ f_v1 adds to nu in the relaxation time, as the LES closures
  already do. With the plan 2 wall function on the wall cells.
- **Option:** `turbulence: "spalart_allmaras"` (beside the closures in `stokes/fast/lattice.py` `CLOSURES`, or a
  separate RANS flag if that is cleaner: decide and say why), through the API, status, schema doc and panel.

## Part B: follow the solve's model

- Read the solve's turbulence model as `stokes/engines/turbulence.py` / the physics nodes define it (the same
  path `stokes/api/fast_inputs.py` uses to read materials and boundaries).
- Map, with `turbulence: "auto"`: laminar -> laminar lattice (today's cell-Reynolds rule still raises the LES if
  the lattice cannot hold it, and says so); any RANS model (realizable k-epsilon, k-omega SST, k-omega, SA) ->
  Spalart-Allmaras with the wall function, the status naming both ("the solve uses k-omega SST; the preview runs
  Spalart-Allmaras"); LES in the solve -> the LES closure. Refused models (Reynolds-stress, v2f, DES family) ->
  the preview runs SA and says it is not the solve's model. A hand-chosen `turbulence` still wins.
- The panel shows the mapping in one line.

## Tests

- Unit: SA source terms in numpy against hand-worked values; f_v1, f_w at known points; the wall distance on a
  duct and a pipe.
- GPU: turbulent pipe and square duct at Re 20,000 and 50,000 (plan 1's harness when it is on `windows`):
  f and Nu with SA + wall function against Petukhov / Gnielinski, in the plan's results, beside the LES rows.
  Laminar controls unchanged. A case whose solve is k-omega SST previews with SA and the status says so.
- All existing Fast tests pass.

## Deliverables

SA end to end, the mapping, tests, `docs/plans/FAST-TURB-3-SPALART-ALLMARAS.md` (this plan plus Decisions and
Results), an ADR-0047 addendum paragraph (and the options table updated), `docs/engineering/fast-schema.md`,
a CHANGELOG line.

## Done means

SA runs stably on the four turbulent cases; its friction is within 10 % of Petukhov on the pipe at fidelity 4
(or the plan states the measured error and what limits it); the preview follows the solve's model; all gates
pass (Python and web, as plan 2 lists).

## Adjustments to this plan (from what plans 1 and 2 found; 2026-11-26)

- The plan's Re 20,000 and 50,000 cannot run under the shipped `RE_CELL_MAX` (200: at most Re 19,200 at fidelity 5, and
  fidelity 5 is 96 cells across). The cases run are Re 5,000 at fidelity 2 and 4 and Re 10,000 at fidelity 4, the
  Reynolds numbers plan 1's harness can run. `RE_CELL_MAX` is not raised (decision 11).
- "Within 10 % of Petukhov at fidelity 4" is a target, not a gate: the measured error is reported (Results).
- The wall treatment of SA is plan 2's wall function (`wall_model`), with SA's `nu~ = 0` at the wall replaced near
  walls consistently with it (decision 6).
- Part B maps every RANS model to Spalart-Allmaras (the status naming both); laminar to laminar; LES to its closure; a
  hand-chosen `turbulence` wins.

## Decisions (2026-11-26)

1. **SA is a value of `turbulence`, beside the LES closures** (`CLOSURES["spalart_allmaras"] = 4`), not a separate RANS flag.
   Why: it is one setting for the user, it takes the same turbulent branch of the step (the regularised collision with an
   eddy viscosity in the relaxation time), the same wall model and the same status fields; what differs is that its eddy
   viscosity is a transported field and not a local function of the populations or of the velocity gradient. The
   transported field is solved by its own pipeline (`stokes/fast/sa.py`), as the temperature is.
2. **Form and constants: the standard Spalart-Allmaras model with no trip term** (`ft2` absent, which the NASA Turbulence
   Modeling Resource calls SA-noft2), with the vorticity as the deformation measure: `Dn/Dt = cb1 S~ n - cw1 fw (n/d)^2 +
   (1/sigma)(div((nu + n) grad n) + cb2 |grad n|^2)`, `nu_t = n fv1`, `cb1 0.1355, cb2 0.622, sigma 2/3, cv1 7.1, cw2 0.3,
   cw3 2, kappa 0.41`, `cw1 = cb1/kappa^2 + (1 + cb2)/sigma`. **Source: read** in Wilcox, Turbulence Modeling for CFD, 3rd
   ed., equations 4.24 to 4.30 (local corpus, PDF page 136), cross-checked against Ansys Fluent's theory guide section 4.2
   (read, PDF pages 93 to 96: the same structure; its constants are in an image that was not legible in the corpus).
   Spalart and Allmaras 1994 itself was not read. **From memory, not read:** the limiter `S~ >= 0.3 S` (the OpenFOAM form, `Cs = 0.3`; it is not Fluent's
   `cv2`/`cv3` limiter, which was not used), `r <= 10`, and the free-stream value 3 to 5 nu (the NASA TMR page was unreachable: a certificate
   error). The modified (strain plus rotation) `S` of Fluent's section 4.2.4 is not used.
3. **Discretisation**: finite volumes on the lattice's cells, the temperature step's pattern: advection by the cell
   velocities (second order, van Leer's limiter, between cells of one fluid), the six faces' diffusion, the `cb2` term from
   central differences, explicit on the lattice's clock, one SA step after each flow step; the vorticity from the
   neighbours' velocities as the WALE closure takes its gradient. The variable is stored as `chi - 3` (`chi = n / nu`), so
   a buffer cleared to zero is the whole lattice at the inlet's value and a zone's own viscosity needs no conversion; the
   eddy viscosity goes to the `mean` buffer (the shear-improved closure's stress mean, unused here), where the flow step
   reads it (`te = t0 + 3 nu_t`) and the temperature step reads it too. The flow step gained no binding.
4. **Stability measures** (the explicit step is stable by construction where the cell Reynolds number lets the flow step
   be): the destruction is implicit (`n_new = rest / (1 + cw1 fw n / d^2)`), so a cell near a wall cannot go negative
   however stiff it is; `n` is held in `[0, 0.04]` lattice units (the explicit diffusion `(nu + n)/sigma` in six
   directions is stable to `nu + n <= 1/9`); the production's rate `S~` is capped at 0.5 per step; `S~` has the floor in
   decision 2. The largest eddy viscosity measured is a small fraction of the cap (a pipe at Re 5,000: about 15 nu on the plateau, 17 nu at most anywhere, against a
   cap of 125 nu; asserted by `test_the_model_stays_bounded...`). **What was tried and did not stabilise the flow step on
   a duct**: see Findings.
5. **Wall distance** `d = |phi| / max(|grad phi|, 1)` in cells from the implicit field (central differences over one
   cell; the gradient's length is held to at least 1: across a crease of a distance field, as on a square duct's
   diagonals, the central difference reads 0.71 and the distance came out 1.41 times too large, and on a pipe's axis it reads
   0), computed once per classification on the GPU. **Error against the exact distance** (`tests/test_fast_sa_gpu.py`, every
   fluid cell of a mid section): 0.0000 cells on the 10 mm pipe and the 10 mm square duct at fidelity 2 and 3 (the fields
   are distances). **It is exact only on those two**: for any other field (a lattice's sheet, a blend) it is `|phi|` over a
   gradient length held to at least 1, a lower bound of the distance that under-predicts the eddy viscosity there. For a field that is not a distance: twice a distance is still exact next to a wall, half of a distance
   gives half (a lower bound), and at the medial planes of a scaled field the distance is up to twice too large. A first
   version with the gradient's length floored at 0.5 read 14 % high at the pipe's axis and 41 % high on the duct's
   diagonals.
6. **The wall treatment, with plan 2's wall function in force** (the default for a turbulent preview): a cell with a wall
   link is not solved. Its `nu~` is `kappa y+ nu` (`chi = kappa y+`), the log layer's `n = kappa u_tau y`, where `y+ =
   (u y / nu) / u+` from the cell's speed `u`, its distance `y` and Spalding's law (the same `u+` the flow step takes its
   wall viscosity from, `spaldingUplus`); the tangential velocity is taken as the cell's speed. The flow step's wall cell
   takes Spalding's effective viscosity in place of `nu + nu_t` as before, so in the log layer the two agree (`nu_t = n fv1
   -> kappa u_tau y`), and in the sublayer `chi` is small and `fv1` smaller still, so the eddy viscosity vanishes without any
   switch. **Decision 37 holds**: one formula at every wall cell, nothing computes a laminar and a turbulent wall result
   and selects one per location (a test asserts the shader has no `y+` threshold and no laminar branch). The cells beyond
   the wall cells are solved with the wall cells' values as their neighbours. Ansys Fluent's theory guide (section 4.2.7,
   read) describes the same idea in words (it "blends ... from their viscous sublayer formulation to the corresponding
   logarithmic layer values depending on y+"); Ponsin and Lozano 2025 (arXiv:2506.03905) could be read only as an
   abstract here, so what is built is derived here, not taken from it. **Without the wall model** (`wall_model: off`, or
   dropped) the wall is `n = 0` on the face half a cell away, the model's own condition for a resolved wall.
7. **Inlet and outlet**: a cell next to an inlet holds `chi = 3` (the start state is the same everywhere); next to an
   outlet there is no gradient (an outflow takes the cell's own value). The field restarts at the inlet's value on a warm
   start (it is not carried from the coarse lattice).
8. **The temperature gets an eddy diffusivity** `nu_t / Pr_t` with `Pr_t = 0.85` (the usual Reynolds-analogy default;
   Fluent's theory guide section 4.2.8 states the analogy, the number is recalled), between two cells of one fluid only,
   held below 0.15 lattice units so the explicit step stays stable. A thermal wall face keeps the molecular conductivity
   (no thermal wall function, as plan 2's decision 6). Without it the temperature saw the model only through the velocity.
9. **Part B, following the solve** (`stokes/fast/following.py`; the case reads `/solver/settings`' `turbulence`):
   `turbulence: auto` maps laminar to the lattice's own rule (laminar, or the LES where the cells cannot hold the flow);
   every RANS model (the kEpsilon family, the kOmega family, kOmegaSST and its variants, qZeta, SpalartAllmaras itself) to
   Spalart-Allmaras with the wall model, the status naming both ("the solve uses kOmegaSST; the preview runs
   Spalart-Allmaras"); the models addendum 4's table refuses (LRR, SSG, v2f, kkLOmega, DeardorffDiffStress and the DES
   family) to Spalart-Allmaras too, saying it is not the solve's model; LES Smagorinsky and WALE to their closure and the
   other LES models to the lattice's own. A `turbulence` chosen by hand wins. The status has `following` (`solve_model`,
   `closure`, `same`, `refused`, `note`, `active`) and the panel one line.
10. **Fallbacks for a run that follows the solve** (`stokes.fast.health.sa_fallback` and `guard_response`, `closure_note`,
    warning `fast.sa_off`): the first recovery of a runaway drops Spalart-Allmaras for the LES closure. A guard that holds the flow
    for ten frames is answered, as for a restrictive core, by halving the lattice speed first; Spalart-Allmaras is dropped only
    if the guard still holds at the lowered speed, and the wall function (decision 36's drop) only after Spalart-Allmaras went.
    After a drop `following` reports the closure actually run (`same` false, a note saying SA went unstable), so it agrees with
    `closure_note`. Why: a flat-walled duct (Findings) went unstable with SA, and with the LES plus the wall function, and
    halving the lattice speed does not change the cell Reynolds number. A model asked for by name is the caller's choice and
    is not overridden. **The final state can be worse than the plain LES** (Results: duct Re 5,000, fidelity 4, f +117 % against
    +18 %) and costs a runaway and a restart.
11. **`RE_CELL_MAX` is not raised, for SA or otherwise.** SA's eddy viscosity does not keep the relaxation time off its
    limit where it matters, in the wall layer (0.6 to 3.5 nu in the first two cells of a pipe at Re 5,000), and pipes at
    cell Reynolds numbers of 417 to 1,562 with the cap lifted were not usable (Results).

### Results (RTX 4000 Ada, shared with other work; air, Pr 0.71, 10 mm pipe and 10 x 10 mm duct)

**The pinned case** (pipe, Re 5,000, fidelity 2, 20 D long, read 10 to 18 D from a uniform inlet, so a developing-flow
figure; the plan-1 baseline's case; two runs each, `tests/test_fast_validation.py`):

| Model | Darcy f (vs Petukhov 0.0386) | Nu (vs Gnielinski 16.8) | halves of the sections differ (f) |
|---|---|---|---|
| LES (`auto` = Smagorinsky), wall function off (the plan-1 baseline) | 0.1230, 0.1215 (+218 %, +215 %) | 31.9, 31.8 (+90 %, +89 %) | 4 %, 8 % |
| LES, wall function on (the shipped default, `wall_model auto`) | 0.0681, 0.0654 (+76 %, +69 %) | 36.2, 37.3 (+116 %, +123 %) | 20 %, 25 % |
| Spalart-Allmaras, wall function on | 0.0547, 0.0548 (+42 %, +42 %) | 26.1, 26.1 (+56 %, +56 %) | 5 %, 11 % |
| Spalart-Allmaras, wall function off | 0.0593, 0.0582 (+54 %, +51 %) | 25.4, 26.1 (+52 %, +56 %) | 5 %, 9 % |

The merged default put the wall function on every wall cell, which moved the plan-1 baseline (the pinned test failed on the halves
differing 27 %). The baseline is now pinned with `wall_model="off"` and the shipped default and SA have pins of their own.
**This contradicts addendum 6's "with the shipped cap the wall function changes little"**: at y+ 5.4 (cell Reynolds number 156) it
takes the LES's friction error from +215 % to +70 %, and it makes the LES noisy (halves 20 to 25 % apart).

**The plan-1 table's cases** (40 D, read at 20 to 37 D; `python -m tests.fast_validation sweep ...`; "lost" is a run whose
frames are not a reading: its figures come from a run that ran away, and are shown only to say so). Re 20,000 and 50,000 cannot be
asked (the cell Reynolds limit; plan 1).

| Case | Fidelity (cell Re, y+) | LES, wall off (plan 1) | LES, wall function on | Spalart-Allmaras (by name) | Following a solve set to kOmegaSST (`auto`) |
|---|---|---|---|---|---|
| pipe Re 5,000 | 2 (156, 5.4) | f +210 %, Nu +73 % | f +65 %, Nu +87 % | **f +32 %, Nu +46 %** | the same run as SA: f +32 %, Nu +46 % |
| pipe Re 5,000 | 4 (78, 2.7) | f +83 %, Nu +50 % | not run | **f +32 %, Nu +48 %** | (SA, as by name; not run) |
| pipe Re 10,000 | 4 (156, 4.9) | f +107 %, Nu +36 % | not run | **lost** (f +929 %, imbalance 60 % rms) | SA dropped, then the wall function: f +106 %, Nu +35 % (the LES row) |
| duct Re 5,000 | 2 (156, 5.4) | f +69 %, Nu -30 % | unstable (f +302 %, guard 229,000 cells) | **lost** (guard 60,000 cells, halves 466 %) | SA, then the wall function dropped: f +69 %, Nu -32 % |
| duct Re 5,000 | 4 (78, 2.7) | f +18 %, Nu -8 % | not run | lost (the run did not finish in an hour) | SA dropped, wall function kept: f +117 %, Nu +22 % |
| duct Re 10,000 | 4 (156, 4.9) | f +40 %, Nu -27 % | not run | not run | SA, then the wall function dropped: f +50 %, Nu -27 % |

Reading these. **On the pipe SA is the best the preview has**: +32 % at fidelity 2 and again at 4 (f 0.0509 at both), where the LES
reads +210 % and +83 %, and the wall function on the LES gets to +65 %. It is not within 10 % of Petukhov (the plan's target, not a
gate): the sections are 20 to 37 D from a uniform inlet (about 25 D to develop), the first cell is at y+ 2.7 to 5.4, and the
wall function at those y+ is the sublayer's own (its viscosity ratio is about 1), so the wall shear is the bounce-back's. Its
Nusselt number is +46 % to +48 %, as the friction is: no thermal wall function, and the Reynolds analogy carries the friction
error across. **On the square duct SA does not run** at cell Reynolds numbers of 78 and 156 (below), so a preview that follows
a RANS solve gets the LES, with the status saying so; the duct's figures are then the LES's own (and the LES with the wall
function, which plan 2 did not try on a duct, is unstable on it). **Pipe at Re 10,000 from rest at fidelity 4** (no coarse
pass to start from: fidelity 2 and 3 are refused at that Reynolds number) is lost with SA at the same cell Reynolds number as
the pipe that ran.

**Wall distance against the exact distance** (every fluid cell of a mid section, 10 mm pipe and duct, fidelity 2 and 3):
largest error 0.0000 cells (the fields are distances). With the first version (the gradient's length floored at 0.5 only) the
pipe's axis read 14 % high and the duct's diagonals 41 % high.

**Findings (the square duct).** SA's first cells next to a flat wall carry almost no eddy viscosity (0.0 to 0.4 nu in the first
cell, up to 9.5 nu in the second), and the lattice there is at a cell Reynolds number of 78 to 156 (tau 0.5001 to 0.5010): speeds of
three to six times the inlet's appear in the cells next to the walls (first at the corners, 3 to 6 cells from the inlet, as the
inlet ramp ends), the guard holds hundreds of thousands of cell updates and the run is lost. The LES's strain-based eddy
viscosity holds these cells; SA's does not. Duct at fidelity 2 across Reynolds number (SA, wall function on, 20 D):
Re 1,500 (cell Re 47) reads f +21 % and runs; Re 2,500 (78) +201 % with 46,000 cells held; Re 3,500 (109) +669 %; Re 5,000 (156)
lost. The pipe at the same fidelity does not do this: Re 2,500 +69 %, 3,500 +41 %, 5,000 +32 %, 8,000 (fidelity 3, cell Re 167) +47 %.
**What was tried and did not work** (duct, Re 5,000, fidelity 2, one run each unless said): a viscosity floor of a cell
Reynolds number of 30 (total viscosity at least `U dx / 30` in every cell): the duct runs, f +420 %, and the pipe reads f +226 %
(2.4 times worse than without it; at a floor of 100 the duct still failed); the same floor in the cells away from walls only: the
duct is lost, the pipe unchanged (+32 % to +46 %); a Smagorinsky minimum in the wall cells (or in every cell): the duct runs at f
+430 % and +400 %, the pipe +154 %; the inlet value 10 in place of 3: lost, f +923 %; an inlet ramp of 8,000 and of 25,000 steps in
place of 2,000: lost, guard 470,000 and 340,000 cell updates; a run of eight flow-through times at the floor: f +433 %, the same
state, so not a transient. Any viscosity that stabilises the wall cells is a viscosity that sets the wall friction at this
resolution (y+ of 5 at the first cell); **none of them was kept**. The fallbacks (decision 43) are the measure shipped.

**The cell Reynolds limit (decision 44).** Pipe with SA and the cap lifted (one run each, wall function on, Re 20,000 at
fidelity 2 and 3 and Re 50,000 at fidelity 2, cell Reynolds numbers 625, 417 and 1,562): f +1,021 %, -70 % and +798 %, guard
holding 20,000, 240,000 and 4,000 cell updates, imbalance 44 to 68 % rms: none is a reading. SA does not keep the
relaxation time off its limit where it matters, in the wall layer: the pipe at Re 5,000 has 0.6 nu in the first cell and 3.5 nu in
the second (the plateau, about 15 nu, is in the core; 17 nu is the largest anywhere). The cap is not raised.

**The fallback is not a cure on the flat-walled duct.** Its final state can be worse than the plain LES (duct Re 5,000, fidelity 4: f +117 % of Petukhov's against the plain LES's +18 % with the wall function off, because the run ends with the wall function still on), and it costs a runaway and a restart from rest before it gets there. What it buys is a valid frame where SA alone gives none; for a duct, asking for the LES by name with `wall_model off` reads closer.

**Not done, and why.** The eddy viscosity is not shown as a field in the plane (no one asked; the buffer is there). A thermal
wall function (plan 2's decision 6 stands). Carrying the eddy viscosity across a warm start (it restarts at the inlet's
value). SA on the square duct at fidelity 5 (cells 52 across at Re 5,000; about an hour a run, not run). The LES with the wall
function at fidelity 4 (not run). SA's trip term, the strain-and-rotation production, curvature correction. A fix for the
LES with the wall function on a flat-walled duct (found, not fixed; the fallback drops the wall function only after SA was dropped, so
a hand-chosen LES keeps plan 2's behaviour). GPU memory: SA adds 12 bytes a cell (two `chi` buffers and the distance) to the
108, and the cell cap (the populations' binding) does not count it.
