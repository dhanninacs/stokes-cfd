# ADR-0065 · Parametric solid modelling, for people and for agents

**Status:** proposed · 2026-12-22 · amends D1 ("no sketching"); relies on D2 (OCCT only), ADR-0021
(operations), ADR-0035/0036/0039 (implicit modeller, sketcher, direct flow), ADR-0037 (expressions),
ADR-0058 (design runs)

## Context

Stokes could import and repair CAD, and model implicit bodies. It could not make an exact solid: no
extrude, fillet, hole or pipe that leaves as STEP. The owner asked for a CAD tool that is useful for
modelling, driven by agents as well as by hand, parametric through to the simulation, with the speed
and manners of Fusion 360 and its kind (2026-12-22).

Measured before the change: one feature took about 1.5 s, of which 0.17 s was OCCT's work and the
rest a new process loading it. An agent modelling a flange needed about a dozen calls and had to list
edges by number, and a feature that named "edge 7" was wrong as soon as an upstream size changed.

## Decision

1. **Solids are operations** (ADR-0021), one module each on OCCT: `solid_sketch` (pull, revolve; new,
   join, cut, intersect, imprint), `pipe`, `coil`, `transition`, `edge_blend`, `hollow`, `push_pull`,
   `hole`, `split_solid`, `pattern_solid`, and `transform` with a copy. Every size is a quantity with
   an expression. Each is tested against its volume or area in closed form.
2. **Faces and edges by rule** (`where`, `stokes.geometry.pick_rules`): "the circles at z_max", "the
   largest flat face". A rule is looked up on the exact body at every run and wins over a list of
   numbers. A rule that picks nothing fails and says what the body has.
3. **A model is one document** (`cad.build`, `cad.recipe`, `cad.update`, `cad.features`): named
   parameters, features in order, boundary tags. It is checked before anything is made. What it makes
   is the ordinary tree, so a person can take over at any step.
4. **Boundary tags follow a rebuild** (`stokes.geometry.tagfollow`), however the size was changed: by
   face number while the body keeps the same faces, which is checked, else by plane. A tag that cannot
   be found is left stale. **It is never moved to a likely face:** a wrong inlet is worse than a
   missing one.
5. **Studies vary solids** as they vary implicit bodies (`stokes.api.rebuild`).
6. **An operation's worker stays for the next operation of the same project**, up to 200 of them. It
   never takes an import, and a worker that imported, failed or was cancelled ends as before: a process
   that parsed a file from outside is not trusted with anything else. A fillet edit takes 0.12 s and a
   four-feature model 0.47 s on the owner's laptop (`tests/perf/test_solid_edit_budget.py`).
7. **A run waits for its whole chain.** An operation used to wait only for the one before it, and could
   run on a body half way through an update when one parameter drives several features.
8. **A body a feature replaced is a step**, out of the simulation and out of the list of bodies, and
   refuses a meshing role.
9. **The window:** one ribbon for solid and implicit bodies, solid first; the sketcher draws on a picked
   face; Fillet, Chamfer and Push/pull start at once with a handle that takes a number or a formula; a
   timeline of the features; the Parameters window (`parameter.table`, `.promote`, `.rename`,
   `.remove`) for every named value, whatever it drives.
10. **Solid and implicit bodies are read by each other's tools.** An implicit tool reads a modelled solid
    as its field (`stokes.geometry.implicit_of`), a solid tool makes an implicit body exact first
    (`to_solid`, `stokes.geometry.operations.exact_of`). What has no other form is refused by name: a
    lattice or a blended union has no exact solid; a fillet, a pushed face, an open shell and an
    imported body have no field. A circle-to-rectangle transition is an approximation as a field.
11. **The fluid is found, not drawn** (`flow_volume`): the space inside bodies from their openings, picked
    or every hole in a flat face, with a tag on each opening and one on the walls. The volume becomes the
    fluid of the simulation and the body it was found in leaves it, unless another body was chosen;
    undo or delete gives the role back.
12. **A feature that fails gives its body back.** The body it read is shown again until a later run
    succeeds; the window used to go empty.
13. **A sketch within 1 micrometre of a flat face is put on it.** A face's place reaches a client in
    single precision, a few nanometres off, which marked nothing.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Persistent names for faces and edges | The right answer in a CAD kernel, and a large one. Rules cover what a simulation model asks for, read well, and need no history to be kept. |
| A script (CadQuery, OpenSCAD) as the model | Runs code (rule 8), and a script is not a tree a person can edit or a study can vary. |
| A constraint-solving sketcher | Dimensions with expressions drive a sketch today; a solver is a project of its own (G15). |
| Keep one process per job and warm several | The first edit would be quick and the fifth slow, for 200 MB each. |

## Consequences

- A checkout without the Rust mesher can model, and what is modelled exports to STEP.
- A pick by number, as the window writes it, still follows only while the numbering does. The recipe
  says so by holding members rather than a rule.
- A drawn sketch lies in a world plane or on a face square to an axis.
- To be done: planes at any angle, more than two sections in a transition, constraints in the sketcher,
  and rules offered by the window when a pick is one ("all edges like this").
