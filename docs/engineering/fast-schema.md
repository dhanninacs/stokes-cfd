# Fast mode: the contract (ADR-0047)

What is built (slice 1) and what clients can rely on. Decisions and their measurements are in
`docs/adr/ADR-0047-fast-mode-gpu-preview.md`.

Fast mode solves the open project's case on the desktop host's GPU (`stokes.fast`, through `wgpu`) on a
lattice of cubic cells, straight from the fluid's implicit field: no mesh. It follows model edits while
it runs. It is a **preview**: nothing it computes is a run, and the engines are what a result rests on.

## What it reads

| From the model | How |
|---|---|
| The bodies | Every body the regions hold, each a zone (`stokes.mesh.conjugate.region_bodies`: fluids first, a body left out of the simulation skipped). Each must be made with Create (`family: implicit`); its field is `body_of(implicit_recipe(...)).field()`, written with `to_text`. Fluids never mix; solids are walls to the flow and conduct heat. |
| The temperature | Solved when the case has more than one body or the solver settings have `energy` on. Specific heat and conductivity are the regions' materials' at their reference temperatures; an inlet's `temperature`; a wall's `thermal` (`adiabatic`, `temperature`, `heat_flux`): a thermal wall where its faces are one plane, else the condition of the rest of its body's outside. |
| Viscosity, density | The region's material at its reference temperature, through `material.evaluate`, as the solve does. |
| Inlets | `velocity_inlet` boundaries on the fluid: `normal` (against `tag.anchor`'s outward normal), `vector` or `components`, as the solve reads them. |
| Outlets | `pressure_outlet` boundaries: the gauge pressure, divided by the density (kinematic). |
| Walls | `wall` with `no_slip`. |
| Anything else | Refused: `fast.unsupported_boundary` names the boundary and its kind. |

Each inlet and outlet must be flat: its tag's triangles (selected as `tag.anchor` selects them) within 2
degrees of one normal and 2 % of the port's size off one plane (area-weighted). A port may face any
direction anywhere; boundary links whose wall crossing lies on its footprint take its condition.

## Commands

| Command | Parameters | Result |
|---|---|---|
| `fast.check` | — | `{available, adapter: {id, name, backend, kind, max_binding, f16, software}, devices: [adapter...], default: "gpu"}`; on a computer with no usable GPU but a software adapter `{available: true, devices, default: "cpu", gpu_error}`; with neither `{available: false, devices, error}`. `devices` lists one entry per device (its best backend: Vulkan or Metal, then Direct3D 12, OpenGL only for a device with no other), GPUs first, the CPU last. Asked once per process; no project needed |
| `fast.start` | `fidelity` (1 to 5, default 2), `axis` (0, 1, 2, or -1 for the automatic plane: the fluid box's shortest side, the default), `offset` (a length such as `"2 [mm]"`, or a number of metres; default the middle), `turbulence` (`auto`, `smagorinsky`, `shear_improved`, `wale`, `vreman`, `spalart_allmaras`), `wall_model` (`auto`, `spalding`, `off`), `warm_start` (default true), `storage` (`f32`, the default, or `f16`), `device` (`gpu`, the default; `cpu`; or one of `fast.check`'s `devices` by `id`) | `{started, fluid, ports, zones, thermal}`; one run per session, a second start restarts |
| `fast.configure` | `fidelity`, `axis`, `offset`, `turbulence`, `wall_model` | the status; `fast.not_running` when none runs |
| `fast.status` | — | `{state, fidelity, warm_start, warming, warmed_from, storage, device, frame, adapter, density, turbulence, wall_model, wall, wall_note, automatic_plane, grid, resolution, tau, dt, les, closure, closure_note, following, cell_reynolds, zones, thermal, error}`; `{state: "off"}` with none |
| `fast.stop` | — | `{stopped}`; also stops a running Confirm |
| `fast.confirm` | `backend` (`auto`, the default: the GPU when a Python with CuPy and nvmath-python is set up, in Settings > Compute (`compute.set_confirm_python`, stored as `preferences.compute.confirm_gpu_python`) or by `STOKES_CONFIRM_GPU_PYTHON`, which wins; else the CPU; `gpu`; `cpu`), `cancel` (stop a running Confirm instead) | `{state: "running", backend, unknowns, fidelity, step}`, or `{stopped}` with `cancel`. ADR-0050: the steady laminar conjugate solve on the running preview's cells, in a worker process. `fast.not_running` with no preview or before its first classification; `fast.invalid` when one is already running, a port no lattice face lies on, or a lattice larger than the backend takes (150,000 unknowns on the CPU, 1.2 million on the GPU) |

`state` is `starting`, `running`, `stopped` or `failed` (with `error: {code, message}`). `fidelity` is
the one asked for and `grid.fidelity` the one the grid has (the same, or higher when the flow is too
fast for the asked-for cells); `grid` is `{nx, ny, nz, cells, fluid_cells, origin, dx, fidelity,
coarsened}`; `density` is the fluid's (kg/m³). `resolution` has `{name, cells, cells_across}` per fluid: the cells across its passages (its hydraulic diameter in cells; a single throat is narrower); below 10 a client should say the preview is under-resolved. None of the commands changes the model, so none is an
undo step.

## Events

| Event | Payload | When |
|---|---|---|
| `fast.frame` | `{step, mlups, dp, dp_pa, inlet_speed, flow_in, flow_out, imbalance, guard, unstable, instability, steady, holding, catching_up, warming, warmed_from, fidelity, fluid_cells, restrictive, geometry_version, axis, plane, vertices, streams, heat_balance}` | at most 10 a second; fewer on a large lattice (sampling a frame takes at most a fifth of the worker's time: about 2 a second at 11 million cells); 4 while holding |
| `fast.warning` | `{code, message}` | an edit that no longer reads; the run stays on the last good case |
| `fast.stopped` | the status | the run ended (stop, failure, project closed or another opened) |
| `fast.confirm` | Confirm's state: while running `{state: "running", backend, unknowns, fidelity, step, change}`; at the end `{state: "done", streams, bodies, comparison, backend, steps, converged, change, unknowns, fluid_cells, seconds, grid, notes, heat_in, heat_out}`, `{state: "stopped"}` or `{state: "failed", error}` | each Picard step, and once at the end |

`fast.status` has the last of these under `confirm` (`{state: "off"}` before any, and again once a new preview starts). Confirm's `streams` are the frame's (`dp` from the mean pressure of the cells next to each port, Pa); `bodies` has `{name, kind, t_max, t_min}` per zone with the temperature; `comparison` has `{stream, figure, preview, confirm, difference}` for `flow`, `dp`, `t_out` and `heat`, `difference` being the preview's less Confirm's over Confirm's; `notes` says where an opening's lattice faces cover far more or less than its area, and that a case set to a turbulence model was solved laminar.

`dp` is the mean inlet pressure minus the mean outlet pressure (kinematic, m²/s²; `dp_pa` times the
density), each the mean over the fluid cells next to the port. `flow_in` and `flow_out` are the volume
flows through the inlets and the outlets (m³/s, summed over the layer of cells next to each port),
`imbalance` is `(flow_out - flow_in) / flow_in`, and `inlet_speed` is `flow_in` over the inlets' area.
`steady` is true once the pressure drop and `flow_out` have each stayed within 1 % over a window of at
least two seconds and half a flow-through in lattice steps. `streams` has one entry per fluid zone, as the Results stage's Streams table: `{name, flow, flow_out, mass_flow, inlets, outlets, dp, t_in, t_out, heat}` (m³/s, kg/s, Pa, K, W; `dp` only with an inlet and an outlet, the last three only with the temperature solved; `t_out` is the outflow's mixing-cup mean and `heat` what the stream gained). `heat_balance` is the sum of the heats, or null. `catching_up` says the flow is steady and the temperature is taking sixteen steps to each of the lattice's. `restrictive` says the lattice speed was lowered because the guard held the flow. `holding` says a steady run is stepping slowly (one batch, then a quarter of a second's wait) until a request or an unsteady frame. `guard` counts the cells the stability guard held in the last tenth of a second. `unstable` says the
frame is **not valid** (ADR-0047 addendum 5): the lattice went NaN, or, once the inlets have ramped and
the flow had three seconds to settle, it shows a sign of a runaway; `instability` names the sign
(`not_finite`, `density` for a port's lattice density more than 0.5 off 1, `guard` for the guard holding
more than 1 % of the cell-steps, `imbalance` for outflow and inflow more than 25 % apart while the guard
holds cells or without dying away, so a core filling with pressure is not one; in a creeping flow, cell
Reynolds number below 1, only both; "" otherwise).
An unstable frame is never `steady` and never part of a steady window. `restrictive` says the lattice runs
at the slower lattice speed. When the guard lowers the lattice speed the flow is kept (2026-12-09): every
velocity and density deviation is rescaled to the new units in place (`Lattice.rescale`) and the run goes
on, with no ramp from rest; it starts from rest only when the lattice never stepped or Spalart-Allmaras
runs. A run that went unstable (NaN, an imbalance) still restarts from rest, its flow not being valid. Dropping
the wall function (a runaway, or the guard still holding) restarts at the full lattice speed: halving it did not
help, the wall function was the cause.

## Routes

| Route | Payload |
|---|---|
| `GET /api/fast/slice?field=` | the mesh the value is drawn on, in transport version 2 (one `mesh` group, face ids 0, metres): the fluid cells' for the flow's values, every body's cells for `T` |
| `GET /api/fast/field?field=` | one value of the plane in the field codec: `U`, `Ux`, `Uy`, `Uz` (m/s), `p` (m²/s², kinematic) or `T` (K; 204 on a case that does not solve it) |

Both carry `X-Fast-Key: <geometry version>:<axis>:<plane>:<mesh>` (`f` the flow's mesh, `t` the temperature's); a mesh held under another key is fetched
again. **204 (no content) when no preview runs or the plane holds no fluid yet**; 400 for an unknown
field. The session token is checked as on every route. The plane's vertices are the fluid cells'
centres and one ring of wall vertices round them (at rest, half a cell towards the fluid from the solid
cells next to it), so the colours reach the walls.

## How a run behaves

- **2D** (ADR-0047 addendum 10): when the mesh settings make the case 2D planar (`mesh.configure
  two_d=planar plane=...`, ADR-0031), the lattice is one cell across the plane and wraps onto itself
  there, so the flow is exactly 2D. The fidelity counts cells across the plane's smaller side (192,
  256, 384, 512, 768), the shown plane is the case's plane, `grid.flat` names the axis across it
  (-1 in 3D), and flows are through the slab's thickness. An axisymmetric case runs in 3D.
- **Fidelity** sets the cells across the fluid box's smallest side (24, 32, 48, 64, 96), within what one
  buffer of the adapter holds (`adapter.max_binding` over 76 bytes a cell, or 38 in 16-bit storage: 28
  and 56 million cells at 2 GiB; never above 64 million). A larger grid is coarsened and
  `grid.coarsened` says so. A cell takes 108 bytes on the GPU (70 in 16-bit storage).
- **Hardware** (`device`, at `fast.start` only; ADR-0047 addendum 9): `gpu` (the default) opens the
  best hardware GPU and never a software adapter; `cpu` runs the same shaders on the processor through
  the operating system's software adapter (Windows: WARP, built in; Linux: Mesa's lavapipe, package
  `mesa-vulkan-drivers`); an adapter's `id` opens that one (an integrated GPU beside a discrete one,
  say). The answers are the same shaders' answers; only the speed differs: about 45 MLUPS on 24 CPU
  threads against 4,500 on an RTX 4000 Ada and about 200 on an Intel UHD 770 (measured 2026-11-26), so
  keep a CPU preview at fidelity 1 or 2. A software adapter has no `shader-f16`, so `f16` runs in `f32`
  there. The status has `device` (as asked) and `adapter` (with `software`).
- **Storage** (`storage`, at `fast.start` only): the populations are one buffer, read and written in
  place (`stokes.fast.inplace`). `f16` keeps them in half precision scaled by 2^15 and computes in 32
  bits; it needs the adapter's `shader-f16` feature (`adapter.f16`), and a run on a GPU without it stays
  in `f32` and says so (`fast.warning`, code `fast.no_f16`). The status has the storage in use. A 16-bit
  store rounds up or down at random, in proportion to where the value lies between its two 16-bit
  neighbours, with a draw of its own at every place on every step (rounded to nearest, a steady duct
  read 2.5 % low); a duct, a pipe, a turned duct and a ball read within 0.02 % of the 32-bit lattice.
  **When 16 bits pay**: for the memory (the cap doubles, a cell takes 70 bytes against 108) and on
  grids of about half a million cells and up, where the lattice is bound by memory traffic (a duct of
  3.6 million cells steps a third faster). On a smaller grid, or with the regularised collision on a
  quarter of a million cells, the rounding's arithmetic makes it slower than 32 bits.
- **The lattice** is D3Q19 with the incompressible equilibrium; two relaxation times while laminar
  (walls exact whatever the viscosity), the regularised collision with the Smagorinsky model as a
  turbulent preview. Below a cell Reynolds number of 0.3 the lattice speed is lowered so the relaxation
  time stays at 1.
- **Stability** follows the cell Reynolds number `U dx / nu`: laminar up to 8 (exact walls); above it, or
  when a laminar lattice needed the guard for ten frames in a row (the flow ran faster somewhere than
  the inlet), the Smagorinsky LES (`les: true`; it reads a laminar duct's friction 5 to 7 % high); above 200, the fidelity is raised on its own, and
  `fast.too_fast_for_fidelity` only when even fidelity 5 is too coarse.
- **Turbulence**: `auto` takes the shear-improved closure up to a cell Reynolds number of 30 (a laminar
  shear gets no eddy viscosity) and plain Smagorinsky above (the smoother at coarse cells). `wale` and
  `vreman` (2026-11-23) take the velocity gradient from the neighbours' velocities and give a laminar
  shear none either, with no running mean: a laminar duct or pipe run as a turbulent preview reads its
  friction within 0.4 % with them (Smagorinsky +5.5 %); above a cell Reynolds number of 30 their flow
  along a duct strays 3 to 7 % at any instant (Smagorinsky 0 to 1.3 %, shear-improved 7 to 9 %), which
  is why `auto` does not take them; they cost 8 to 12 % of the speed.
- **Spalart-Allmaras** (`turbulence: "spalart_allmaras"`, 2026-11-26; ADR-0047 addendum 8): the standard one-equation RANS
  model (no trip term; Wilcox's equations 4.24 to 4.30), its transported variable `nu~` solved on the lattice's
  cells (finite volumes, advection by the cells' velocities, explicit on the lattice's clock, the destruction
  implicit), its eddy viscosity `nu~ fv1` added to the relaxation time as the LES closures' is. The wall distance
  is the implicit field's `|phi| / |grad phi|` (exact on a pipe and a square duct). With the wall model in force
  (the default) a cell with a wall link is not solved: its `nu~` is `kappa y+ nu` from Spalding's law, so the wall
  cell's momentum viscosity (the wall model's) and its eddy viscosity agree in the log layer and the sublayer's is
  nothing; the cells beyond are solved with those values. Without it the wall is `nu~ = 0` half a cell away. The inlet
  holds `nu~ = 3 nu`; the temperature gets an eddy diffusivity `nu_t / 0.85` between cells of one fluid (not at
  a thermal wall). It runs only where the lattice is turbulent (as every closure). `turbulence: "auto"` **follows the
  solve** (below).
- **Following the solve's model** (`turbulence: "auto"`): the case reads `/solver/settings`' `turbulence`. Laminar:
  the lattice's own rule (laminar, or the LES where the cells cannot hold the flow). Every RANS model (kEpsilon family,
  kOmega family, kOmegaSST, SpalartAllmaras itself...): `spalart_allmaras` with the wall model; Reynolds-stress models,
  v2f, kkLOmega and the DES family are refused by the preview, which runs `spalart_allmaras` and says so. LES Smagorinsky and
  WALE: their closure; other LES models: the lattice's own. A `turbulence` chosen by hand wins. The status has `following`
  `{solve_model, closure, same, refused, note, active}`: `note` is the line the panel shows ("the solve uses kOmegaSST;
  the preview runs Spalart-Allmaras"), `active` is false when a closure was chosen by hand.
  **A run that follows the solve drops what ran away, in order**: the first recovery, or the guard still holding the flow at a
  lattice speed already halved for it (a restrictive core is answered by halving the speed first), with Spalart-Allmaras in
  force starts the lattice again from rest with the LES closure (`closure_note`: "Spalart-Allmaras went unstable here; the
  preview runs the LES closure instead", warning `fast.sa_off`; `following` then reports the closure actually run, `same` false and
  a note that says Spalart-Allmaras was dropped), and the same with the wall function (decision 36's drop, `fast.wall_off`)
  before the lattice speed is halved again. The final state can be worse than the plain LES (a flat-walled duct, fidelity 4: +117 % against +18 %). Measured: a flat-walled square duct goes unstable
  with Spalart-Allmaras at the cell Reynolds numbers the LES holds (78 and 156), a pipe at 156 and below is stable at Re
  5,000 but not in every start (Re 10,000, fidelity 4, from rest, was lost); a model asked for by name is not overridden
  and fails as `fast.unstable` if it cannot run.
- **The wall model** (`wall_model`, `auto` by default; `fast.start` and `fast.configure`; ADR-0047 addendum 6):
  Spalding's law of the wall sets the wall cells' effective viscosity of a turbulent preview, so the wall shear is
  the law's where the first cell lies in the buffer or log layer. With the model in force every wall cell takes the same
  formula (it gives the molecular viscosity in the viscous sublayer, so there is no switch by y+ and no laminar and
  turbulent wall result to choose between; ADR-0047 decision 37). `auto` and `spalding` differ only in that a run left to
  `auto` drops it if it goes unstable; `off` never takes it. It is in force only with the LES: a laminar preview
  resolves its walls and keeps them exact whatever is asked. The status has the request (`wall_model`) and
  whether the model is permitted (`wall`: `spalding` or `off`): `spalding` means every wall cell takes it. **With the shipped cell Reynolds
  cap (200) the first cell's y+ is at most about 5 to 10, so its viscosity ratio is about 1.0 to 1.2; measured in addendum 8, it still takes the LES's friction on a pipe at Re 5,000 from +215 % to +70 % of Petukhov's, and the LES with it is unstable on a flat-walled square duct; a pipe at Re 20,000 needs a patched cap.** A run left to `auto` that
  runs away drops the wall function at its first recovery (`wall: "off"`, `wall_note`: "turned off after the run went
  unstable", warning `fast.wall_off`); an explicit `spalding` is not overridden. The temperature's walls are not changed by it.
- **The warm start** (`warm_start`, on unless `fast.start` says false; 2026-11-23): a lattice built while
  another one runs (a fidelity raised or lowered) starts from that one's velocity, pressure and
  temperature, interpolated to its cells, and its inlets do not ramp again. A run asked for at fidelity 4
  or 5 first runs at fidelity 2 until its flow is steady (or eight steady windows have passed), then
  starts the asked-for lattice from it: `warming` is true in the status and the frames meanwhile, `steady`
  is never true while it is, `fidelity` stays the one asked for and `grid.fidelity` the one running. A
  fidelity asked for by hand ends the coarse pass. `warmed_from` (status and frames) is the fidelity of
  the lattice the running one took its flow from, until it is steady or for ten seconds, whichever is sooner; null from rest, and after any restart from rest (a NaN, the hand-over to the LES, a lowered lattice speed the flow could not be kept through). A frame's `fidelity` and `fluid_cells` are those of the grid it was sampled on (`fluid_cells` 0 until they are counted), so a client need not wait for a status to head its lines. It does not help
  where the coarse lattice cannot carry the flow (passages a few cells across) or where the lattice
  speed is then lowered, which starts the lattice from rest again.
- **A seam inside a body is fluid** (2026-11-24, ADR-0047 addendum 5): a union of parts that share a
  face exactly has a field of zero on that face; a cell whose field is within a thousandth of a cell of
  zero is looked at a hundredth of a cell to either side (along each axis and one oblique direction),
  and is inside when both sides are. A true wall through a cell centre is unchanged.
- **A fluid in pieces is refused** (2026-11-24): after every classification each fluid's inlets must
  reach an outlet, and its outlets an inlet, through its own cells (joined by faces and edges, as the
  lattice's links join them); otherwise `fast.invalid` with detail `fast.disconnected`, naming the
  fluid, its pieces, the ports cut off and the fidelity. A start fails; an edit is refused with a
  `fast.warning` and the run stays on the last case; the coarse pass of a warm start that closes a
  throat is skipped and the asked-for fidelity judged instead.
- **A runaway is not reported** (2026-11-24): when at least half of the last 20 judged frames are not
  valid (a NaN at once), the lattice restarts from rest at half the lattice speed and says so
  (`fast.warning`, code `fast.unstable`); after two such restarts, or at the slowest lattice speed, the
  run fails with `fast.unstable` (details: `reason`, `fidelity`, `cell_reynolds`, `tau`,
  `lattice_speed`, `restarts`); at once when halving the speed would not lower the lattice speed (a
  viscous flow's is already held lower). A warm start's coarse pass that runs away is skipped instead. Halving the lattice speed lowers the density swing fourfold but moves tau
  towards 0.5, so it cures a pressure out of range, not a cell Reynolds number too high for the cells.
- **Holding**: a steady run steps slowly so the GPU is the viewport's; any request resumes it.
- **A restrictive core** (throats that run many times the inlet's speed) halves the lattice speed each
  time the guard holds cells, down to 0.004, and takes that much longer to settle. The density is the
  pressure alone and is not capped. Interpolated walls keep each cell's mass.
- **Under-resolved passages** (`resolution` below 10 cells across, or a cell Reynolds number far above 8
  in a throat): the pressure drop of a duct at Re 225 reads +15 to +30 % at 16 cells across and +50 to
  +250 % at 8 and fewer. A gyroid plate exchanger with 1.2 mm throats reads about twice the solved
  pressure drop and three times its duty at fidelity 4; a coarse gyroid core without a throat, +16 % duty.
- **The temperature's accuracy** (2026-11-22): exact for conduction and for passages square to the
  lattice once resolved (a duct's Nu -0.2 %, a counter-flow exchanger +4 % against effectiveness-NTU);
  +7 to +20 % at 16 to 8 cells across; +40 to +60 % in passages at 30 degrees to the lattice at that
  resolution. A fine lattice core's duty is not to be read from the preview (the ADR's second addendum).
- **Edits**: a node event or `geometry.op_done` re-reads the case. The same field and ports keep the
  grid and the flow (a speed or a pressure rewrites the port table only); a new field re-classifies
  the cells in place (new fluid cells start at rest); a new box or fidelity starts again.
- **Inlets ramp** from rest over 2,000 steps after a start, so the start sends no pressure wave. An
  inlet's speed falls to zero at the walls over one cell and is raised elsewhere so that the inlet
  delivers its area times its speed (within 1 % on the ducts and the pipe measured, at any angle).
- **Accuracy measured** (2026-11-22, fidelity 2): square duct fRe -0.05 %, pipe -0.5 %, ducts at 17 to 45
  degrees to the lattice +0.3 to +0.9 %, a slow viscous flow (Re 0.5) -0.07 %.

## Error codes

| Code | When |
|---|---|
| `fast.unavailable` | no `wgpu` package, no adapter, `device: "gpu"` where the only adapter is a software one (`reason: no_gpu`; the message points to the CPU), `device: "cpu"` where there is no software adapter (`reason: no_cpu_adapter`), an adapter without compute shaders (`reason: no_compute`), or `STOKES_FAST_DISABLE` set. `STOKES_FAST_ALLOW_NONCONFORMANT=1` lets wgpu offer a non-conformant Vulkan driver (WSL's Dozen) |
| `fast.invalid` | a fidelity, an axis, an offset, a closure, a storage or a device that cannot be read (an unknown device `id` is refused before the running preview stops); no fluid region; no inlet with a speed; a fluid with an inlet and no outlet (detail `fast.no_outlet`); a fluid whose inlets and outlets the lattice's cells do not join (details `reason: "fast.disconnected"`, `fluid`, `pieces`, `ports`, `fidelity`); more than 16 ports |
| `fast.not_implicit` | an imported body has no closed surface to sample (ADR-0047 addendum 11; imported bodies are otherwise sampled) |
| `fast.reacting_streams` | a reacting case's inlets do not carry exactly two compositions |
| `fast.reacting_solid` | a reacting case has a solid body |
| `fast.unsupported_boundary` | a boundary kind slice 1 does not model (slip wall, symmetry, mass-flow inlet, ...) |
| `fast.port_not_planar` | an inlet or outlet that is not one plane |
| `fast.too_fast_for_fidelity` | the flow is too fast even at fidelity 5 |
| `fast.not_running` | `fast.configure` with no run |
| `fast.confirm_failed` | Confirm's worker failed or was stopped (in `fast.confirm`'s `error`; `details.log` has the end of its error output) |
| `fast.unstable` | the run's state when its lattice ran away and two restarts at a lower lattice speed did not bring it back; also a `fast.warning` code at each restart |

## In the app

The **Fast** button of the top bar (lit while a preview runs; also palette "Open Fast mode") opens the
**Fast mode** panel, which starts and stops the preview, sets the fidelity, the plane (automatic or
normal to an axis, moved along it with a slider), the value shown, the turbulence closure, and before
a start the hardware (the GPU by default, another GPU, or the CPU; a computer without a usable GPU
preselects the CPU and says so), the storage (32-bit or 16-bit) and the warm start (a tick box, on), and reads the frames (Start,
Stop and these lines stay in view under the options, which scroll when the window is short): model
(laminar or LES), fluid cells, cell updates per second, the pressure drop, the flow in and out, steady
or settling, a legend of the plane's colours (pressure in Pa, from the kinematic value and the density)
and the warnings. The viewport's `FastLayer` (`web/src/viewport/fastLayer.ts`) draws the plane in the
results' colour map, in every stage, and draws the bodies see-through while it shows.
While the preview runs, **Confirm** beside Stop starts ADR-0050's solve, on the backend the choice beside it names
(Auto, GPU once set up in Settings > Compute, or CPU; `fast.check`'s `confirm` block, `{gpu, cpu_max, gpu_max}`,
asked again whenever the choice opens), with Stop Confirm while it runs; a line
says its step or how it went, and a table sets the preview's and Confirm's flow, pressure drop, outlet
temperature and heat side by side with the difference.
`web/walk_fast.mjs` walks all of it in a browser.

## Reacting preview (ADR-0047 addendum 11)

With the solve on `of14.multicomponentFluid`, `fast.status` has `reacting`: `z_st` (the
stoichiometric mixture fraction), `peak_temperature` (K), `species` (the fields the plane offers),
`react`, `fuel` and `oxidiser` (the inlets of each stream), `model` and `left_out`. The plane's
values add `Z` and each listed species (mass fractions) on the temperature's mesh; `T` is the
table's temperature. A stream's `t_in`, `t_out` and `heat` are dropped (the scalar is the mixture
fraction).

