# Meshing a part, for an agent

Ask, apply, mesh, check. You do not have to know the meshers.

## 1. Ask

```json
{"command": "mesh.advise", "params": {"detail": "medium"}}
```

It measures the part and answers with a `mesher`, the `values` that differ from the defaults, a sentence for each in
`because`, and `do`, the exact call that applies it. `detail` is `coarse`, `medium` or `fine`. With `"apply": true` it sets
them at once (one undo step).

- Tell the user what `because` says when you apply it. They may know something the shape does not show.
- `instead` names other meshers and when to take them.
- `missing` says what would be better with a program this host lacks.
- `cells` is an order of magnitude. The limits are there: a part that is large for its passages gets larger cells.

## 2. Mesh

`mesh.precheck` lists what would stop it. `mesh.generate` starts the job; `stokes_wait` for `mesh.done` or `mesh.failed`;
`mesh.status` then has its `warnings`, and why it failed in `error`.

## 3. Check

`mesh.quality` grades the result. Its `next` lists what to do, each with a `why` and, where a setting helps, the call in
`do`. An empty `next` means go on.

Its `problems` say **where** the bad cells are (`at`, in metres, `near` which boundary); one that sits in one place has the call
that mends it in `do`. Its `layers` are measured on the mesh: `layers_mean`, `first` against `first_asked`, `coverage_percent`,
and `bare_at`, a place without any. Trust them over what you asked for. snappyHexMesh's rows are its own table and have no
`measured`: there `coverage_percent` is how thick the layers came out against what was asked, not how much of the wall has them. Both are empty on a host without a recent StokesMesh.

**To show somebody what differs between two meshes or two runs**, write them as one page they can open in any browser:
`compare.sources` for the ids, then `compare.page` with `sources`, an `axis` and, for runs, a `field` ('U', 'p', 'T'). It
answers `cutting` at first: call it again. Both sides move together and pointing at a place reads both values.

## 4. Steer it

When the user wants another mesh than the advice gives, or `next` does not get you there, find what to change, try it, and
keep the best. The project is not touched until the last step.

```json
{"command": "mesh.settings", "params": {"about": "cells in narrow gaps"}}
{"command": "mesh.try", "params": {
  "goals": {"max_cells": 800000, "max_skewness": 3},
  "variants": [
    {"name": "gaps", "values": {"gap_cells": 4}},
    {"name": "gaps_layers", "values": {"gap_cells": 4, "layers": 5}},
    {"name": "poly", "mesher": "filled"},
    {"name": "budget", "cells": 500000}]}}
{"command": "mesh.trials"}
{"command": "mesh.try_use", "params": {"variant": "gaps"}}
```

- `mesh.settings` says what each setting does, its choices, and what it `needs` beside it. It leaves out what the chosen
  mesher does not read; `everything: true` shows those too.
- `mesh.try` meshes each variant on a copy, one after another. Wait for `mesh_trial.finished`. The project as it is runs
  with them as `as_set`. Say in `goals` what matters; without any, the best cells win.
- `mesh.trials` has them best first, with what each `missed`, or the `error` of one that could not be meshed. Read these
  before the next round. **Change one or two things at a time**, or you will not know which helped.
- The user sees the same table under Mesh > Compare meshes, also for a trial you started. `mesh.try_remove` deletes a
  trial with its meshes; do that with the ones nobody needs, they take disk space.
- A wall's own layers or a refinement go into `also`: `{"command": "mesh.refine_add", "params": {...}}`.
- **What has no setting** can be set in the mesher's own dictionary: `mesh.entries` shows the file as it will be written, and
  `{"command": "mesh.entry_set", "params": {"path": ["boundaryCellSize"], "value": 0.002}}` sets one word of it (lengths in
  metres). Look in `mesh.settings` first: a setting is checked and explained, an entry is only checked to be a plain value, and
  a word the mesher does not know changes nothing and says nothing. So compare the cells before and after. It wins over the
  setting that writes the same word. `mesh.entry_reset` takes it back. Both work in a variant's `also`. `filled`, `structured` and
  Gmsh have no such file.
- `mesh.fit_cells` scales every size for about so many cells. After a finished mesh it is within some 15 %; the first time,
  from the estimate, it can be out by half.
- Wrong y+: solve once, then `mesh.fit_layers` with the `y_plus` you want (1 resolves the wall, 30 to 100 with wall functions),
  mesh and solve again. One round is usually enough.
- Good cells are not a fine enough mesh. `mesh.study_create` tells whether the answer still changes with the cell size.

## Changing it by hand

`mesh.configure` takes the same names. Everything below is off until you set it.

| You want | Set |
|---|---|
| Smaller cells in narrow gaps | `gap_cells` (cells across each) |
| Smaller cells on tight curves | `curvature_angle` (degrees per cell, 15 is usual); with `curvature_source: "exact"` read off the CAD shape, which takes far fewer cells on a blade or another spline |
| A floor under both | `smallest_size` |
| One boundary left out of these rules | `auto_sizes: "fixed"` on it |
| An exact first layer | `layer_mode: "first_height"`, `first_layer_height`; `mesh.layer_height` gives it for a y+ |
| Layers of a given height in all | `layer_mode: "total"`, `total_layer_thickness` |
| Thin first layers kept in tight spots | `layer_fit: "drop"` |
| The first height you asked for, on a mesh from a grid | `layer_fit: "exact"` with `layer_mode: "first_height"`: room is made for the layers first |
| A leaky or overlapping part meshed anyway | `surface_step: "wrap"`, `wrap_gap` |
| Only one gap covered, such as the wedge between a wheel and the ground | `surface_step: "wrap"`, `wrap_gap`, `wrap_centre`, `wrap_size` (of the place where gaps are covered) |
| A scan or an old STL with cracks, small holes or loose specks | `surface_step: "clean"`, `clean_holes`, `clean_pieces`: the surface stays where it is, unlike a wrapped one |
| Even layers | `layer_smoothing: "limits"`; `layer_evenness` below 0.15 for more. The answer says when it was undone |
| Sharp edges inside one wall kept | `mark_edges` |
| ... but not the dents of a scan or a casting | `shortest_edge`, a length; or `sharp_edges: "smooth"` on that wall's boundary |
| Tiny steps and slivers of a careless CAD model gone | `surface_step: "pinch"`, `surface_step_size` |
| Cells along a tilted wall and not at a slant to it | `align_cells: "along"` on that boundary, `mesher: "cfmesh"`; refined volumes lean with it, and with `separate_bodies` each body can have one |
| Cells that end on a line with no sharp edge (a heater, a jet) | `"type": "patch"` in cad.build, then a boundary on it |
| A 2D mesh, one or several bodies | slabs of one thickness; `mesher: "swept"`, `two_d: "planar"`, `separate_bodies` for several |
| The same set-up on another model | mesh.recipe here, mesh.apply_recipe there |
| Pieces that touch along an edge kept apart | `open_touching` |
| Passages narrower than a cell | `keep_thin_passages`, or `thin_places: "keep"` or `"remove"` on one wall's boundary |
| One regular grid: a body with square faces, or a round, four-sided or ring outline carried through | `mesher: "structured"`, `along_size` for longer cells along it; layers set the first cell. Also takes a porous block inside |
| Fewer cells along a duct or pipe | `mesher: "swept"`, `sweep_layers` |
| Curved walls followed closely, or a surface mesh to look at before the volume | `mesher: "filled"`; `volume_fill`: `"poly_hexcore"` (the default), `"polyhedra"`, `"hexcore"`, `"tetrahedra"`, `"hexahedra"` (square on the walls; one size, one body). `stop_after: "surface"` shows the surface mesh alone |
| Bodies with the same faces at their shared walls (shared topology), each a domain under its region's name | `shared_faces` with a cfMesh type or `"filled"`; hexahedra and `"filled"` keep the openings exactly |
| Each body its own mesh (a flow and its solids) | `separate_bodies` with a cfMesh type; `body_mesher` and `body_base_size` on a part for another type or size there |
| A quick look first | `stop_after`: `"sizes"`, `"surface"` or `"layers"`; then `"finished"` and `mesh.generate`, which goes on from the preview when only later steps changed (layers, repairs, cell shapes) |
| Layers on an inlet, an outlet or a symmetry plane too | `layers` on that boundary, with `"cfmesh"`, `"cfmesh_tet"` or `"cfmesh_poly"`; it never inherits them |
| Cells that no moved point can mend gone | `improve_mesh` with `join_bad_cells` |
| Fail rather than lose a sharp edge | `strict_features` |
| Hexahedra only, or no polyhedra | `cell_finish: "all_hex"` or `"standard_shapes"` |

**A porous block needs cells through it.** The solver spreads the jump at the block's two ends over a cell each, so a
thick one reads low: 3 % with 15 cells through it, 1 % with 31 (a uniform duct, measured against Darcy's law).

**Cells smaller than the part's flats:** a round face is cut into about 60 flats, and small cells copy them. Set
`geometry.surface_detail` (`nodes`, `detail`: `"fine"` for 120, `"finest"` for 240) first when there are more than about 60
cells round a circle. `mesh.generate` waits for the new surface, or says it is still being made: then wait for
`geometry.ready`.

**A mesh for Ansys Fluent:** `mesh.export` with `formats: ["fluent"]` writes `mesh.msh` with every domain and boundary under
its own name and type. Nothing is needed on the host.

**A mesh for AVL FIRE, CGNS or SU2:** the same with `"fire"`, `"cgns"` or `"su2"`; these need StokesMesh on the mesh's host.

**A mesh from Ansys Fluent:** `geometry.import` the `.msh` (`units` if it is not in metres), and when `geometry.info` says
`ready`, `mesh.use_zones` on the node it made. That gives each domain its region and each named zone its boundary, and sets
`mesher: "file"`: the run uses the file's own cells, so no size or layer setting applies. Then materials (`region.set`),
inlet values (`boundary.set`) and `mesh.generate`. `undecided` in the answer names the zones that need `boundary.assign`.

**A mesh from a Nastran file** (`.nas`, `.bdf`) comes in the same way; `units` unless it is in millimetres. Its solid elements are
the cells and its shells the boundaries. The format has no boundary types, so a name with `inlet`, `outlet`, `symm` or `wall`
in it decides, and the rest are `undecided`. Outside faces under no shell are the boundary `unnamed`.

**A mesh from a CGNS file** (`.cgns`, kept in HDF5) comes in the same way, in the file's own unit, else metres; `units` if that is
wrong. Plain elements, polyhedra and regular blocks are read. Boundaries have the file's names and types. Zones the file joins point
to point are one mesh; where it does not say how they are joined each is a body by itself, and a note says so. CGNS has no word for
a solid: only a body with `solid` in its name comes in as one, or one that StokesMesh (and so `mesh.export`) marked, and
`mesh.use_zones` shows which.

**From the surface mesh** (`mesher: "filled"`): each boundary's own size is the length of its triangles, `base_size` is the
largest cube inside, and `fill_growth` how fast cells grow between the two. One body, one number of layers for every wall
that has any, and no refined boxes. Prefer polyhedra to tetrahedra: in a slow pipe flow tetrahedra gave 3 to 6 % too much
friction at every cell size, polyhedra 0.1 %.
**A body in a large box of air or water** (a tunnel, a room, open sea; nothing touches the box): with cubes inside, they go
right up to the box by themselves, which saves cells and time. Draw the box square to x, y and z, and give no side of it
layers. `outer_box: "surface"` turns that off. It needs FoamWin win.24 or later.
**If Gmsh fails or is slow on a shape:** `filler: "own"` has StokesMesh make the tetrahedra itself, on all cores. It makes more
cells from the same surface. FoamWin win.30 or later goes over to it by itself when Gmsh fails.

**In one place:** `mesh.refine_add` with `shape`: `box`, `sphere`, `cylinder` (a ring with an `inner_radius`, a line with a
`radius` of 0), `wake`, `taper` (a jet), `body` (inside another
part), `slab` (thin cells at a plane), `directional` (a box whose cells are thin along one `axis` only), `edges` (along a boundary's edges, with `end_size` at the corners) or `near` (a
boundary's faces). Left without numbers it is placed on the part. The fill from a surface mesh takes `box`, `sphere`,
`cylinder`, `wake` and `near`; snappyHexMesh those and `body`.
**Behind a car, a building, a ball or a cylinder:** `shape: "wake"` with the body's boundary as `tag`. It goes the way the inlet
blows, `lengths` body widths far (5 if left out), widening by `spread`, with `end_size` for larger cells at its end, and it follows
the body when a parameter changes it. Set the inlet up first, or pass `direction`. Without it the wake of a ball came out a third too
short. About 16 cells to a body width are enough for a laminar wake; 8 are not.

**After the mesher:** `mesh.edit_add` with `kind`: `plate` (a wall of no thickness inside the flow), `mend` (bad cells round a
`centre` made again, the rest untouched), `repeat` (copies in a
row or round an axis), `mirror` (the other half), `extrude` (an opening carried outwards), `shift` (a boundary moved by
`step`, or turned or scaled about its own middle, its cells with it: the same part a little different, without meshing again) or `reassign` (the faces
of `tag` in a box given to `into`). By hand, at a `centre`: `join` (one cell into its neighbour), `collapse` (a short edge
gone), `nudge` (a point moved by `step`). `mark` names faces as a face zone (a rectangle like a plate's, or the faces of `tag`), and
`open` makes a marked rectangle a wall. `place` puts another `body` into the mesh, meshed by itself with its own sizes and
layers: a small volume of fluid round a wing or a sensor. Its outside goes away (`tag`, or its faces without a name). `angle` about
`axis` at `centre` turns it, `step` moves it. To try another place or angle, change those and mesh again: the body's own mesh
is kept. It needs a cell or two of room to every wall, and FoamWin win.24 or later. `split` divides every cell into eight, `count` times over (1 to 3): the
same mesh twice as fine every way, layers too, in seconds. The first layer is then half as high for each time, and curved
walls keep the facets they had, so give them enough cells first. Raise `max_cells` with it. It needs FoamWin win.25 or later. `mesh.quality` has the places. A repair that would turn a face the wrong way
fails and says so; the last three need FoamWin win.23. Left without numbers a change is placed on
the part. **Periodic sides** are two boundaries of kind `cyclic` that name each other as `partner`; their
faces must correspond, which a `swept` mesh from one to the other always gives.

Lengths take a unit (`"0.2 [mm]"`) or an expression of the project's parameters (`"D / 20"`), so the mesh follows the part.

- A setting the mesher cannot honour is refused by name, never dropped. The error says which mesher can.
- Most of these need StokesMesh on the host. `setup.readiness` and `mesh.advise` say whether it is there.
- **`mesh.adapt_rounds` is the shortest way to an answer the mesh does not decide.** From a coarse mesh it solves, halves the cells where
  the run changes most, and repeats on a copy of the project until the pressure drop (or the `outputs` you name) moves by less than
  `tolerance`, 1 % by default. `mesh.adapt_result` has each round and a `verdict`; `mesh.adapt_use` takes the last one over;
  `mesh.adapt_resume` goes on after a fault, or with more `rounds` or `max_cells`. Read its `cautions`: an answer that moves as far
  each time will never settle, and a uniform speed at an inlet with a wall at its edge is the usual cause (`inlet_profile` `developed` cures it).
- **Before a mesh study of a symmetric shape the flow widens or splits in, ask `run.stability`.** A steady run can converge on an evenly split flow that is not
  stable, and a finer mesh can hold on to it where a coarse one does not. `next` in the reply starts the check; `left` means use the check's own result.
- **What to refine at** is `field`: `wakes` (shear layers and separated flow, by the total pressure), `shocks` (by the Mach number), `heat`,
  `free_surface`, or any field the run wrote. With `coarsen`, cells made small in an earlier round and not needed any more grow again.
- `mesh.adapt` is one such round by hand: it answers with the next calls, mesh, then solve from that run.
- **Before an LES**, run a steady k-epsilon or k-omega case on the same mesh and call `results.les_check`: it says in how much of the
  volume 5 or more cells lie across the large eddies, how many cells the rest would take, and gives the `mesh.adapt` call (`field`
  `eddies`) that refines there. Look at `cells_needed` before you do. After the LES the same command says how much of the turbulent
  energy it resolved; turn `time_average` on for that, and let it average over many passes of the eddies.
- `mesh.section` with `by_type` says what the cells on a plane are: shape, boundary layer (1 on the wall) and size, with
  the whole mesh's `counts` of each kind. A quick way to see whether layers and cubes came out where you wanted them.
- One mesh is no proof. `mesh.study_create` runs three sizes and says how far the answer still moves.
