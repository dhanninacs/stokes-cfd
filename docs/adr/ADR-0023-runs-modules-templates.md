# ADR-0023 · Runs, comparison, set-up modules and application templates

**Status:** accepted · 2026-10-05 · relies on ADR-0006 (run bundles), ADR-0010 (API first),
ADR-0011 (engines), ADR-0012 (quantities and expressions), ADR-0015 (the workspace registry),
ADR-0016 (studies, design tables and Pareto), ADR-0017 (shape optimisation), ADR-0018 (materials)
and ADR-0022 (analysis set-up; this ADR adds two condition kinds and a field-map node). Owner
review requested on the assumptions in `docs/00-open-questions.md` S3.

## Context

The owner read `.mailbox/plan/research-toffeex.md`, a study of a thermo-fluid generative-design
product, and decided on 2026-10-05: **add all of its ideas to the plan; build the non-optimisation
ones now; keep the shape-optimisation ones for later, but design the GUI from the beginning so the
later features slot in without rework.** Build on the app and style that exist (`web/DESIGN.md` is
the look contract; add, do not restyle).

The transferable ideas are a Toolbox of named, versioned set-up modules; a Runs panel with
auto-named sweeps, study folders, a queue and parallel slots; a Compare view with a metrics table
and a Pareto plot; a free-slip wall and non-uniform thermal boundary conditions from a map; guided
application templates; shareable material libraries; and explainability (objective weights,
constraint values, convergence history, why a run stopped). The shape-optimisation ideas are a
seed-design deviation limit, patterning and periodicity, manufacturing constraints during
optimisation, shape-evolution playback, a field viewer with free slicing, and CAD plug-in round
trips.

What Stokes already has: studies as nodes with a design table kept beside the project
(ADR-0016), the `function` engine so the table, samplers and plots run without a solver, Pareto
utilities (`stokes.explore.pareto`), immutable run bundles (ADR-0006), the condition catalogue and
the set-up check (ADR-0022), materials with export and import (ADR-0018), and a panel registry
with schema-driven forms (`SchemaFields`, T-041). `stokes/run/` is an empty package; `/runs` is
already a tree group name in the workspace defaults but no run is modelled.

The constraints that shape this ADR: runs are jobs and must not be undoable (ADR-0016 decision 9),
so a run cannot be a mutable tree node; the look is frozen; every numeric value is a quantity
(constitution rule 6); the case is a pure function of the model (rule 9); heavy work leaves the UI
thread (rule 7); a free, weaker coding model builds most of this, so the pieces are cut small and
tested; and M3 owns the real solver, so the runs layer must be generic enough that M3 attaches an
executor without touching the panel.

## Decision

### 1. Runs are records, not nodes, and the runs layer is generic over run kinds

A new `stokes.run` package holds a `RunStore` (one per session, `session.extensions["run"]`,
beside `StudyStore`) with one **run record** per run:

```
{id, kind, name, state, stale, engine, study?, base?, parent?, inputs{}, outputs{}, objectives{},
 constraints{}, stop?, history[], timings{}, bundle?, module_versions{}, error?, created, updated}
```

`kind` is `simulation` (one case, one point), `sweep` (one point of a study's sweep) or `optimisation`
(reserved for ADR-0017; its record carries the best point and the generation history). A run
record is **not an undoable node**: its state is written by the queue, which would conflict with
the undo model. It is addressable by id, kept under `<name>.stokes/runs/<run_id>/record.json`,
and exposed only through `run.*` commands. The Runs panel and the Compare view read `run.list`
and are generic over `kind`: a later optimisation run is data plus the same rows, not a new
panel. Study folders in the Runs panel are the existing `study` nodes under `/studies`; a
standalone simulation run sits at the top level of the panel. The tree keeps `/runs` as a stage
mapping (Solve and Results) and may later show derived rows; the panel is the authoritative list.

### 2. The run queue and the M3 plug-in point

The `RunStore` owns a queue with a configurable number of **parallel slots**
(`run.slots`, default `max(1, cpu_count - 1)`, capped by a setting). Commands `run.enqueue`,
`run.cancel`, `run.retry`, `run.reorder` and `run.slots`; events `run.queued`, `run.started`,
`run.progress`, `run.finished`. An executor is chosen through one protocol:

```
RunExecutor: name; available; kinds; start(run, case) -> job; cancel(job); parse(job) -> events
```

Until M3 the registered executor is the **function engine** (ADR-0016 decision 8), so the queue,
the panel and the comparison are built and tested now with no solver. M3 registers the `foamRun`
executor through the same registry the engine adapters use (ADR-0011), and the Runs panel needs
no change. The compile step and the run bundle stay as ADR-0006; a run record points at its
bundle. A run that a solver cannot start fails with a stable code and a sentence, never a
traceback.

### 3. Auto-named runs

A run's name is derived from its inputs: the parameter's bare name, `=`, and the value in the
project's display unit without its unit (`U_in=2.0`, `nu=1e-5`); several inputs join with `, `
(`U_in=2.0, nu=1e-5`). A standalone simulation run is named after its case when it has no varied
input. A name the user gives with `run.rename` is kept. Names are made unique among the sibling
runs with a numeric suffix. The name is data on the record, not a node name, so it never has to
satisfy the node-name rule and can carry the `=`.

### 4. Branch a sweep from a finished run

`run.branch(run, variables?, overrides?)` makes a new study whose base case is the finished run's
case, seeded with that run's point, optionally sweeping chosen variables; the new run records
`parent`. This is the researched product's "branch from a completed run" with Stokes' study model:
the branch is an ordinary `study` node plus a `sweep` run record, so the Design table, Plots and
Compare view work on it unchanged.

### 5. The Compare view: a metrics table and a Pareto plot over any responses

`run.compare(runs, responses?)` is a pure query returning a **metrics table** (one row per run;
columns: the inputs, the responses, the state, the stop reason and the timing) and the data for a
**Pareto plot over any two responses** (not only declared objectives), computed with
`stokes.explore.pareto`. The Compare view draws the table and the plot side by side with the runs
selection synchronised with the Runs panel and the viewport. A sweep contributes its points, an
optimisation run its history; a simulation run is one point. `run.compare` reuses the study's
`pareto` machinery, so no second Pareto implementation exists.

### 6. Set-up modules: named, versioned snapshots of one facet

A new skeleton group `/modules` holds `module` nodes. A module is a named, reusable, **versioned**
bundle of one facet of the set-up, `kind` = `conditions` | `materials` | `solver` | `mesh`. Its
parameters are `kind`, `version` (int, starts at 1), `description` and `source`
(`project` | `library` | `file`). Its **snapshot** is not in the tree: it is a file under
`<name>.stokes/modules/<module_id>/v<version>.json` holding the owned nodes by stable path, with
their parameter values (a quantity stays SI plus its expression). `module.create` captures the
current facet from the project; `module.list` and `module.get` read modules and a chosen version;
`module.save_version` bumps the version and keeps the old snapshot, so a run that named v2 stays
reproducible after v3 exists. This is the Toolbox idea mapped onto Stokes' tree: a module is a
snapshot with a version, not a second tree. A run records the module versions it used
(`module_versions`).

### 7. Applying a module

`module.apply(module, version?, target?, keep?)` swaps a module's facet into the project (or a
named case) in **one undo step**, planned like ADR-0022's `setup_plan.py`: it names what it
replaces, keeps the target's identity where the module allows (`keep`), and refuses a snapshot
that does not fit the project (a module of the wrong kind, a reference to a node that is gone) with
a stable code and a fix. Applying a module never silently discards hand edits: the plan reports
every node it removes or re-values, and undo restores the whole set-up. `module.export` and
`module.import` move a `.stokesmod` file (JSON, versioned, with the snapshot and its citations).
A module applied to a run that is queued marks the run stale, not failed.

### 8. A free-slip wall kind and a map-driven thermal wall

The condition catalogue (ADR-0022 decision 2.3) gains two entries, both available now:

- **`slip_wall`** — family `wall`, no parameters, colour `#7f8c99`, glyph `none`. It is a wall
  with zero shear, distinct from `wall` with `shear: slip` so it is discoverable in the value
  panel and the templates; the compiler maps both to the same `slip` patch. The `wall` kind keeps
  its `shear` switch unchanged, so existing projects and expressions do not move.
- The **`wall`** kind's `thermal` enum gains **`map`**, using a new `map` parameter (ref
  `field_map`) and `map_field` (enum `temperature` | `heat_flux`). This is the researched
  product's non-uniform thermal boundary condition driven by an STL surface map or a CSV.

A new node type **`field_map`** under `/physics/maps` holds a source file (an STL surface map, or a
CSV of `x, y, z, value`), the `field` and its `dimension`, the file's `units`, a `coordinate` basis
and the `tolerance` used to associate a face with a sample. `field_map.import` reads and validates
the file (in a worker for a large map, with progress and a size cap), `field_map.list`, `get` and
`delete` complete it. The map is data: it is stored in the project and referenced by id, so a case
compiles without the original file. A wall that uses a map whose node is gone, or whose field does
not match `map_field`, is an error (`setup.map_missing`, `setup.map_field`) and a warning while the
project is incomplete. M3's compiler samples the map onto the patch faces and writes the boundary
field; until then the check reports the map as set-up information, exactly as `setup.needs_physics`
does.

### 9. Application templates: cold plate, heat sink, manifold, heat exchanger

Templates are **data**, one JSON file per application under `stokes/physics/templates/` (no code
per template): each names the tag names it expects, the conditions to assign, the material to use,
a default study (variables, responses, objectives, constraints from the catalogues of decision 10),
and notes. `template.list`, `template.get` and `template.apply(target, template)` are the API;
`apply` turns a prepared body into an application set-up in one undo step, reporting what it made
and what it left (a tag it expected that is missing, a condition the target already has). Adding a
fifth template is one JSON file plus a test that it validates, not a new panel. Templates pre-fill
tags, conditions and a study, which is what the researched product's guided set-ups do.

### 10. Catalogue-driven objectives and constraints, and explainability

Objectives and constraints become **declarative catalogues** like conditions. A new module
`stokes.explore.catalogues` holds:

- **objective kinds** — `minimise` and `maximise` a response, `uniform_flow`, `thermal_resistance`,
  `pressure_loss`, `heat_transfer` and `mass`; each spec names the responses or the expression it
  expands to, the parameters it uses and their rules, and its label;
- **constraint kinds** — `bound` (an inequality over responses, today's `constraint`), `weight`,
  `volume_fraction`, and later the manufacturing kinds of decision 12; each with its parameters
  and the response expression it expands to.

`objective.kinds` and `constraint.kinds` return the catalogues with each parameter's JSON schema,
as `boundary.kinds` does. `study.set_objective` and `study.add_constraint` take a catalogue `kind`
plus its values; a raw `expression` stays allowed (today's form is the `bound` kind). An
`objective` node gains a `weight` (positive, default 1) and a `kind`; the existing `response` +
`direction` fields stay, so old studies keep working. Weights enter `study.optimise` as the weighted
sum of the researched product.

**Explainability** is a feature, not a debug view. `run.explain(run)` (and the same block inside
`study.results`) returns, for a run or a study: the objective weights, each constraint's value and
its scaled violation, the convergence history (the per-generation objective values `study.optimise`
already records), and the **stop reason** as a stable code plus a sentence (`converged`,
`max_iterations`, `time_limit`, `user_cancelled`, `constraint_infeasible`, `solver_failed`). The
Study card, the Runs panel and the readiness readout show the same data, so a user can see why a
run stopped and how a point was judged without opening a log.

### 11. Every new form is schema-driven

Every form this ADR adds (module apply, template apply, map pick, objective and constraint from the
catalogue, queue settings) is rendered by `SchemaFields` (T-041) from the command schema or the
catalogue JSON, with the `when` filter, the ref select and the array(3) field that component
already has. No bespoke field loop is added. A new catalogue row or template is data plus a panel.

### 12. What is later, and the slots designed now (shape optimisation)

The following are **designed here but built later**; each is a brief whose board status is
`later (shape optimisation)`:

- **Seed-design deviation limits** — a `seed` constraint kind in the constraint catalogue, taking a
  reference geometry and a maximum deviation; enforced by the ADR-0017 driver.
- **Patterning and periodicity** — a `pattern` parameter group (grid or radial, counts, spacing,
  axis, symmetry) on the geometry/operation, plus `symmetry`/`periodicity` constraint kinds.
- **Manufacturing constraints during optimisation** — `minimum_feature`, `overhang`, `bit_size`,
  `channel_clearance` and `wall_thickness` constraint kinds in the same catalogue, each with a
  driver that enforces it.
- **Shape-evolution playback** — the run record's `history` holds one geometry frame per
  generation (a bundle path per frame); a playback panel scrubs it. The field is in the record from
  day one, so the later panel is a consumer.
- **A field viewer with free slicing** — a `post.slice` viewport mode over the existing field
  data; it slots into the viewport, not into the Runs panel.
- **Plug-in round trips with external CAD** — a `plugin.*` command family with a manifest
  (name, version, capabilities, geometry exchange), registering panels and actions through the
  ADR-0015 registry. The Runs panel and Compare view stay generic, so a plug-in adds rows and
  buttons, not a second workflow.

The extension points are named so that a later feature is **data plus a panel**: catalogue rows for
objectives, constraints and conditions; a run-record field for history; a registry entry for a
panel; and a `SchemaFields`-rendered command for its form.

### 13. Contracts, storage and tests

New contracts: `docs/engineering/run-schema.md` (run records, queue, executors, `run.*` commands
and events), `docs/engineering/module-schema.md` (`module` nodes, snapshots, `.stokesmod`),
`docs/engineering/templates-schema.md` (the template files and `template.*`), `docs/engineering/map-schema.md`
(`field_map` nodes and the `thermal: map` wall), and additions to `docs/engineering/study-schema.md`
(the objective and constraint catalogues, weights, stop reasons) and `docs/engineering/setup-schema.md`
(the two new condition kinds). Storage: run records under `<name>.stokes/runs/<run_id>/record.json`,
module snapshots under `<name>.stokes/modules/<module_id>/v<N>.json`; both load lazily and are
carried on Save as, as the study tables are. Tests: naming and uniqueness, queue order and parallel
slots, cancel and retry, branch and parent link, `run.compare` against the demo study, module
snapshot and version round trips, `module.apply` planning and undo, `field_map.import` validation
and refusal, the two catalogue kinds through `Session.execute` and replay, template validation and
apply, library export/import conflict policy, the objective and constraint catalogues, `run.explain`
and the stop reasons, and `import stokes.api` under its budget with the new command modules.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Runs as undoable tree nodes | A run's state is written by the queue, and the queue is not undoable (ADR-0016 decision 9); a node would make every state change an undo step and bloat the tree with thousands of runs. |
| A second tree for runs | The owner keeps one tree; the Runs panel is a stage view beside it, like the Conditions list (ADR-0022 decision 9.2). |
| Build the queue only after M3 | The `function` engine (ADR-0016 decision 8) lets the queue, naming, branch, panel and comparison be built and tested now; only the executor attaches in M3. |
| A Toolbox that owns a second set-up tree | Duplicates the tree and drifts from it; a module as a versioned snapshot of owned nodes is reproducible and small. |
| Modules that store only a path | A path breaks when the project moves or a node is renamed; a snapshot by stable path with its values is self-contained. |
| A free-slip wall as only `wall` with `shear: slip` | Works, but hides the common case; a named kind is discoverable and templates can pre-fill it. The `wall` switch stays, so nothing is removed. |
| A non-uniform thermal condition as a coded field | A coded `Function1` links GPL OpenFOAM code to the case and stops the case being a pure function of the model (ADR-0018 rejected the same for materials); a map node is data. |
| A template as code | A fifth template would be a build; data files make it one JSON file and a validation test. |
| Objective and constraint kinds hard-coded in the study card | The panels would grow a branch per kind; a catalogue drives the forms and the compiler, as conditions do. |
| A separate comparison tool per run kind | The brief requires the Runs panel and Compare view to be generic; one record shape and one `run.compare` cover simulation, sweep and optimisation. |
| A bespoke form per new command | `SchemaFields` (T-041) already renders every parameter kind; a second field loop would drift. |

## Consequences

- New or changed modules: `stokes/run/` (`records.py`, `store.py`, `queue.py`, `executors.py`,
  `compare.py`, `explain.py`, `__init__.py`), `stokes/api/commands/run.py` and `module.py` and
  `template.py`, `stokes/api/commands/study.py` (catalogue kinds, weights, explain), `stokes/physics/`
  (`templates/`, `maps.py` and the `field_map` node type in `stokes/geometry/model.py`), the two new
  catalogue rows in `stokes/physics/conditions/catalogue.py`, `stokes/explore/catalogues.py`,
  `stokes/api/commands/material.py` (`library.export`/`library.import`), the CLI verbs `stokes run`,
  `stokes module`, `stokes template`, `stokes map`; the front end `web/src/panels/runs/`,
  `web/src/panels/compare/`, `web/src/panels/modules/`, the template and map pickers, the Study card
  explainability block and the readiness readout stop reason.
- Contracts: `run-schema.md`, `module-schema.md`, `templates-schema.md`, `map-schema.md` (new);
  `study-schema.md`, `setup-schema.md`, `workspace-schema.md`, `materials-schema.md`,
  `web/DESIGN.md` and `docs/03-ui-design.md` (additions); the ADR register gains this row.
- Roadmap: the Runs panel, queue, Compare view, set-up modules, templates, library sharing, the two
  condition kinds and explainability are added to the milestones that own their servers and panels;
  the shape-optimisation items stay with M3.5 and M8.5 (ADR-0017). M3's executor attaches through
  the `RunExecutor` protocol with no panel change.
- Budgets as tests or probe runs: `import stokes.api` under 300 ms with the new command modules;
  `run.list` and `run.compare` timed on a 5,000-point study (recorded, not a budget); the Runs panel
  and Compare view virtualise their rows like the tree (ADR-0019).
- Risks: the queue is built before a real solver, so the executor protocol may need an amendment in
  M3 (mitigated by keeping it to the six members above); module snapshots can go stale against a
  changed tree (the plan refuses a snapshot that does not fit, and `module.apply` reports every
  change); a free model on the UI tasks (mitigated by the small, tested server pieces first).

## Owner decisions (2026-10-05, assumed until confirmed)

The ADR proceeds on these assumptions, listed as S3 in `docs/00-open-questions.md`: runs are
records, not nodes; a run is named `parameter=value` in display units; the default parallel slots
are `cpu_count - 1`; modules are snapshots of one facet, versioned, with `.stokesmod` files;
templates ship as data for cold plate, heat sink, manifold and heat exchanger; the material library
import conflict policy defaults to keeping both with a rename; `run.compare` offers a Pareto plot
over any two responses, not only declared objectives; the shape-optimisation items are briefs whose
board status is `later (shape optimisation)`.

## Addendum (2026-12-15): what a run keeps for its readers, its pace, a diagnosis and a comparison

1. **The density is the run's.** The record keeps the `density` a run started with, and an
   incompressible pressure is answered in Pa from it (`stokes.run.pressure`,
   `docs/engineering/run-schema.md`). The conversion is on the server, at the read: the cache files
   and the record's monitors stay the solver's. A run without a density stays kinematic; none is
   taken from today's material.
2. **`limit` and `target` are kept too**, so the time left (`run.status` `pace`,
   `stokes.run.pace`) counts to the run's own end. The estimate from the residuals is given only
   when a line fits, and is named an estimate.
3. **`run.diagnose` proposes and does not act.** It judges from what the run left (the residual
   history, the log's tail, the exit code) and answers each remedy as the arguments of one
   `solve.configure`, so applying one is the user's own undo step.
4. **`run.compare`** puts 2 to 4 runs side by side from `run.status` and `results.streams`; values in
   different units are different rows.
5. **A coupled stream's heat was wrong by the density.** `results.streams` called the coupled
   engines' volume flow kg/s and their `p/ρ` Pa; it now says m³/s, gives Pa and the heat from the
   mass flow with the run's density, and gives no heat without one.

## Addendum 2026-12-15: monitors, stop when steady, and the forces on walls

A user follows numbers of their own while a run solves, may let a settled one end it, and reads the
force on any wall afterwards.

1. **A monitor is a model node** (`monitor`, `/monitors/<name>`, `stokes/model/monitors.py`): a point,
   a surface (area or flow-weighted average, minimum, maximum, integral, flow rate, or the difference
   of two), a volume (average, minimum, maximum), or the force or moment on walls (total, pressure or
   viscous; N, N m or a coefficient). `monitor.create`, `.set`, `.remove`, `.list` and `.pick` are its
   commands. It is checked when made (the point against the bodies, naming the nearest; the field
   against what the settings solve; a force's boundaries are walls) and again when the case is written.
2. **Every monitor is one of OpenFOAM 14's own functions**, through `#includeFunc`, so a case names no
   library (`stokes/compile/monitors.py` lists each template and what was measured about it). The
   agent's allow-list gained those nine names: each reads fields and writes numbers.
3. **Where a solver cannot evaluate them, they are read afterwards.** coupledSimpleFoam calls no
   functions, and gpuSimpleFoam would copy its fields off the GPU every iteration. There
   `foamPostProcess` evaluates them once on the final fields, the forces in a step of their own
   (they need `-solver`, with which a temperature monitor wrote nothing). Such a monitor cannot stop a
   run, and asking it to is refused; so is a force on a multi-region case with those two engines.
4. **The user's units, not the solver's.** A kinematic pressure is multiplied by the density; the
   energy engines' absolute pressure is read less the operating pressure (a change of 0.1 % of
   101325 Pa would otherwise call any pressure settled); a flow is positive into an inlet. The
   integral of p keeps the absolute pressure and may not stop a run. The solver writes eight digits,
   so on the energy engines an average pressure is resolved to about 0.001 Pa.
5. **Stop when steady is decided by the agent** (`stokes_agent/convergence.py`), beside the solver and
   with no client connected: `max - min <= tolerance * |mean|` over the last `window` iterations. A
   value that never moved is not evidence. `solver_settings.stop_rule` combines: `any` ends at the
   residual target or the first settled monitor; `all` waits for every one and for the residuals, and
   the case's own residual stop is then held back. The run is `done`, `converged`, and its record's
   `converged_on` names the monitors.
6. **The graceful stop watched the wrong file on FoamWin.** Foundation 14's template says
   `file "$FOAM_CASE/stop"`, which wins over the name Stokes created, so every Stop ended in the 60 s
   watchdog's cancel. Both files are created now (`stokes_agent/stopping.py`): the same run ended in
   0.1 s with its iteration written.
7. **A run keeps what it measured**: the record has `user_monitors` (label, unit, last value, average
   over the window) and `fluids`, so it reads back the same after the model changes. A new or changed
   monitor changes the run basis, so Solve runs again; its averaging window alone does not.
8. **Forces for any finished run** (`results.forces`): the agent sums `p S` and
   `mu_eff |S| (U_c - U_w)_t / d` over each wall from the ASCII case, once, on demand, off the session
   thread (`job.forces`). A gas (its density is not written) and an imported case are refused.

**Measured** (FoamWin win.19, 100 x 10 x 10 mm duct, air at 0.02 m/s, laminar):

| Case | Cells | Pressure drop x area | Less momentum gain, plus inlet viscous force | Wall shear | Difference |
|---|---|---|---|---|---|
| of14.incompressibleFluid | 10,100 | 1.06747e-6 N | 1.05597e-6 N | 1.05724e-6 N | +0.12 % |
| the same, 0.5 mm cells | 80,400 | 1.12023e-6 N | 1.10761e-6 N | 1.10911e-6 N | +0.14 % |
| coupled.simple, 2 cores | 10,100 | 1.06699e-6 N | 1.05564e-6 N | 1.05697e-6 N | +0.13 % |

The agent's own sum and OpenFOAM's `forces` agree to the printed digits on a 1,200-cell channel
(2.47973573e-4 N). With a residual target out of reach the run ended on the pressure drop after 63
iterations, on one core and on two. Not run: a multi-region case, the GPU engines, a turbulent wall.
The force and coefficient formulas are to be checked by a second person.

Rejected: deciding the stop in the browser (it must work with no client); our own monitor code in the
solver (GPL process boundary); a monitor kind for pressure drop (it is a difference of two averages).

## Addendum (2026-12-15): runs that wait their turn

**Gap.** `run.start` stops the run under way. There was no way to line up several.

**Decision.** `run.start queue: true` waits behind what solves now (`stokes/run/queue.py`). The case is
written from the model as it was when it was queued, so the user goes on editing. `run.queue` lists
what solves, what waits and what has ended since the project was opened; `run.queue_move` and
`run.queue_cancel` change it; `run.queue_changed` follows. Without `queue`, `run.start` does what it
did. A study of design points holds one place in the line and goes to its end after each point, so a
queued run waits for one point and not for the study.

A waiting run has no record yet, because a record reads as a run in flight: **closing the project or
the app drops the runs that have not started.** One thread starts the next run and lives only while one
waits; it polls twice a second, since a refused start ends with no event.

## Addendum (2027-01-02): a steady run ends when its numbers have settled

Many turbulent runs never meet the residual target: they spend every iteration allowed while the
numbers asked for have not moved for a thousand. On a cloud machine that is paid for.

1. **`monitor.settle` turns the early end on in one step.** It watches the project's own monitors or,
   with none, makes each flow's pressure drop (its flow rate where the pressure is given at both
   ends) and, with heat, its outlet temperature. 0.2 % over 50 iterations, a temperature a twentieth
   of that because it is read in kelvin. One undo step, one button, and a switch beside Rent, on
   unless it is taken off.
2. **`stop_rule` gains `watched`**: every watched number has settled and the residuals have stopped
   moving, or the residual target is met, whichever is first. `any` would end a run at the first
   number, `all` would wait for a target that is never met. Under it a number that never moved (a flow
   rate that is given) is not waited for.
3. **A number that keeps swinging has settled when its mean has.** Two stretches of 100 iterations, one
   after the other: their means agree within the tolerance, the second swings at most a quarter wider,
   and both cross their mean four times or more. The results show the average with its swing.
4. **The residuals must stand still too.** A number can rest on its way: the heated step below held a
   pressure drop of -7.4 Pa, where it ends at +2.8, for 150 iterations, moving as little as 0.57 % in
   50, and its outlet temperature alone would have ended the run there. Its residuals were still on
   the move. So each residual has to be under its target or have a mean over the last window
   within 10 % of the window before. In the ten cases that was never so while an answer was wrong; at
   20 % it was, in one.
5. **The run says what it saved**: "pressure_drop settled at 308 of 2000 iterations".

**Measured** (cfMesh cubes, one core, run to 2,000 iterations or a residual of 1e-9 and the rule
applied to the recorded values by the agent's own class; the difference is the average the run would
have reported against the mean of its last 400 iterations, or of its last quarter when it ended sooner):

| Case | Cells | Ends at | Of | Target 1e-3 met at | Largest difference |
|---|---|---|---|---|---|
| Duct, laminar | 8,000 | 108 | 212 | 59 | 0.001 % |
| Step, laminar | 15,020 | 103 | 218 | 54 | 0.001 % |
| Bar in a channel, laminar | 23,128 | 100 | 218 | 44 | 0.001 % |
| Heated duct, laminar | 8,000 | 132 | 2,000 | 83 | 0.001 % |
| Contraction, k-epsilon | 11,220 | 201 | 2,000 | 152 | 0.001 % |
| Duct, k-omega SST | 8,000 | 155 | 2,000 | never | 0.002 % |
| Step, k-omega SST | 15,020 | 308 | 2,000 | never | 0.024 % |
| Cube in a channel, k-omega SST | 10,264 | 138 | 2,000 | never | 0.001 % |
| Bar in a channel, k-omega SST (swings) | 23,128 | 318 | 2,000 | never | 0.057 % |
| Heated step, k-omega SST (swings) | 15,020 | 780 | 2,000 | never | 0.007 % |

Where the residual target is met first, it still ends the run, so the rule changes nothing there.

**And as a person would run them** (the default target 1e-3, up to 2,000 iterations, the linear
solvers' tolerances that go with it), with the rule and without:

| Case | Without | With | The number asked for, without and with |
|---|---|---|---|
| Duct, k-omega SST | 2,000, target not met | 158 | 38.302, 38.303 Pa |
| Step, k-omega SST | 2,000, target not met | 310 | 6.5676, 6.5669 Pa |
| Cube, k-omega SST | 2,000, target not met | 142 | 0.012393, 0.012393 N |
| Bar, k-omega SST (swings) | 2,000, target not met | 273 | 0.02868, 0.02863 N |
| Contraction, k-epsilon | 152 | 152 | 312.87 Pa |
| Heated step, k-omega SST | 564 | 564 | 2.7902 Pa |

**Limits.** These cases are small, and a large mesh takes more iterations to settle: a number that
creeps by less than 0.2 % in 50 iterations, with its residuals level, is taken for settled however far
it still has to go. A number near zero may never come within 0.2 % of itself; the run then goes on as
before.

**It cannot tell an unstable steady flow from a stable one, and nor can the residual target.** The step
is a duct that widens on both sides alike. The evenly split flow solves the equations, but the jet
leaves it for one wall. On 15,020 cells it does so within 500 iterations. On 61,472 cells the even flow
stands from iteration 400 to 860, most of it with every residual under 1e-3: a default run ends at 359,
"converged", at -7.36 Pa with both halves at 4.9 m/s, where 2,000 iterations give 0.02 Pa with 8.0 m/s
on one side and 1.9 on the other. This rule would have ended it at 429, no better (issue #120).

The GPU engines (`gpu.*`, `coupled.gpu`) read monitors only after the run, so they cannot end this way;
`monitor.settle` refuses them by name, and the rent page says so.

## Addendum 2027-01-02, second part: is a steady flow stable? (issue #120)

A steady run can converge on a flow that solves the equations and is not stable (the limits above).
`run.start start_from=<run> push=true` takes a converged run's fields, pushes the flow out of balance,
solves again and has the agent compare the two velocity fields; `run.stability` gives the verdict.

1. **The push is a shear of a tenth**: each cell's own velocity, 10 % more at one edge of the flow and
   10 % less at the other, across both directions the flow does not go in
   (`stokes_agent.steadiness`). Random numbers of the same size are damped at once: started with them, the
   widening duct still ended at -7.35 Pa. Half the speed moves a stable flow's answer too (below).
2. **The verdict compares the whole velocity field**, not the monitors: a pressure drop near zero has
   no useful percentage. Under 1 % away the flow holds, above 5 % it does not.
3. **It is asked for, not done by itself.** As a start for every steady run the shear would have cost the
   cases that are stable: the contraction met its target in 152 iterations from potential flow, and not
   within 700 from the sheared start.
4. Only a converged, steady run of one region whose set-up has not changed is checked: the two runs differ
   in the push alone.

**Measured** (FoamWin 14, one core, residual target 1e-3, 10 % unless said):

| Flow | Velocity field, away from where it was | The number asked for, before and after |
|---|---|---|
| Heated step, 61,472 cells, "converged" at 359 | **35.7 %** | -7.36, -0.08 Pa |
| Contraction, k-epsilon | 0.07 % | 265.90, 265.92 Pa |
| Duct, k-omega SST | 0.003 % | 32.553, 32.553 Pa |
| Cube, k-omega SST | 0.005 % | 0.012393, 0.012392 N |
| Duct, step and heated duct, laminar | 0.000, 0.069, 0.006 % | the same to 0.04 % |
| Bar, k-omega SST, whose wake swings | 17.5 % | 0.02865, 0.02860 N |
| Bar, pushed by half the speed | 25.8 % | 0.02865, 0.02836 N |

The bar never stands still, pushed or not (16.7 % without a push), so `left` also means a flow with no
steady state; the message says to solve in time where the numbers swing.

**Limits.** A flow that holds against this push may still give way to another one: along the flow, or in
time. The flow can end at either wall, and nothing says which one a real duct would choose. The agent reads
the mesh and the velocity as text, up to 1 GiB a file.
