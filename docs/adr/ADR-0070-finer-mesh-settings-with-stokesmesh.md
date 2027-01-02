# ADR-0070 · Finer mesh settings, with StokesMesh

**Status:** proposed · 2026-12-25 · (amends ADR-0032's layer and tetrahedral limits; relies on ADR-0024 basis, ADR-0043 Gmsh)

## Context

Commercial meshers let a user say how thick the layers are in several ways, size cells by curvature and by the cells
across a gap, close a leaky part before meshing it, and choose what cells the mesh is made of. cfMesh could do little of
this. StokesMesh is our open-source fork of it (GPL, a separate program), and it can.

Stokes stays closed. It writes StokesMesh's dictionary and runs its programs; it shares no code with it.

## Decision

1. **Every new setting is off by default and sits on `mesh_settings`** (`stokes/mesh/controls.py`). The ones that are on
   travel on the snapshot as one record, `controls`. The basis hashes it only when it is not empty, so a project that uses
   none of them keeps its dictionaries, its steps and its basis.
2. **A setting the chosen mesher cannot honour is refused by name** (`mesh.control_unsupported`), never dropped.
3. **The tool stands for the release.** An older cfMesh reads a dictionary with words it does not know and leaves them
   out in silence. So a job that uses any of these settings starts with `stokesmesh --version`, and a host without it is
   told what to install before anything is meshed.
4. **The agent matches whole argument lists** for `stokesmesh` and `surfaceFeatureEdges` (`flags.ARGV_PATTERNS`). Paths are
   the job's own case or its one surface; everything else is a number or a patch name. The tool's commands that take other
   cases or write exports are not allowed.
5. **Tetrahedra may have layers**, with StokesMesh. A wall may ask for up to 50 layers (10 before).
6. **With a first height and one of the finer layer settings, the height is exact.** Alone it stays the cap it was, so an
   existing mesh does not change.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Turn sharp edges and improvement on for everyone | It would make every stored mesh stale and fail on installs without StokesMesh. To be looked at again once a FoamWin release has it. |
| Detect the release from the mesher's own bytes, as the GPU solvers are | The tool is needed anyway for the finishing steps, and asking it is simpler. |
| One text box for extra dictionary entries | It would be an unchecked way into the case, and an agent could not find what is there. |

## Consequences

- No released FoamWin has StokesMesh yet. Until one does, these settings are refused with that reason on Windows.
- Checked on the Flanged pipe sample on native Windows with a development build: eight groups of settings, each through
  the app's own job, each passing `checkMesh` (`tests/engine/test_mesh_controls_engine.py`). Not checked on Linux through
  Stokes, over MPI, or on a part with several bodies.
- What each setting does to the cells is measured in StokesMesh's own tests, not here.

## Addendum, 2026-12-26: bodies meshed one at a time

`separate_bodies` meshes every body of a multi-region set-up on its own (`stokes/mesh/apart.py`) and
couples them with `stokesmesh couple`. Each body keeps its own type of cells (`body_mesher`), sizes and
layers; the faces of a shared wall need not match, because OpenFOAM's `mappedWall` shares the heat by
overlap (`method intersection`). The record and the finished case are the ones a split mesh has, so the
run, the results and the checks after it are unchanged.

- **Sharp edges are always marked** on these bodies: a rounded edge on one side is not the other's wall.
  `couple` refuses a pair whose areas differ by more than 5 %.
- **A tagged wall can be a shared wall**, in the split mesh too: `fluid_volume` tags the walls it finds,
  and snappyHexMesh refused such a set-up with "shares no wall". A wall with its own temperature or heat
  stays the user's.
- **Checked** on oil through a square duct in a steel block with one side at 350 K, to a residual of
  1e-7: 28.9 W on hexahedra in both bodies, 29.0 W on hexahedra against tetrahedra, 28.4 W on
  snappyHexMesh's split mesh, whose shared wall is 2 % smaller. **At the default stopping limit the same
  runs read 23 to 28 W**: a flow with solids needs a tighter one. That is not changed here.

## Addendum, 2026-12-26: changes to the finished mesh, and periodic sides

`mesh_edit` nodes under `/mesh/edits` (`stokes/mesh/edits.py`) are made by `stokesmesh` between the mesher and
`checkMesh`: a thin plate, copies, the mirror half, an opening carried outwards. Plates are cut before the mesh is
improved, copies and extensions made after. **A plate belongs to an existing wall** and takes its conditions on both
sides; it has no boundary of its own yet. A boundary of kind `cyclic` is now meshed and solved: the two sides' faces
are matched after the mesh is made, and a pair that does not correspond is refused by name.

Checked on a 20 x 10 x 60 mm duct in 2 mm cells: volumes and areas after each change against the hand-worked ones; and
creeping flow between periodic sides, 74.5 Pa against 72 Pa for the developed channel plus its entrance. The OpenFOAM
solvers take periodic sides; the coupled and GPU engines refuse them. A flow periodic from inlet to outlet has nothing to
drive it yet.

**2026-12-27:** five more kinds. `shift` moves, turns or scales a boundary and the cells round it with it
(`stokesmesh morph`); boundaries that do not touch it stay. `reassign` gives the faces of a boundary inside a box to
another one; both have to be the project's own, so that every face keeps a condition. `join`, `collapse` and `nudge` are
repairs by hand and take **a place, not a number**, because numbers are another mesh's after the next run. They come after
the mesh is improved, a shift before. The lost-volume warning is silent once a change makes another volume.

## Addendum, 2026-12-26: shared topology

`shared_faces` meshes several bodies as one, inside their common outer surface, and `stokesmesh share` cuts that mesh
apart along the walls between them: points move onto the walls' edges and corners, then onto the walls, and the cells a
wall still crosses come apart along it. Both sides then have one set of faces, which `mappedWall` matches face to face.
Layers grow in each flow by itself afterwards (`generateBoundaryLayers`, on a region's own mesh); they grow inwards, and
`layers-finish` refuses a mesh whose shared wall changed.

One mesh has one type of cells and one base size, so a body cannot have its own here: that is what `separate_bodies` is
for. snappyHexMesh gives shared faces too, without layers at them and without keeping the edges of the inner walls.

Every body keeps its region's name: its folder, its cell zone in the whole mesh, its walls (`<a>_to_<b>`) and its zone
in a Fluent mesh. Only shared walls get layers: a layer on a wall beside one would split its faces, which the body on
the other side has too.

**Checked** on the oil and steel case above. At 2 mm the oil takes 30.0 W with shared faces and two layers, against
28.9 W on two meshes and 28.4 W on snappyHexMesh's; refined, it takes 31.3 and 31.8 W, so the answer is near 32 W.
Two flows in one block, with layers, are sound on all three types of cells (largest non-orthogonality 33 to 67 degrees).
The volumes of a square channel and its block are exact; a round one loses what straight cell edges lose on a circle.

**Known limit.** Hexahedra keep a square opening exactly. Tetrahedra and polyhedra can cut across its corners where the
wall meets the outside: up to 2 % of the opening with 8 tetrahedra across, 0.25 % with 16, 0.3 % with polyhedra. A
velocity inlet then carries that much less.

## Addendum, 2026-12-26: Stokes writes Fluent meshes itself

At the owner's request the Fluent export no longer needs StokesMesh. `stokes_agent/fluent_mesh.py` reads the finished
`polyMesh` and writes the ASCII `.msh` from the format's published description (ANSYS Fluent User's Guide, "Case and
Data File Formats"). The model sends what the mesh does not know: each boundary's Fluent type, which regions are solid,
and the name of a mesh with one region (`stokes/run/fluent_zones.py`).

- Every region and every body set apart inside a flow is a cell zone under its own name. Fluent takes small letters,
  digits and a few marks; other characters become a hyphen.
- Faces that two domains share are one zone, `<a>-to-<b>`: a wall when either is solid (Fluent makes its shadow), else
  `interior`. Walls whose faces do not match (`separate_bodies`) are written as `interface`, and the README names them.
- `mass_flow_outlet` and a device's intake become a pressure outlet: the nearest type every Fluent version has.
- **Which way a face turns.** The guide's text says the thumb points to c1. OpenFOAM's writer and VTK's reader have it
  to c0 in 3D, and so do we.

**Checked:** read back by OpenFOAM's `fluent3DMeshToFoam` ("Mesh OK", the same cells, zones and volume) for
hexahedra, tetrahedra and polyhedra with layers, and by VTK. VTK 9.6.2 on Windows stops on any polyhedron, on two plain
cubes as well; 9.2 reads them. Two million cells take 10 s to read and 8 s to write. **Not checked:** Fluent itself; there
is no licence here. 2D meshes go out as the one-cell-thick 3D mesh they are, front and back as symmetry.

## Addendum, 2026-12-26: a mesh from a Fluent file

`stokes/mesh/fluent_file.py` reads a `.msh` (text or binary, 3D, any cell shape) from the same published description.
`geometry.import` makes one part per domain, with one face per named zone, and `mesh.use_zones` makes the regions and
boundaries and chooses the mesher `file`, which runs no mesher: the driver stages the file's own cells.

- **The patches come from the project's boundaries, not from the file.** The import keeps each domain's zones on its part
  (`meta["mesh_file"]`), and a boundary that is changed, renamed or joined with another in Stokes changes the patch. The
  file itself is read again only when the case is written, so an edit of the model costs nothing.
- **Walls.** A wall and its shadow on the same points are one shared wall again. A wall inside one flow is an outside face
  of each side. Fluid domains with nothing between them are one flow and one body, and a note on the part names those
  that were joined: a rotating or porous zone set apart that way has to be set up again.
- **Several bodies** are split by `splitMeshRegions` as for snappyHexMesh (ADR-0042). Every body needs a region.
- **Large files.** The agent read no staged text over 8 MiB, which is about 100,000 cells. The five files of a mesh may now
  be larger, under a stricter rule than the scan: every byte is read against a closed set (`docs/engineering/security.md`).

**Checked** with a file written straight from the published format by the tests, not by Stokes' own writer. A duct of 4,000
cells gives 64.1567 Pa, and the same grid made by blockMesh 64.1567 Pa. Heat through a steel plate into oil is the same with
the wall kept either way (10.4 W at 1 mm, 11.7 W at 0.5 mm). Thirteen files from Stokes' writer, polyhedra included, pass
`checkMesh`. **Not checked:** a file written by Fluent. **Refused by name:** `.msh.h5`, 2D, hanging nodes, periodic pairs.

## Addendum, 2026-12-26: layers that end, step and even out

Found by trying cfMesh's own switches on shapes that need them, before offering them.

- **A wall's own number of layers.** Where two walls meet without a corner cfMesh gives both the larger number: a wall set
  to 2 beside one set to 5 got 5, and nothing said so. With different numbers in the project the writer now sets
  `allowDiscontinuity` on every wall. This is a correction, not a setting, and such a project is to be meshed again.
- **Layers beside a bare wall.** With none on the second wall the mesh failed `checkMesh` (skewness 12 to 21) on every
  cell type. StokesMesh now puts one row of whole cells there. An older cfMesh still has the fault.
- **Evening out.** cfMesh undid it at any rise in the worst skewness (0.968 to 0.971 on a pipe). `layer_smoothing: limits`
  sends two limits instead, 2 and 65 degrees unless set. On that pipe the finished mesh then had even layers and a lower
  skewness, 1.52 for 1.77. The default stays as it was. cfMesh's other smoothing numbers changed nothing measurable, so they are not
  offered.
- **`open_touching`** also keeps places narrower than a cell: cfMesh looks for touching places only then.
- **`directional`** is cfMesh's box scaling: thin along one axis, back to full size outside the box.

## Addendum, 2026-12-26: the exact shape

A mesher follows a part's triangles, so cells smaller than its flats reproduce the flats.

- **`surface_detail` on a part** (`geometry.surface_detail`): `standard`, `fine` or `finest`, at least 60, 120 or 240 flats
  round a circle. The final pass alone is cut finer, with half or a quarter of the angle and the distance to the surface in
  step with its square. The shape's version, face numbers and tags stay; the detail is part of the mesh basis, so a kept mesh
  is stale. An undo cuts the surface again. A mesh file and an implicit body have no exact shape and are refused by name.
- **A mesh waits for a surface being made**, by a read or a feature's run, or says which one on the server's own thread.
- **`curvature_source: exact`**: the geometry worker reads the curvature off the CAD faces (`stokes/geometry/curvature.py`)
  and divides each face until a piece is half the cell wanted there; the points go to the mesher as `sizesFrom`, like the
  sizes along edges. It runs in the preparation, never in the check for staleness, which needs only the rule and the version.

**Measured.** A 20 mm pipe in 0.5 mm cells is 8.1 um off the circle at `standard` and 1.6 um at `finest`. On a cylinder, a
fillet and a ring both sources give the same mesh. On a NACA 0012 section at 15, 8 and 4 degrees the exact shape gives
3,524, 8,988 and 15,732 cells where the triangles give 9,786, 27,248 and 63,726: a spline's triangles look bent along its
nearly flat sides. The default stays `triangles`, which costs nothing and works on any part.

## Addendum, 2026-12-26: edges that are no corners

`mark_edges` marked every place as sharp as the feature angle. A scan or a casting has such places all over, and cells held to
them are poor. Two ways to leave them out, both only while edges are marked: `shortest_edge`, a length below which a group of
joined edges is a dent, and `sharp_edges: smooth` on a wall, for a face with no corners inside it. The border between two walls
always stays. Both are options of StokesMesh's `surfaceFeatureEdges`; an older one refuses them.

**Measured** through Stokes on a 40 mm block with ten bumps on its top, tetrahedra of 1.2 mm: the worst non-orthogonality is
74.7 degrees with every edge and 60.7 with the bumps left out either way. Hexahedra and polyhedra change little.

## Addendum, 2026-12-26: structured blocks

The mesher `structured` (`stokesmesh blocks`) lays one regular grid of hexahedra straight on the surface. No cell is cut, and the
sort of body is found, not asked for:

- **Every face square to three directions**, turned or not: the planes of the faces cut space into blocks and those inside are
  filled. A duct, an enclosure or a heat sink comes out exact. This is the multizone method for such bodies; there is no splitting of
  a free-form body into blocks, and it is refused with the types that take it.
- **One outline carried through**: four corners with straight or bent sides (mapped faces), round or oval (a square core in a
  ring), or the ring between two outlines.

Cells grow from the walls by the layers' ratio until they have the base size, so the layer settings give the first cell and not a
number of layers of their own. One grid runs through the whole body: a wall cannot have its own height, and no place can be refined;
both are refused by name.

**A porous block** (or any zone's body inside a square-edged flow) becomes a cell zone of regular cells between its own planes.
Until now only snappyHexMesh took a body inside the flow. `mesh.advise` proposes the type when every face is square.

**Measured.** Volumes are exact to 1e-9 on square bodies; a pipe's cells are 20 degrees off square at worst. Slow oil through a
10 mm pipe loses 7 % more than Poiseuille's law for its 60 mm, the entrance included. A porous block fills a duct: -0.3 % from its law at 1 mm
cells and -1.1 % at 2 mm, where the solver loses a quarter of a cell at the block's two ends.

## Addendum, 2026-12-26: bodies at the same time

`separate_bodies` with two or more cores runs one `stokesmesh bodies` step: as many bodies at once as there are cores, the cores
left over as threads for each. cfMesh gains little from threads alone, so this is where the cores help most. It is used when every
new body needs only its edges marked, its mesher and its cells improved, with the same settings for the first and last; any other
body puts them all back to one after the other. The time is that of the slowest body.

## Addendum, 2026-12-26: tilted faces, tiny details, fitting, 2D and recipes

- **`align_cells: along`** on one flat boundary turns the part to the grid before `cartesianMesh` and the mesh back afterwards. Hex-dominant
  only, one body, and with nothing placed by coordinates (refined volumes), which would have to be turned too. A duct tilted by 25 and 15
  degrees comes out as well as an untilted one: average non-orthogonality 3.8 degrees, against 8.8.
- **`surface_step: pinch`** closes up edges, steps and slivers below a size (a tenth of the base size by default) and leaves the rest alone.
- **`fit_passes`, `fit_step`, `fit_move`, `fit_smoothing`** write `surfaceFitting`. They seldom help: on a dented test part the worst angles
  changed by less than a degree. They are there for the part on which the usual way goes wrong.
- **2D with the swept type** (`two_d: planar`): one cell between `empty` sides, with layers in the plane. With `separate_bodies` it is the
  way to several domains in 2D: every body is a slab between the same two planes. Checked on oil under a heated cover, one cell through:
  0.123 W, inside the 0.121 to 0.125 W of the hand calculation, and 12.3 Pa against 12 Pa plus the entrance.
- **A swept body's corners are marked.** One that lay inside a single boundary was cut off, and a duct came out 1.25 % small.
- **Lines that are no sharp edge** need no setting: mark the area on the CAD face (`"type": "patch"`) and make it a boundary. The cells end
  on its rim.
- **`mesh.recipe` and `mesh.apply_recipe`** hold the whole set-up as one JSON document, saved under a name or passed about. Boundaries and
  bodies are kept by name; what another model has no place for is left out and said. `mesh.edit_move` changes the order of the changes.
- **Structured blocks along an axis:** outlines one inside another (a stepped shaft, an orifice, a flange) are filled ring by ring, zones
  inside included. Branches and outlines side by side are still refused.

## Addendum, 2026-12-26: the mesh is checked on many cores

`checkMesh` runs on one core and was most of the time to a large mesh: 78 min 52 s on 23.3 million structured cells, whose cells
took under a minute to make (measured while other jobs ran on the machine). `stokesmesh check` makes the checks `checkMesh` makes
without options and prints the same report, so the same parser reads it. The same mesh takes it 2.9 s on 32 threads.

Through Stokes that mesh now takes 4 min 46 s in all, 71 s of it the job, on a busy machine; it was about 81 minutes.

- **It is the default** (`mesh_check: fast`), on the `cores` of the mesh settings. `mesh_check: openfoam` runs `checkMesh` instead.
- **The host says whether it has it** (`mesh_check` in each install of the host record). The agent looks for the command in the program's
  own `--help`, because releases without it carry the same version number. Without it, or with an older agent, `checkMesh` runs.
- **The result says which one ran** (`quality.checked_by`; the Quality page shows it).
- One difference: OpenFOAM 14's `checkMesh` never reports a boundary that is not closed (it passes `true` where a limit belongs).
  `stokesmesh check` prints that line and does not count it as a failure.

## Addendum, 2026-12-27: the rest of what StokesMesh has

Measured on a 20 x 10 x 60 mm duct at 2 mm with FoamWin win.23 (`tests/engine/test_mesh_last_gaps_engine.py`).

- **A mesh goes on from its preview** (`stokes/mesh/resume.py`). The new job copies the preview's `constant/polyMesh`, whose
  `meshMetaDict` says which steps are done, and `workflowControls` has `restartFromLatestStep yes`. Hexahedra come out the same to the last
  digit, tetrahedra and polyhedra within 3 micrometres (the rounding of the files between). Polyhedra from the `sizes` preview do not (50
  points more in 21,892), so that one starts again. A fingerprint of everything before the stop is kept with the preview; layers, repairs,
  cell shapes and changes to the mesh may differ, nothing else. **It happens by itself**, since the mesh is the same; `from_preview` insists or
  forbids. A replay always starts from the beginning.
- **Layers on an opening** need the boundary's own `layers`: nothing is inherited there. Four layers on the inlet were four rows more, 192
  cells each, with an inlet or a symmetry plane alike.
- **`mark` and `open`** (`mesh.edit_add`) are `cut-plane --name`, `zone-from-patch` and `open-faces`. A marked plane is made before the repair of
  bad cells; joining cells or changing their shapes would lose it, so that is refused.
- **`join_bad_cells`** adds `--join` to the repair. Refused where the mesh has named sets of cells.
- **`wrap_centre` and `wrap_size`** limit the covering of gaps to one box, for the wedge between a wheel and the ground.
- **AVL FIRE** files are written by cfMesh's `meshToFPMA`, on a copy of the mesh, because it writes into its case. FIRE has not read one here.
- **`thicken`** is an operation of the modeller (ADR-0065) and not a step of the mesher: a sheet with a thickness is a body to work on.

## Addendum, 2026-12-27: bodies meshed by themselves and placed in the flow

Overset meshes are used so that a body can be meshed once and put anywhere. OpenFOAM 14 has no solver that interpolates between
overlapping meshes, and none was found for it, so **we do not make overlapping meshes**. `place` (`mesh.edit_add`) gives what they are
used for as one ordinary mesh that every engine takes (`stokes/mesh/placed.py`):

1. The body is a part of its own: a small volume of fluid round the thing, with its own boundaries, sizes, layers and cell type
   (`body_mesher`, `body_base_size`). It is meshed first, in its original place, and put away.
2. The flow's mesh is made as if the body were not there.
3. `stokesmesh insert` turns and moves the body's mesh, takes the flow's cells out there with a cell or two of room, and fills the gap with
   tetrahedra. All other cells of both stay as they are.

**A new place or angle does not mesh the body again:** its hash leaves the place out, and the finished job's mesh is taken, as for bodies
meshed apart.

| Drag of a 10 mm ball in a 60 x 60 x 120 mm tunnel, Reynolds number 10 | Coefficient | Cells |
|---|---|---|
| Cut out of the tunnel, refined there | 4.470 | 24,000 |
| Placed | 4.446 | 28,343 |
| Placed 7 mm to the side and turned by 25 degrees | 4.454 | 28,750 |

- **For** the hex-dominant, tetrahedral and polyhedral types, one flow, 3D. The body needs room to every wall: a wing that spans the tunnel
  cannot be placed.
- **Not for movement during a run.** Rotors have their own way (ADR-0057); for anything else each position is a mesh and a run.
- Needs a StokesMesh with `insert` (`mesh_insert` in the host record), which FoamWin win.23 has not.

## Addendum, 2026-12-28: every cell split

`split` is one more change to the finished mesh (`mesh.edit_add`): `stokesmesh multiply` divides every cell at its
corners, a cube into eight, up to three times over. It is mesh multiplication (Houzeaux and others, 2013).

- **What it is for:** a mesh far larger than a mesher makes in the same memory and time, and a second mesh for
  comparison whose cells are exactly half as large everywhere.
- **What stays:** boundaries, layers and the shape, down to its facets. Splitting does not go back to the CAD, so a
  curve needs enough cells first. The first layer is half as high after each time.
- **What it costs:** the estimate counts eight cells for each, checked against `max_cells`. Cells that are turned over
  in a corner are put right where the points around them may move; in tight places of a polyhedral mesh a few faces can
  stay wrong, which the mesh check reports. A mesh of tetrahedra and prisms had none after five times over.
- **A mesh too large for one computer** is made with the tool itself, not in a Stokes job: `decomposePar`, then
  `stokesmesh multiply` on the case, which does one piece at a time. Stokes keeps a mesh in one piece until the solver
  starts, and its results are put together again at the end, so a job is still bound by one computer's memory.

## Addendum, 2027-01-02: the wake behind a body

`mesh.refine_add` takes `wake`: the boundary of a body, the way the flow goes, how many body widths behind it the small cells
reach, how fast the region widens, and the size at its far end.

- **The node holds the intent, the mesh gets volumes.** `stokes/mesh/wakes.py` turns it into a row of boxes, or of cylinders when the
  flow is not along x, y or z, each time a mesh is made. So every mesher that takes volumes takes it without a word of its own, and
  it follows a body whose size is a parameter.
- **The direction is read from the largest inlet when the region is added, and kept.** A mesh that turned stale because an inlet was
  turned later would surprise; `mesh.refine_set` changes it.
- **A body's width is the smaller of its two sizes across the flow, leaving out one that fills the part:** a cylinder in a 2D slab is
  as wide as its diameter, however thin the slab. Found on the first real case, where the wake came out a fifth as long as meant.
- **Measured on a 1 m ball in 0.4 m cells, 0.1 m asked for in the wake:** 0.099 to 0.102 m with snappyHexMesh, cfMesh and the fill, along x
  and for a flow given as (1, 0.3, 0).

### The same day: cells fit for an LES

- **Two fields say whether a mesh is fine enough** (`agent/stokes_agent/eddies.py`). From a steady run, `eddyCells = k^1.5 / (epsilon D)`, `D` the
  cube root of a cell's volume: 5 is enough. From an LES, `resolvedShare = k_res / (k_res + k_sgs)`, 0.8 is enough (Pope, 2000). A model without
  a `k` of its own gets `k_sgs = (nut / (0.094 D))^2`, the one-equation model's relation.
- **An LES's own `k` is never taken for the steady kind**: it is only the part the model adds. The case's `momentumTransport` decides.
- **`mesh.adapt` takes `eddies` for a field**: every cell larger than a fifth of the eddies there is asked for at that size, no smaller than
  `smallest`. `share` has no say, for the sizes are known and nothing has to be chosen.
- **The cost is told first**: `cells_needed` counts the cells the mesh would have. Measured on a 10 mm duct at 20 m/s: 74,000 foretold, 80,000 made.
- **Not checked:** an LES run long enough for its averages to settle. That is for a larger computer.

## Addendum, 2027-01-02: a mesh from a Nastran file

`stokes/mesh/nastran_file.py` reads the solid and shell elements of a bulk data file from the published description of its entries, and
`stokes/mesh/element_mesh.py` finds the faces between the cells. From there on it is the Fluent import above: bodies, `mesh.use_zones`,
the mesher `file`. The next format written as elements needs only its own reader.

- **Names.** Nastran has none. Four programs write them in comments (ANSA, HyperMesh, Femap, Patran), and those are read.
- **Kinds are not guessed beyond the name.** `inlet`, `outlet`, `symm` and `wall` in a boundary's name decide its type; any other is left for the
  person. A body is solid only when the file marks others as fluid (`PFLUID`, `MAT10`).
- **Shells inside one flow are a wall on both sides.** Fluid bodies with no shells between them are one flow, as for Fluent, with the same note.
- **Refused by name:** `INCLUDE`, points in a coordinate system of their own, cells with a point twice or no volume, surface meshes.

**Checked:** one pipe and plenum written by Gmsh in its four field formats: 17,240 cells, the number Gmsh wrote, and the same volume each time.
A duct of 4,000 cells gives 64.1568 Pa, and blockMesh's the same. **Not checked:** a file from any of the four programs. The comments they write names in
are read as they are commonly known to look; a file that differs comes in with numbers for names, and its cells are right all the same.
CGNS is the addendum below.

## Addendum, 2027-01-02: refined in rounds until the answer stands still

`mesh.adapt_rounds` meshes, solves, refines by that run and goes round again, until every watched number moves less than `tolerance`
(1 %) from one mesh to the next, the rounds are used up, or a mesh would be over the cell budget. `mesh.adapt_result` is read at any
time; `mesh.adapt_use` puts the last mesh's refinement and its runs in the project. `stokes/api/mesh_rounds.py` is a study of meshes as
the independence study is, each level made from the one before.

- **What to refine by has names** (`agent/stokes_agent/criteria.py`): `wakes` (the total pressure, lost in shear), `shocks` (the speed over
  the root of the temperature), `heat` and `free_surface`; or any field, `U` unless told.
- **Calm cells may grow back** (`coarsen`): a cell whose jump is under a quarter of the smallest marked one goes to twice its size, never
  above the base size.
- **Each round starts from the last one's flow.**
- **A solve or a mesh that fails ends the rounds** and keeps what was reached; `mesh.adapt_resume` goes on from there.
- **Numbers that do not slow down are told as such.** A uniform speed at an inlet that touches a wall has no settled pressure drop: each
  halving of the cells adds the same amount (17.97, 19.40, 21.38, 23.17 Pa). `inlet_profile: developed` has one.

**Measured** on a duct that doubles in width, Re 50, cfMesh from 2 mm cells, share 0.5. The reference is a quarter of it in regular cubes of
1, 0.5 and 0.25 mm: 13.918, 14.083, 14.138 Pa, which go to 14.165 (observed order 1.6).

| Cells | Pressure drop, Pa | Off |
|---|---|---|
| even: 1,572 / 10,020 / 80,040 / 303,552 | 13.757 / 14.149 / 14.248 / 14.151 | -2.9 / -0.1 / +0.6 / -0.1 % |
| by `wakes`: 5,289 / 27,705 / 170,303 / 281,580 | 13.920 / 14.014 / 14.061 / 14.221 | -1.7 / -1.1 / -0.7 / +0.4 % |
| by `U`: 5,824 / 30,705 / 166,486 | 13.978 / 14.190 / 14.295 | -1.3 / +0.2 / +0.9 % |
| by `U`, no growing back: 5,824 / 31,817 | 13.978 / 14.224 | -1.3 / +0.4 % |

- **At 1 % it stops on `wakes` at 27,705 cells, 1.1 % off, and on `U` at 166,486, 0.9 % off.** A settled answer is about as far from the truth as the
  tolerance, no nearer.
- **Here the rounds beat no even mesh.** The flow has shear all over, and no small place to refine. What they save is trying sizes by hand.
  A body in a large space is where refining should pay; that is not measured yet.
- **`U` stays the default**: every run has it, and one duct is too little to prefer another.
- **Growing back saves little in a steady flow that starts coarse** (30,705 cells against 31,817). It is for a mesh refined for another flow.

**Corrected on the way:** every cell at a boundary of a cfMesh mesh was compared with the mesh's last cell, because those meshes write -1 as
the neighbour of an outside face. Refining by a run put small cells at every wall: 8,438 in the first round above, in place of 5,824.

## Addendum, 2027-01-02: words of the mesher's own dictionary

A mesher reads more words than Stokes has settings for. One of them is set as a recorded override (`stokes/mesh/entries.py`), in the
form an imported case's edits already have: `{file, path, value}`, kept in the mesh settings' `entries`.

- **A value is a typed token, never text**, so it cannot bring in a directive, a variable or code; the host's own check still reads
  the file that comes out.
- **Applied after the driver has written the file**, so it wins over the setting that writes the same word. It is in the mesh's basis;
  a project without entries keeps the basis it had.
- **Only files a mesher reads**: `meshDict`, `snappyHexMeshDict`, `surfaceFeaturesDict`, `blockMeshDict`. Not `controlDict`, and not for
  StokesMesh's own programs, which take no dictionary.
- **An entry of another mesher is kept and not used**, so changing the mesher and back loses nothing.
- **Not for several bodies meshed one by one**: each has its own dictionary, and the entry would not say which.
- **A word the mesher does not know is not noticed.** Stokes has no list of every word, and the meshers ignore what they do not read.
  The mesh's warnings name the entries it was made with.

## Addendum, 2027-01-02: what is placed about a tilted part, and several bodies

- **Refined volumes and sizes at points are turned with the part** (`stokes/mesh/turned.py`). StokesMesh turns a surface that is alone;
  where something is placed by coordinates Stokes works the turn out, stages the surface, the volumes and the sizes turned, and hands the
  program the turn to take back. A box is written as a tapered box that does not taper, the one shape with a direction of its own.
- **Bodies meshed apart each have a boundary of their own to follow.** They are then meshed in turn and not side by side.
- **Measured:** a duct tilted by 25 and 15 degrees with a refined box has 3.1 degrees between a face and the line across it on average,
  against 7.4 left free; a tilted block with a channel twisted by 30 degrees 3.7 in the metal and 3.5 in the water, against 9.2 and 8.9.
- **Still refused:** shared faces (one grid), volumes together with several bodies, a surface that is cleaned or wrapped first together with
  volumes, cells thin one way in a box (that word has no direction), cells sized by a run, and 2D.

**Corrected on the way:** sizes taken from the exact shape's bends were not turned, so with a tilted boundary small cells came out in the
wrong places.

## Addendum, 2027-01-02: a mesh from a CGNS file

`stokes/mesh/cgns_file.py` reads a CGNS file from the published standard, and from there on it is the Fluent import above. CGNS files are
HDF5 files, and nothing in the standard library reads those: **h5py is a new dependency**, with the owner's consent (BSD-3-Clause; its wheels
hold HDF5 and zlib). VTK's own CGNS reader was the other way, and it leaves out the names of the boundaries.

- **Read:** zones of plain elements (any order, by their corners), of polyhedra (`NGON_n` with `NFACE_n` or `ParentElements`) and of regular
  blocks, with lists as CGNS 4 and as older versions write them. The signs of a polyhedron's faces are checked against its volume, for
  programs differ.
- **Names.** A boundary has its family's name, or its own, and the type its `BCType` says. CGNS has no word for a solid: a body is one only when
  its name has `solid` in it, or a `Descriptor_t` called `Kind` says so, which StokesMesh writes. The bodies within one zone are its `ZoneSubRegion_t` sets of cells, which StokesMesh writes, or the volumes Gmsh lists
  among its boundaries.
- **Joined where the file says so**, point to point, and where the two points are at one place. A periodic pair stays two boundaries.
- **The unit** is the person's, else the file's, else metres with a note. The app therefore does not ask.
- **The file cannot lead out of itself** (`stokes/mesh/cgns_tree.py`): links to other files, values kept in them, and filters HDF5 would load a
  plug-in for are refused, and what the datasets say they hold is added up before any is read.
- **Refused by name:** 2D meshes, ghost points, zones that overlap or meet without sharing faces, polyhedra beside plain elements, and the
  older ADF form, for which the message names the tool that turns it into HDF5.

**Checked** on files from the two writers at hand: Gmsh (tetrahedra of both orders, hexahedra, regular blocks) and StokesMesh (187,123
polyhedra), each with the cells, volume and boundaries of the mesh it was written from. **Not checked:** a file from Pointwise, ICEM or
STAR-CCM+, which are read by the standard alone.
