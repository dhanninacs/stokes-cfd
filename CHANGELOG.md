# Changelog

All notable changes to Stokes are recorded here. The format follows Keep a
Changelog; versions follow semantic versioning.

## Unreleased

### Added
- **Stokes Cloud** (Settings > Compute): sign in with your account in the browser, see your credit, start a machine with a large GPU and run on it like on any other computer. Credit is bought on the website; your own computer stays the default, and nothing is sent unless you sign in. Before a start you see the most it can cost, what your credit buys, and what becomes of the results; you are warned before the machine ends. The service is not open yet, and until it is the app says so.
- **Import a CGNS mesh** (`.cgns`; File > Import, or `geometry.import` then `mesh.use_zones`): plain elements, polyhedra and regular blocks, in the file's own unit, with its bodies, boundary names and boundary types. Zones the file joins point to point become one mesh.
- **A CGNS mesh of several bodies keeps them**: `mesh.export` writes which cells are whose and which bodies are solid (with the next StokesMesh), and import reads it.
- **The whole case can come home from another computer by itself** (Run card > Bring back; `bring_back`): with its last or every saved time, into the project's `brought-back` folder, when the run ends.
- **A large steady run can make its own start** (Run card > Start from > A quick coarse run; `initial_fields: coarse`): Stokes meshes and solves the case with cells twice as large first and starts from that flow. It can help where the flow turns or separates; a straight duct is quicker from Automatic. The Run card then shows both pressure drops.
- **Starting a steady run from one on another mesh is much quicker**: the fields go over in 8 seconds where they took over three minutes (351,000 cells).
- **Cells along a tilted face go with refined volumes, and with several bodies** (`align_cells`): the volumes lean with the part, and bodies meshed separately each follow a face of their own.
- **Fixed: sizes from the exact shape came out in the wrong places when cells followed a tilted face.**
- **A box's, cylinder's or sphere's size and position can follow parameters**, as the Create menu's shapes do: each length takes a unit, an expression or a named parameter, and a study can vary it. The seed point of a fluid volume too. Projects of earlier versions open with the same numbers and nothing to rebuild.
- **Words of the mesher's own dictionary** (`mesh.entries`, `mesh.entry_set`, `mesh.entry_reset`): what cfMesh, snappyHexMesh or blockMesh can do and Stokes has no setting for is set as a recorded entry, which undo takes back and a mesh trial can compare.
- **Compare meshes side by side** (Mesh > Compare meshes): half or twice as many cells and other mesh types are meshed on copies, their cells and quality stand in one table, and one click takes the best. `mesh.try_remove` deletes a comparison with its meshes.
- **Check that a steady flow is stable** (Results > Check it is stable; `run.start` with `push`, then `run.stability`): a steady run can converge on a flow that is not the one you would see, such as an evenly split jet in a duct that widens. The check pushes the flow out of balance, solves again and says whether it came back.
- **Large cases go to another computer compressed**: a mesh takes a little over a quarter of the time on the line.
- **Fixed: giving a condition to a face that already had a name made a second boundary over it**, and the set-up check then asked for the overlap to be sorted out. The named boundary takes the condition.
- **Fixed: steady runs with heat that hovered above their residual target.** The thermal engine's solvers follow the target, as the flow solver's do: a heated duct with a porous block converges in 123 iterations where it ran to its limit at 1000.
- **Fixed: a cut, streamlines and iso-surfaces of a turning rotor had no velocity** and were drawn grey.
- A body that only marks a zone (a rotor's volume, a filter's) is drawn faint, so the fluid and its faces show through it. A rotor whose mesh turns in a steady run is told *make the run transient*, not to be deleted.
- **Fixed: Shift-click on a face in the guided Boundaries list replaced the pick.** It adds the face, as in the view.
- **Fixed: switching heat transfer off left the thermal solver chosen**, and the case could not run. It goes back to the flow solver.
- **Fixed: the view showed the last run's pressure drop while a new one was running.**
- A heat exchanger is called `<body>_exchanger`, and the check says what one still needs (*give box_2_exchanger a conductance*).
- **Mesh every body** (Mesh card): a switch for the mesh types that mesh the fluid alone unless told otherwise. A body with a material that a mesh leaves out is now named, by the card, by `mesh.precheck` and in the mesh's warnings.
- **Fixed: bodies that overlap were meshed as if they touched**, and the run stopped at its first step. The mesh is refused, both bodies are named and the way out is said.
- **Fixed: the guided Mesh card said nothing when a mesh was refused before it started.** The reason stands under the button.
- **The whole sentence a solver stopped with**, where only its first line was shown.
- **Fixed: a boundary's speed box was squeezed by the temperature's** in the guided Boundaries card.
- **Fixed on Windows: removed mesh studies and refinement rounds left part of their files on the disk.**
- **Fixed: the key numbers stayed away when Results was open while a run was solved.**
- **Fixed: the plot of a monitor drew its axes and no curve.**
- **End the run when settled** (`monitor.settle`, a button under Monitors): a steady run ends once its pressure drop, outlet temperature or your own monitors stand still, in place of spending every iteration on a residual target it may never meet. The run then says what that saved, such as "pressure_drop settled at 308 of 2000 iterations".
- **Refine until it settles** (`mesh.adapt_rounds`, and in the app under the mesh's sizes): mesh, solve, refine where the flow changes most, and again, on a copy of the
  project, until the pressure drop or the numbers you name move by less than 1 %. It follows wakes, shocks, heat, a free surface or any field, lets cells that are
  not needed any more grow again, says how it ended in a sentence, and one click takes the last round over.
- **Import a Nastran mesh** (`.nas`, `.bdf`; File > Import, or `geometry.import` then `mesh.use_zones`): the run uses the file's own cells, bodies and named boundaries, as with a Fluent mesh.
- **Is the mesh fine enough for an LES?** (Results > Mesh for LES; `results.les_check`): after a steady run, how many cells lie across the large eddies, in how much of the volume that is enough, and how many cells the rest would take; `mesh.adapt` with `eddies` refines there. After an LES, how much of the turbulent energy it resolved. Both are also variables to colour the model by. An LES run with time averages now also averages the squares of the velocity's swings.
- **The wake behind a body, refined in one step** (`mesh.refine_add` with `wake`, or Refine a region > Wake behind ...): smaller cells round a boundary and behind it, the way the inlet blows, widening, with larger cells at the far end if asked. It follows the body when a parameter changes its size. Hex-dominant, tetrahedral and polyhedral types, snappyHexMesh, and the fill from a surface mesh.
- **Surface mesh, then fill: smaller cells in one place.** A box, a ball, a cylinder or the space near a boundary can be refined with this mesher too, such as the wake behind a body. Needs FoamWin win.26 or later.
- **Every run starts from fields picked for its case** (Start from: Automatic, the new default of `initial_fields`): potential flow for steady flow through given openings, and for steady natural convection in a closed space a few iterations of a thicker fluid first, without which it could blow up. Runs in time, and cases nothing was measured for, start at rest as before.
- **Filling a volume without Gmsh** (`filler`, with the mesher `filled`): StokesMesh can make the tetrahedra itself, on all cores, and does so by itself where Gmsh is missing or fails. Needs FoamWin win.30 or later; older ones use Gmsh as before.
- **Assistants cannot set up or trust a remote host**: `host.add`, `host.keygen`, `host.trust`, `service.sign_in` and `service.start` refuse an MCP client and the assistant in the app, which are told to ask you. The window and the CLI are unchanged.
- **Settings > Compute checks hosts**: a Check button on the default host and on each remote host runs `host.check` and says what it can run (OpenFOAM, the GPU engines, the GPU found), each missing piece with its fix, and what the host has been used for (`host.usage`). "Stokes' SSH key" shows the public key to add on a host (`host.keygen`).
- **Setting up a GPU host, step by step**: `host.keygen` makes the key Stokes logs in with and gives the line to install on the host; `host.check` says whether a host is ready (reachable, key trusted, agent, OpenFOAM, GPU, GPU programs) and what to do about each thing that is not, without ever trusting a host itself.
- **A GPU host that stays ready**: `stokes-agent --serve --state-dir <dir> --no-idle-exit` runs the agent under a supervisor such as systemd: in the foreground, with no idle exit, stopping its jobs and itself on SIGTERM. Stokes uses an agent that is already running on a host and starts one only when none is. `docs/protocol/host-contract.md` says what a machine must provide. It has not been run under systemd yet, and a restart interrupts running jobs.
- **Solve on another machine than the one that meshed:** the mesh is carried through this computer (up to 1 GiB), so a run can go to a GPU elsewhere without meshing there.
- **Cells coloured by what they are**: where a section cuts the mesh, boundary layers are red to amber from the wall up, cubes blue, polyhedra green and tetrahedra violet, darker or lighter with their size, and a legend says how many there are of each. Section > Cells changes to the regions, which a mesh of several still opens with. Side by side colours meshes the same way. (`mesh.section` has `by_type`.)
- **Split every cell** (`mesh.edit_add` with `split`): the finished mesh made finer, each cell into eight, up to three times over, without meshing again. Layers and boundaries stay. Needs FoamWin win.25 or later.
- **Side by side** (Mesh and Results panels, or the command palette; `compare.cut`): two meshes or two runs cut by the same plane, moved and zoomed together, on one colour scale. Point at a place to read both values and their difference. **Save as a page** (`compare.page`) writes them as one file that opens in any browser, without Stokes, to send to somebody.
- **Place a body in the mesh** (`mesh.edit_add` with `place`): a wing or a sensor is meshed once with its own sizes and layers, then put into the flow's mesh, turned and moved, as often as you like. A new place or angle does not mesh it again. Needs FoamWin win.24 or later.
- **Cubes right up to a square outer box** (`outer_box`, with the mesher `filled`): for the flow round a body in a large box, only the space near the body is filled with other cells. By itself where the box is square and nothing touches it. Needs FoamWin win.24 or later.
- **The finished mesh goes on from its preview**: after a look at the cell sizes, the surface or the first layers (`stop_after`), Generate takes the mesh up where it stopped when only later steps changed. `mesh.generate` has `from_preview` to insist on it or to start again.
- **Thicken** (`thicken`; Feature > Thicken): an open sheet, such as an imported mid-surface, becomes a solid of the thickness you give, on both sides or one.
- **Layers on inlets, outlets and symmetry planes** that ask for them, with the hex-dominant, tetrahedral and polyhedral types.
- **Marked faces** (`mesh.edit_add` with `mark` and `open`): faces on a plane or of a boundary get a name in the mesh, and a marked plane can become a wall.
- **Join cells that stay bad** (`join_bad_cells`), **cover a gap in one place only** (`wrap_centre`, `wrap_size`), and **export a mesh to AVL FIRE** (`fire`).
- **A surface mesh first, then the volume** (the mesher `filled`): even triangles on the part, which you can look at by themselves (`stop_after: surface`), then polyhedra, tetrahedra or cubes with either, filled in from exactly those (`volume_fill`). Layers start from an exact first height, slide along openings and run out where they do not fit. It works on all the cores set, needs a StokesMesh newer than any FoamWin release so far, and meshes one body. In a slow pipe flow the polyhedra were within 0.1 % of the exact friction; tetrahedra read 9 to 11 % high.
- **What is wrong with a mesh, where, and what layers it has** (`mesh.quality`: `problems` and `layers`; the Quality and Layers pages): after every mesh the worst cells are named with their place, and the layers are measured on the mesh itself, for every mesher: how many, how high the first is, on how much of each wall. A first layer more than a quarter off the height asked for gives a warning. Needs FoamWin win.23's.
- **Find small details and take them away** (`geometry.details`, the `clean_up` operation and `cad.build` feature; Find small details on the Geometry card): holes, pockets, studs, fillets, chamfers, narrow strips, short edges, hollows and loose bodies by kind and size, with the sharp places where boundary layers end. Details with an inlet or another boundary on them are spared, and faces you pick are kept.
- **Clean a scan or an old STL while meshing** (`surface_step: clean`): cracks and unmatched seams are closed, holes up to a width filled and loose pieces dropped, and the rest of the surface stays where it was. Needs FoamWin win.23.
- **Tags find round faces**: a boundary's rule can name a cylinder, a cone or a ball, with its radius (`{"surface": "cylinder", "radius": "1.5 [mm]"}`).
- **Refine in a ring or along a line** (`mesh.refine_add` with `cylinder`): an `inner_radius` leaves its inside as it was, and a `radius` of 0 refines the cells its axis goes through. For the cfMesh meshers.
- **An exact first layer on the cfMesh meshers** (`layer_fit: exact`): room is made for the layers before they are cut, so the first height is the one you asked for. Without it the height is only a target there, and Stokes now says so when it comes out more than a quarter off. Needs FoamWin win.23.
- **Move a boundary of the finished mesh** (`mesh.edit_add` with `shift`): moved, turned or scaled, and the cells round it follow, so a part slightly different needs no new mesh. `reassign` gives the faces in a box to another boundary, and `join`, `collapse` and `nudge` repair one cell, edge or point at a place.
- **Mend one place** (`mesh.edit_add` with `mend`; Mend on the Quality page): bad cells in one spot are taken out and made again, without touching the rest.
- **`mesh.status` says why a mesh failed** (`error`), and has the warnings of the finished mesh too.
- **Holes in a surface are found** when it is wrapped: how wide the widest way out is and where, whether wrapping covered it or not.
- **First layers from a run** (`mesh.fit_layers`): name the y+ you want, and each wall's first layer height is set from the wall shear of a finished run, instead of the flat-plate guess.
- **Steer the mesh** (`mesh.settings`, `mesh.try`, `mesh.trials`, `mesh.try_use`, `mesh.fit_cells`): every mesh setting explained and found by what you want in plain words; up to 12 set-ups meshed on copies, ranked against your goals and one taken over; and all cell sizes scaled to about the cell count you name.
- **A flow and its solids filled from one surface mesh** (`shared_faces` with the mesher `filled`): both sides of every shared wall have the same faces, with polyhedra, tetrahedra or cubes inside and layers in the flow. Needs FoamWin win.23.
- **Hexahedra from the walls** (`volume_fill: hexahedra` with the mesher `filled`): squares on the surface carry hexahedra, with cubes inside. One size everywhere and one body; the tetrahedra between still read wall friction about 10 % high.
- **A much faster mesh check** (`mesh_check`): the finished mesh is checked by StokesMesh on all the cores set, with the same checks and report as `checkMesh`. 23 million cells took 2.9 s instead of 79 minutes. OpenFOAM's `checkMesh` can still be chosen under Quality, and is used where the installed StokesMesh does not have the check yet.
- **Structured meshes along stepped bodies**: shafts, orifice plates, flanges, pipes that open into wider ones, with porous or heated bodies inside.
- **A boundary can keep its cells** when automatic sizes are on (`auto_sizes: fixed`).
- **Heat exchanger zones whose other side warms up or cools down**: give the coolant's flow and this side's, across or against each other. One temperature stays the default.
- **Mesh recipes** (`mesh.recipe`, `mesh.apply_recipe`; Mesh recipes on the Mesh card and the Quality page): keep a mesh set-up under a name and use it on another model. Changes to the mesh can be moved in their list (`mesh.edit_move`).
- **2D meshes with the swept type**, also for several bodies: one cell through, with layers, each body its own cells.
- **Cells along a tilted face** (`align_cells` on a flat boundary, hex-dominant), **tiny details pinched out** (`surface_step: pinch`) and **settings for how the mesh is fitted to the surface** (`fit_*`).
- **Bodies meshed at the same time.** Separate bodies are now meshed side by side when there are two or more cores and their steps are alike, instead of one after the other.
- **Heat exchanger zones** (`zone.create` with `heat_exchanger`; Add > Exchanger): a radiator, condenser or heater core inside the flow, by its conductance UA or its effectiveness at a rated flow. A porous zone on the same body gives its pressure drop. OpenFOAM 14 engines with energy.
- **Structured blocks** (the mesher `structured`; `mesh.advise` proposes it): one regular grid of hexahedra for ducts, enclosures and heat sinks, whose shape it keeps exactly, and for pipes, bends and rings carried through. Cells grow from the walls, and a porous block inside gets regular cells of its own. Needs StokesMesh.
- **A rotor whose mesh turns** (a rotating zone's Motion: sliding; `zone.create` with `motion`): in a transient run the cells round the blades turn and slide on the rest, so blades pass what stands beside them. The results are drawn where the rotor had turned to. OpenFOAM 14 incompressible engine, snappyHexMesh, one rotor; the frozen rotor stays the default.
- **Rounder surfaces for fine meshes** (`geometry.surface_detail`, and a part's Surface detail): the curved faces of a CAD part can be cut into two or four times as many flats. A finely meshed pipe came out many-sided before: at the finest it is five times closer to the circle. Faces and tags stay, and an undo takes it back.
- **Dents are not corners** (`shortest_edge`, and a wall's `sharp_edges`): with sharp edges kept, the short ones of a scanned or cast face can be left out, by their length or for a whole wall. Tetrahedra come out much better there. cfMesh types with StokesMesh.
- **Cell sizes from the exact shape** (`curvature_source: exact`, beside the curvature angle): the bends are read off the CAD faces instead of their triangles. On a blade the same rule then takes a third of the cells, with the small ones at the nose. cfMesh types with StokesMesh.
- **Even layers, within limits** (`layer_smoothing`): the mesher undid the evening-out of the layers at the slightest rise in skewness, so it seldom had an effect. Now you say how much skewness and which angle you accept, and Stokes says so when they were passed. Needs StokesMesh.
- **Touching places and thin places** (`open_touching`, and a wall's `thin_places`): pieces of a part that touch along an edge stay apart, and one wall can keep or leave out the passages narrower than a cell. cfMesh types.
- **Cells made thin one way inside a box** (`mesh.refine_add` with `directional`). cfMesh types.
- **Open a mesh made in Ansys Fluent** (`geometry.import` of a `.msh`, then `mesh.use_zones`; the app does both): its domains come in as bodies in their own regions, fluid or solid, its named zones as boundaries of the matching kind, and the run uses its own cells (`mesher: "file"`, Imported mesh). Text and binary files, any cell shape, walls kept as one zone or as a wall and its shadow. The boundaries can be changed in Stokes afterwards. Not yet tried on a file Fluent itself wrote; `.msh.h5`, 2D meshes, hanging nodes and paired periodic sides are refused by name.
- **Ansys Fluent mesh export, built in** (`mesh.export` with `fluent`; Export > Ansys Fluent): Stokes writes the `.msh` itself, so it needs nothing on the host. Every region and body zone is a cell zone under its own name, fluid or solid; boundaries keep their names and get the Fluent type of their condition; shared faces are one wall between the domains; periodic sides are paired. Hexahedra, tetrahedra, prisms, pyramids and polyhedra. Not yet opened in Fluent itself.
- **Shared faces between bodies** (`shared_faces`, shared topology): several bodies are meshed as one and cut apart along the walls they share, so both sides have the same faces and points, with hexahedra, tetrahedra or polyhedra. Layers grow in the flow afterwards without moving the wall.
- **Refine the mesh by a run** (`mesh.adapt`): cells are halved where a finished run's field changes most, and the answer names the next two calls. On a duct it reached the pressure drop of an even mesh with two thirds of the cells.
- **Preview a mesh** (`stop_after`): the cell sizes in about a second, the fitted surface, or the first layers, before the full mesh. And **Stop at a lost feature** (`strict_features`), which fails a mesh that rounds off a sharp edge and says where.
- **DXF drawings** (`geometry.read_drawing`, and Import geometry): the outline of a drawing, with its layers and units, becomes a sketch pulled into a solid. Ends that nearly meet are joined, and an outline that does not close says where.
- **Cells of a size along the edges of a boundary** (`mesh.refine_add` with `edges`), smaller towards the corners when asked. cfMesh types with StokesMesh.
- **Change the mesh after it is made** (`mesh.edit_add`): a thin plate inside the flow, copies in a row or round an axis, the other half of a symmetric part, or a longer inlet or outlet. Needs StokesMesh.
- **Periodic sides** (the Cyclic condition) are meshed and solved with the OpenFOAM engines.
- **Each body its own mesh** (`separate_bodies`, cfMesh types with StokesMesh): a flow and its solids get their own type of cells, sizes and layers, coupled where they touch even when the faces do not match. After a change to one body, only that body is meshed again.
- **A wall sets its own first layer height, total thickness and growth**, in the layers page and as the boundary's parameters.
- **Three more ways to refine in one place** (`mesh.refine_add`, Refine a region): a tapered box for a wake or a jet, everything inside another part, and thin cells at a plane. snappyHexMesh makes the second; the cfMesh types make all three with StokesMesh.
- **A mesh for other programs**: Export mesh (`mesh.export`) also writes CGNS, SU2 and Fluent files. SU2 has no polyhedra, so they are cut into tetrahedra and pyramids in the copy it gets. Needs StokesMesh on the host that made the mesh.
- **Stokes says how to mesh a part** (ADR-0071): **Suggest a mesh** on the Mesh card, and `mesh.advise` for agents, measure the part and answer with a mesher, the few settings that matter, the reason for each and one press (or one call) to use them. After meshing, `mesh.quality` ends with `next`: what to change, why, and the call; the card shows it with a Fix button. Guide for agents: `docs/agents/meshing.md`.
- **A mesh that is not the whole part is a warning**: when a narrow passage was closed and what lies behind it left out, Stokes says how much of the part the mesh fills. Every quality check passes on such a mesh.
- **Swept meshes** (ADR-0070): a body with one outline all the way through, straight or tilted, is meshed in hexahedra carried along it, with layers on its walls. Needs StokesMesh.
- **Finer mesh settings** (ADR-0070): cell sizes by curvature, across gaps and between bodies; layers by total thickness, first height with total, or aspect ratio, a separate growth for the outer ones, dropped instead of squeezed where they do not fit, and ended at narrow corners; sharp edges kept; the surface evened out or wrapped and its gaps closed before meshing; bad cells improved afterwards; and a mesh of standard shapes, tetrahedra with a hexahedral core, tetrahedra or hexahedra only. All off by default. They need StokesMesh, which no FoamWin release has yet; a host without it says so before meshing.
- **Tetrahedral meshes take boundary layers**, with StokesMesh, and a wall may ask for up to 50 layers (10 before).
- **`stokes-mcp` needs no licence file** (ADR-0068): connect an agent and use it. The licence check on the MCP tools is gone, and the server no longer reads `STOKES_LICENSE_FILE`. What only a person may do (adding or trusting a host, replacing an open project) is still refused. Stokes itself stays free for noncommercial use only.
- **Exact solid modelling** (ADR-0065): a Solid mode in the build ribbon with sketches (on a picked face too: join, cut, intersect), boxes to airfoils, pipes and coils, fillet, chamfer, hole, push/pull, shell, split (or keep one half), move with a copy, and linear, polar and staggered grid patterns. What is made leaves as STEP. **Patch** marks an inlet or a heater on a wall without cutting the body. Fillet, Chamfer and Push/pull are made at once, with an arrow to drag and a field that takes a formula. A **timeline** shows the features in order.
- **A whole parametric part in one call, for agents** (ADR-0065): `cad.build` takes named parameters, features, face and edge rules and boundary tags; `cad.update` changes dimensions and keeps the tags; `cad.recipe` reads the model back; `cad.features` describes the features. `geometry.edges` lists edges. Guide: `docs/agents/modelling.md`.
- **Parameters window**: every named value in one place with its expression, a slider and what uses it, and every other quantity of the case (shape, flow, materials, mesh, solver), which one press makes a parameter. New: `parameter.table`, `parameter.promote`, `parameter.rename` (it rewrites the expressions), `parameter.remove` (what used it keeps its value); `parameter.define` works out the dimension.
- **The fluid inside a part, in one press** (ADR-0065): Fluid > Volume fills the space between the openings of a body (picked, or every hole in a flat face), names each opening and the walls, and makes the volume the fluid. Beside it: Enclosure, Remove (a fillet, hole or boss), Merge and Close. `flow_volume`, and `fluid_volume` in `cad.build`.
- **Every modelling tool on solid and implicit bodies**: a lattice or a blend takes a modelled solid, and a fillet or a hole makes an implicit body exact first. What has no other form (a lattice as a solid, say) is refused by name.
- **Fit your own measurements to a material** (ADR-0066): paste points against temperature, or a flow curve against shear rate, in the units of the data sheet (also cSt and shear stress). Every form is tried and ranked by its error on points left out of the fit, the simplest that does well is suggested, and the points stay on the plot. `material.compare_fits`, `material.fit_data`.
- **New material...** in the Material menu makes a liquid, gas or solid from the numbers of its data sheet; `material.create` takes all its properties at once, as values, laws or points.
- **Seven more fluids in the library**, generated from CoolProp: ethanol, methanol, 50 % propylene glycol, a heat-transfer oil, and ammonia, propane and R134a gas.
- **Studies vary a solid's dimensions**: each design point is a rebuilt body with its boundaries found again.
- **A new dark look, and colour with a job** (ADR-0064): neutral graphite instead of near-black navy, opaque panels, a flat cyan accent from the logo in place of the mint gradient and its glow, and a lighter studio viewport. Each stage has its own hue in the simulation tree. Every dropdown shows its arrow (about sixty looked like text boxes) and sliders fill up to their thumb. The light appearance takes the same accent.
- **Exact colours in the results** (ADR-0064): a field is looked up in the colour map at every pixel instead of blending colours between mesh points, so contours are smooth and bands sharp on a coarse mesh, and a lit wall keeps the legend's hue. With no map chosen, **each quantity has its own** (speed Aurora, pressure and signed components Ice-burn, temperature Ember, ...); Viridis for all is one pick away. Aurora, Ember, Ocean and Ice-burn are rebuilt at even perceived steps and Eclipse is new; the picker shows every map at once. The legend is labelled at round values, takes less room, and the camera's fit keeps clear of it. `view.show` takes `colormap: auto`.
- **Import an OpenFOAM case** from the project menu, which also has Undo, Redo and, once an MCP agent has changed the project, **Undo assistants' changes** (`project.info` says `agent_changes`). **Check for meshing** on the Geometry card runs `geometry.check` on every body. The start screen says whether this computer is ready to mesh and solve, and what is missing.
- **A command catalogue generated from the registry** : `docs/agents/commands.json` (every command's schema) and `docs/agents/commands.md` (by area, with what to start from and which commands only the user may run), written by `tools/gen_command_catalogue.py`; CI fails when they are stale. They are to be the one source of the agent-facing docs.
- **`stokes-mcp` answers while a job is waited on** : every command still runs on one thread in the order it came, but `stokes_wait`, `stokes_events` and `ping` are answered beside it, so a pending wait no longer holds back `run.cancel` or any other command, and a cancelled request that has not started never runs. `stokes_wait` now waits 50 s unless asked otherwise (it was 300, longer than some clients allow a tool call) and on a timeout returns the latest progress and says to call it again.
- **An agent learns what this computer can run before it starts** : `setup.readiness` answers, without a project, whether OpenFOAM was found, which meshers can run, the GPUs, whether CAD import, results extraction and implicit shapes are installed, where new projects go, and for each missing piece how to get it on this platform. `stokes-mcp` puts its summary at the end of its first reply, so an agent knows from the start instead of finding out one failed command at a time.
- **Assistants find the right command first** : `stokes_search` ranks a word that is a command's area or verb highest and puts the commands a case is built from (`project.new`, `operation.create`, `region.assign`, `boundary.assign`, `mesh.generate`, `run.start`, `results.streams`, `setup.check`, ...; marked `primary` in `stokes_describe`) first in their area. Synonyms now add to a query instead of replacing a word, and cover shapes (box, pipe, duct, ...) and results (pressure drop, flow rate). "duct" found nothing before; "mesh" and "run simulation" now give `mesh.generate` and `run.start` first.
- **An MCP agent cannot replace your project, and its changes come back as one** : an MCP client may not open, start or close a project over one the user opened, nor over unsaved work of its own (`api.user_project`, which says to save or ask); the assistant in the app keeps its own check of the user's words. `history.undo_agent` takes back every change MCP agents made to the open project since their first, one undo step each.
- **Assistants cannot set up or trust a remote host**: every command now runs as a caller (`gui`, `cli`, `api`, `mcp`, `on_device_assistant`), and the ones that connect to, trust or set up a host or an engine refuse an agent (`host.*`, `compute.*`).
- **Guided Boundaries: Match again.** When the part changed after its faces were picked, the card offers a button that runs the set-up check's own fix (`tag.rematch` for each stale pick) and says how many faces it could not find on the changed part. The Boundaries step no longer shows done while a boundary holds no faces.
- **`solve.engines` says which programs this computer lacks** (`missing`, from the probe already made in the session; None when there was none), so an assistant picks an engine the host can run. **Smaller fixes from a GUI pass:** the estimate's suggestion names the program (foamRun, gpuSimpleFoam), not the engine id, and machines that cannot run say so once under the table instead of on every row; a part changed since its faces were picked asks to "match the pick to the part again" rather than to "run tag.rematch" (its Fix button still runs `tag.rematch`); Settings > Compute labels its check as the default host's, and on this Windows computer the check's fixes point at FoamWin and the NVIDIA driver instead of Linux build steps; recent projects of one name in one folder are told apart by file name instead of the whole path.
- **gpu.fluid takes an adaptive time step, slip walls and second-order velocity**, as gpuFluidFoam on its repository's `main` reads them (`adjustTimeStep` with `maxCo`, U `slip` with `p_rgh` `fixedFluxPressure`, `div(phi,U)` `linearUpwind grad(U)`; the energy stays upwind). The four newer GPU engines' texts now say what is true since 2026-12-20: their programs are on `main`, in no FoamWin release yet (win.21 ships gpuPimpleFoam only). `gpu.simple` stays on SIMPLE: gpuSimpleFoam's SIMPLEC is on `main` only, and every FoamWin release refuses it.
- **coupledSimpleFoam runs in time** (`coupled.simple`, one region): a transient run writes the solver's transient mode (`transient yes`, two coupled solves a step, `ddtCorr`) with the case's fixed time step and Euler scheme, where it was refused as steady-only. coupledSimpleFoam has had the mode since FoamWin win.14, and the agent refuses an older one by name; an adaptive step, the GPU engine and multi-region cases still run steady (the multi-region case is written steady on every engine for now).
- **Transient incompressible runs on the GPU** (ADR-0061, proposed): the engine `gpu.pimple` runs the case with gpuPimpleFoam, every time step on one NVIDIA GPU: laminar, k-epsilon, realizable k-epsilon or k-omega SST, a fixed or adaptive step, an inlet velocity or outlet pressure that varies in time. It needs FoamWin v14.0.0-win.21 or later (`bin/amgx/gpuPimpleFoam.exe`), or gpuPimpleFoam on a Linux host.
- **A free surface, and natural convection in a closed volume, on the GPU (experimental)**: the engines `gpu.vof` and `gpu.fluid` write cases for gpuVoFFoam and gpuFluidFoam, two programs that are not yet on their repository's default branch. `gpu.vof` takes walls and openings on a mesh measured orthogonal, laminar, one core; `gpu.fluid` a closed Boussinesq volume, transient with a fixed step, laminar, with first-order convection and no temperature limit. Both solve their pressure with gpuAMG unless `pressure_solver: gpu` asks for AmgX. Each refuses everything else by name, and both read monitors after the run. **Each has been checked against foamRun on one small case only.**
- **Inert species mixing and the adjoint on the GPU (experimental)**: the engines `gpu.species` and `gpu.adjoint` write cases for gpuSpeciesFoam and gpuAdjointFoam, two more programs that are not yet on their repository's default branch. `gpu.species` takes the species engine's ideal-gas mixture without reactions, transient, laminar, one core, with velocity inlets, pressure outlets, still walls and 2D cases, and no temperature limit; `gpu.adjoint` the adjoint's pressure-loss case, laminar, one core, on a mesh whose inlet patch is named `inlet`. Each refuses everything else by name (reactions, pressure inlets, symmetry, the flow split, ...). **Each has been checked against its reference solver on one small case only**: the adjoint agreed to 2e-10 of range with every tolerance tight, the species case within what `foamRun` differs from itself.
- The Guided Run card and the settings know the new GPU engines: their Solver entries, gpuAMG as the default pressure solver of the four experimental ones, the free-surface and species sections for `gpu.vof` and `gpu.species`, and the energy switch for `gpu.fluid`.
- **Design points that run the case:** a study meshes and solves each point, one after the other, with progress, Cancel and resume, and reuses what has not changed. Guided has "Try several values" (one input, a plot and a table); Full has the design table with Run all, Paste and Show result.
- **A run queue:** queue a set-up and it waits its turn; reorder or cancel the waiting ones. They are lost when the project closes (`run.queue`).
- **Set-up templates** for conjugate cooling, room ventilation, pipes and natural convection, each shown and editable before it is applied as one undo step; save your own (`template.*`). Room ventilation has not been solved yet.
- **Duplicate a project**, whole or only its set-up, from the Project menu or the start screen (`project.duplicate`).
- **Heat sources, porous zones and rotating zones on a body** (ADR-0057): a power in watts or per volume; a resistance from coefficients, a measured pressure-drop curve or a perforated plate; a rotating frame with the walls that turn. A body laid inside the flow becomes a zone of the fluid's own mesh (snappyHexMesh, 3D). Each solver says by name what it does not take (`zone.*`).
- **Two fluids with a free surface** (OpenFOAM's `incompressibleVoF`, transient and laminar): the second fluid, surface tension, contact angle and what is filled at the start, outlined in the view; "Show the free surface" follows the time and the exported animation, with the liquid level at a point or a wall and a line saying how well the volume was kept (`fluids.*`). The pressure jump across a small still drop reads 10 to 18 % low.
- **Thermal radiation:** rays (fvDOM) or diffusion (P1) for gases, in one region or several, with wall emissivity, gas absorption and the temperature openings radiate at; a hint says when it matters (`solve.radiation_advice`). Only OpenFOAM's thermal solver takes it, and the others refuse it by name.
- **Heat by surface**, split into convection and radiation, and the incident radiation and radiative flux as fields in Results (`results.heat_balance`).
- **Refine the mesh where it matters:** inside a box, a sphere or a cylinder, or near a boundary, in Guided's Mesh card and Full's Sizing page, outlined in the view (`mesh.refine_*`).
- **Check mesh independence:** one press meshes and solves the case at three sizes and says how much the answer still moves, with the Grid Convergence Index and a plain sentence; it refuses to give an error when the values do not converge (`mesh.study_*`).
- **Animations:** the times of a transient run, an orbit, a slice sweep or a moving iso value, as pictures in a zip and as a WebM video.
- **Measured data on plots:** a CSV or pasted columns shown as points over the computed line, with the largest and RMS difference, kept with the project (`results.reference_*`).
- **Profiles along the wall normal**, with a log axis and y+ and u+ when the run has wall shear; every plot saves as CSV, PNG and SVG.
- **A fuller report:** the set-up, the mesh, the saved views, the plots and the monitors, printable and in one file.
- **Walls that move, rotate, are rough or lose heat by convection; inlets with a developed profile, swirl or a total pressure; outlets with a mass flow or a share of the inflow.** A volumetric flow may vary in time, and a mass-flow inlet works with a turbulence model. The k-omega models give a fully rough wall about 40 % too little friction, and the set-up check warns.
- **Start a run from** rest, the inlets, values you give, potential flow, or the result of another run, also on another mesh (`run.start` `start_from`).
- **Edit several boundaries at once**, or copy one's values to others, as one undo step (`boundary.set_many`, `boundary.copy`).
- **Your own monitors:** a value at a point, over a surface or a volume, or the force and moment on walls, with a live plot in its own unit. "+ Monitor" on Guided's Run card adds the common ones with one press; Full's Solve page has them all, with picking in the view. Final and averaged values are in Results, the CSV and the report (`monitor.*`).
- **Stop when a monitor settles**, alone or together with the residual target; the run says which monitor ended it.
- **Forces on walls of a finished run**, pressure and viscous parts, without having asked beforehand (`results.forces`).
- **A material editor** in both modes: Guided's "Edit properties" has density, viscosity, specific heat and conductivity with units; "More..." and the material's page in Full set each property's method, its coefficients or a table pasted from a spreadsheet, its valid range and its plot, with findings that fix themselves with one press.
- **A personal material library:** save a material and use it in another project, duplicate one, import and export as a file; the library dialog filters fluids and solids and previews properties at a temperature.
- **Non-Newtonian fluids:** power law, Carreau, Cross, Herschel-Bulkley and Casson viscosity, laminar, on OpenFOAM's own solvers; an engine or a model that cannot take them says so.
- **Reynolds number and flow regime at each inlet** beside the laminar or turbulent choice, with the thresholds stated, the Mach number for gases, buoyancy numbers when they apply, and a first-cell height (`solve.flow_regime`). It suggests; it never changes the model by itself.
- **"Mesh to use" in Full mode**, as Guided has, and the mesh's quality in words: good, acceptable or poor for non-orthogonality, skewness and aspect ratio, with what to do about a poor one.
- **How a run is going:** the rate and the time left on the Run card and panel; when a run fails or diverges, the reason in plain words and fixes that apply with one press (`run.diagnose`); the under-relaxation factors in Guided, with the engine's own shown.
- **Compare two runs:** residuals and monitors overlaid and the results side by side, in both modes (`run.compare`).
- **Isolate and Hide act on everything selected**: bodies, the owners of picked faces, folders, regions and boundaries, from the keys, the toolbar, the menus and the tree. Hide is one state of the view, the same in the tree and in 3D; it no longer writes to the project.
- **Find faces faster**: invert the pick (Shift+I, "everything else is a wall"), and Related finds the faces at one end of a body, in an area range or by name, over several bodies at once.
- **Mark the minimum and maximum** of the shown field on the surfaces and slices in view, with values and units (`results.extrema`).
- **Saved views in Full mode**, in the Results panel's Image section.
- **Measured facts of bodies and faces.** Volume, area and centroid of a body (Guided's body rows, Details in Full) and area, centroid and normal of a picked face, or the total of several, in the project's units. Measured on the displayed surface, so curved bodies are approximate.
- **Export what you made** (Project menu > Export): parts as STL or STEP, the mesh as polyMesh, STL or VTK, a complete OpenFOAM case that runs outside Stokes, and results as CSV or as VTK for ParaView; to a folder or a zip, with progress and Cancel. Nothing is ever overwritten. Commands `case.export`, `mesh.export`, `results.export`, `export.status`, `export.cancel`.
- **Cancel a running import** beside its progress line, and open a project by dropping its folder on the window.
- **On-device assistant (ADR-0056).** The Assistant panel offers small local models in a drop-down (Qwen 3.5 4B, 9B, 9B 8-bit, Qwen 3.6 35B-A3B; Apache-2.0) with their size and whether they fit the GPU; Download fetches the model and, on Windows, the llama.cpp runtime once, each checked against a pinned SHA-256; Start runs it on this computer, tuned for speed (all layers on the GPU, flash attention, 8-bit KV cache). Or connect your own LM Studio, Ollama or llama-server. The model drives Stokes through the same tools as the MCP connector; each tool call shows in the chat, and "Undo its changes" takes back a whole answer. Commands `assistant.*`.
- **Inlets take a flow rate.** The Guided Boundaries card has a unit beside the inlet's number (m/s, m³/h, m³/s, L/min, ft³/min, kg/s) and the unit picks the inlet: the new "Volumetric-flow inlet" (`volume_flow_inlet`), a mass-flow inlet or a velocity inlet. A volumetric flow works with every engine, turbulence and Fast mode.
- **Walls a solid shares are no longer called unassigned.** In a conjugate case the boundary lists say which faces touch another simulated body and that they are coupled by themselves; only the faces that need a choice are listed as unassigned.
- **Shift-click adds a face to the pick again.** In the default mouse scheme a Shift press armed the box selection and its release was dropped, so Shift-click did nothing; a click in Lasso mode was lost the same way. The Boundaries card now says it, and that an outlet at 0 Pa is an opening to ambient air.
- **The assistant has its own column and the app follows it.** An Assistant button in the top bar opens a full-height chat column at the right edge (drag its edge to resize); the viewport narrows beside it. With "Follow the assistant" on, the app shows the stage, the Guided step and the output tab of what the agent is doing: geometry while it picks faces, Boundaries while it sets conditions, the mesh log while it meshes, the residuals while it solves, Results when it reads them. The palette has "Show or hide the assistant".
- **The assistant corrects itself and does not claim what it did not do.** Measured on 13 Stokes tasks with the local Qwen models, the harness now repairs malformed calls (parameters beside `params`, a lone value where a list belongs, names with dashes), refuses a call repeated a third time and, after three refusals, asks for the answer with no tools; refuses project-replacing commands the user did not ask for; and, before accepting an answer while a command still stands failed, asks once to fix it or say so. Search ranks partial matches and returns each command's required parameters. The chat shows these checks.
- **Friendlier API for agents:** a unit or quantity given as a parameter's dimension (`[m/s]`) stands for its dimension; `{U_in}` in an expression is told to use the bare name; a node's name gets "did you mean <path>"; a part may be named by its name; `node.rename` takes a path as the new name; `material.create` reads template `air` as gas and `water` as liquid; condition kinds accept `velocity-inlet` and `velocityInlet`; `boundary.assign` takes one member without its list; a value a condition does not use names the ones it does; `geometry.faces` says which end of the part each face is on (`at`: `x_min` ...).
- **A benchmark of the assistant's models on Stokes tasks** (`tools/bench_assistant.py`): each task in a fresh project, judged by the project afterwards, ranked by tasks passed, failed calls and time.
- **`project.digest`**: the whole case (parts, regions, materials, boundaries, uncovered faces, checks, mesh and run state) in one trimmed reply.
- **`view.show`**: an agent shows a saved or partial results view (field, colour map, range, streamlines and their seeds, mid-slice, faded walls) in every open window, merged over what is on screen.
- **`stokes_wait`** (MCP and assistant tool): one call that waits until a mesh, run or import ends, instead of polling.
- **"Did you mean" for agents:** an unknown command names the close ones (and `mesh.run` suggests `mesh.generate`) instead of listing all 250; an unknown parameter names the one it resembles.
- **Autosave when a job ends:** the recovery copy is written when a mesh, a run or an assistant's answer finishes, not only once a minute.
- **`geometry.faces`: a part's faces in one call.** Every face's centroid, normal and area, filtered by a box, a direction or an area range, sorted and paged, with `members` ready for `tag.create`. An agent finding openings by position needed three calls per face before.
- **Paired boundaries link both ways in one step.** Giving a cyclic, interface or device boundary its partner now sets the partner's link back (and lets a displaced partner go), so a pair takes two calls instead of three and never passes through a half-linked state.
- **`project.open` offers the unsaved work.** When an autosaved recovery copy is newer than the saved project, the reply carries a `project.recovery_available` warning, and `recover: true` opens the copy directly.
- **Streamlines through the whole volume.** The Seeds choice adds "Volume": an even 3-D grid of seeds through the model, more along the longer sides, so a room's streamlines show every aisle rather than one corner (the Plane grid sits near one end) or only the jets from the inlets.
- **Device boundaries: server racks, fan coils and in-row coolers** (ADR-0022 addendum). Two new boundary kinds used as a pair: a device's intake draws air out of the room and its exhaust blows the same airflow back in, heated by the device's power. Set the airflow and the heat on the exhaust and name each half as the other's partner. The energy balance is exact, so a data hall's racks are modelled as they work rather than as hot walls.
- **Boussinesq buoyancy** (ADR-0027 addendum). The Density model setting adds "Boussinesq": constant density with buoyancy from temperature, OpenFOAM 14's `Boussinesq` law, beta taken from the material (1/T for air). Rooms, data halls and natural convection now feel gravity on the fluid engine; a material with no temperature-dependent density is refused rather than run without buoyancy.
- **Conjugate cases with several fluids on the coupled engines** (ADR-0055). A multi-region mesh (fluids and solids) now runs on "Coupled" (coupledSimpleFoam, on the run's cores) and "Coupled · GPU" (gpuSimpleFoam, one NVIDIA GPU), not only on OpenFOAM's `foamMultiRun`: each fluid's flow, then the temperature of every region as one system, with each fluid's monitors read after the solve. On a 124k-cell shell-and-tube exchanger the GPU took 14 s and 4 cores 22 s, agreeing to 1e-7 and balancing 1159.6 W through each interface; `foamMultiRun` reads the same duty to 0.4 %. Needs FoamWin v14.0.0-win.19 for the CPU engine (win.18 stopped in the second fluid on one core) and win.18 for the GPU; an older install is refused with what to install.
- **"Coupled · GPU" is now gpuSimpleFoam's coupled mode** (ADR-0055), 2-4x faster end to end than the AmgX build it replaces, with the same answers (the heated duct's Nu = 7.54 through Stokes on native FoamWin win.18), and 2D (`empty`) cases. **gpuSimpleFoam takes k-omega SST** (FoamWin win.18).
- **gpuSimpleFoam engine, the whole incompressible solve on the GPU** (ADR-0054). A new engine, "gpuSimpleFoam · Incompressible on the GPU (NVIDIA)" (`gpu.simple`): steady, laminar, k-epsilon or realizable k-epsilon, velocity inlets, pressure outlets, walls and symmetry, one core. Needs FoamWin v14.0.0-win.13 or later (win.17 for gpuAMG) or gpuSimpleFoam on Linux, and the CUDA 12 runtime. On a 40k-cell duct it converged in 2.4 s against 14.7 s for serial foamRun, to the same fields; anything it cannot do is refused with a pointer to the OpenFOAM 14 incompressible engine.
- **gpuAMG, and the GPU pressure solvers on several cores** (ADR-0051 addendum). The Pressure solver setting adds "GPU (gpuAMG)", FoamWin's own GPU solver (win.17), beside "GPU (AmgX)". With FoamWin v14.0.0-win.17 both run on any number of cores and with cyclic patches; an older install is refused with what to install. At 1-1.7M cells gpuAMG was 7-34 % faster per step than AmgX, and both matched the CPU's answer.
- **The species engine's chemistry on the GPU** (ADR-0053). A Chemistry solver setting (CPU, the default, or GPU) on the species engine: GPU integrates every cell's reactions at once on an NVIDIA GPU, in double precision, from the mechanism OpenFOAM itself read (coupledSimpleFoam's `libgpuChemistry.dll` and `gpuchem.dll` in FoamWin's `bin/amgx`; the case names only `type gpu;` and the agent loads the library, one process only). On the hydrogen counter-flow flame's first 2 ms the run took 13.7 s instead of 85.7 s. It integrates with OpenFOAM's Rodas34. **Experimental:** run to steady state from a cold start the flame settles in a different place from `seulex`'s, for a cause still open; it is not the integrator's accuracy (ADR-0053 has the measurements); the default stays CPU.
- **Fast mode previews imported bodies and flames** (ADR-0047 addendum 11). A body imported from STEP, IGES or STL now runs in Fast mode: its shape is sampled once on the GPU as a distance field (a few seconds). An opening whose faces lie in several planes (four tangential swirl ports under one boundary) becomes one port per plane. A case set up for Species and combustion previews its flame: the inlets' fuel and oxidiser mix by mixture fraction, a strained laminar flamelet from Cantera gives the temperature and species: where the fuel and oxidiser inlets face each other, the counter-flow flame in their own gap at their own speeds; otherwise a counter-flow flame at the case's strain (the streams' closing speed over the distance between their inlets), and the flame's expansion, viscosity and the light gas's own inertia act on the flow (a hydrogen stream decelerates as hydrogen does, not as air would). On a hydrogen/air counter-flow at 0.1 m/s, 20 mm apart, the preview's flame peaks at 2274 K against OpenFOAM's 2266 K (equilibrium read 2395 K, the equal-momentum table 2325 K); unburnt, the streams meet 2.7 mm from the hydrogen inlet against OpenFOAM's 3.3 mm. Burning, in a 60 mm tall box both solvers sit close to the planar counter-flow similarity solution (flame at 9.9 mm): the preview at 9.0 mm, OpenFOAM at 9.7 mm (ADR-0047 decision 37; in a 20 mm square box OpenFOAM's flame depends on its mesh); a flame that would not burn at that strain falls back to equilibrium and the status says so. The panel offers the mixture fraction, the temperature and the main species, and names the table's model and strain (no ignition or extinction; buoyancy and radiation left out).
- **Fast mode's flame preview takes turbulent mixing and a pilot** (ADR-0047 decision 38). A cell's mixture fraction now has a sub-grid variance (a gradient model), and its density, viscosity, temperature and species are the flamelet table's averages over a beta PDF of it, so a turbulent flame is no longer read at its mean's peak temperature; the panel adds the variance (Zvar). A third inlet stream, such as a pilot of burnt gas, enters at its own mixture fraction. Fixed: a cell whose density fell in the flame gained momentum instead of losing it (no effect on a steady flame). A turbulent jet flame (Sandia flame D) does not yet run in Fast: its cells are refused as too coarse, and with that limit lifted the burning jet goes unstable.
- **Fast mode's flame preview runs unsteady 3D flames** (ADR-0047 decision 39). A laminar coflow methane flame (the ISS's microgravity flames, `benchmarks/slice_microgravity/`) used to run away within a few thousand steps; it now runs to steady state, 35 mm long against the 58 mm measured. Fixed along the way: a flame's expansion was read as a flow imbalance and restarted the run slower, which made it worse (a reacting run's balance is now its mass, its lattice speed is planned at the start for its burnt gas, and a runaway restarts the flow around the flame at the same speed); the flame's added mass carried momentum it should not; an inlet brought the burning cell's density instead of its own stream's; an inlet held its whole first cell layer at its mixture fraction, which removed fuel diffusing back to the burner (it now holds its face, as OpenFOAM's fixed value does); the reacting viscous stress lost the lattice's own damping; a small round port next to a large one could be drawn over the small one's opening. A flame's mixture fraction now takes several short steps per lattice step instead of slowing the whole lattice for its hot gas's diffusion (decision 40): a hydrogen counter-flow that never settled is steady, with its stagnation point at 2.50 mm against the similarity solution's 2.42 and its flame at 9.96 mm against 9.90.
- **Species transport and combustion** (ADR-0052). A new engine, "OpenFOAM 14 · Species and combustion" (`of14.multicomponentFluid`): choose GRI-Mech 3.0, the hydrogen-oxygen mechanism or your own Cantera YAML file, finite-rate (laminar) or EDC combustion, or inert mixing, the inert species, the initial mixture (mass or mole fractions) and the starting temperature. Each inlet takes a composition ("CH4: 1", "O2: 0.21, N2: 0.79"; empty is the initial mixture) and an outlet a backflow composition. Stokes converts the mechanism with Cantera in the materials worker, fits each species' Sutherland viscosity, and runs `chemkinToFoam` as the run's first step. The residual plot shows the species as one "Species (max)" line, and Results lists every species' mass fraction under Species. New commands: `species.mechanisms`, `species.mechanism`, `species.composition`. Temperatures outside the mechanism's thermo range are refused with the range (OpenFOAM would otherwise warn on every cell of every step). With the engine chosen, the mechanism, combustion model, initial composition and initial temperature are Basic fields of the run page. Boundary pressures stay gauge (0 Pa is the operating pressure). Verified on a hydrogen/air counter-flow flame run through the app on native FoamWin.
- **Guided mode exposes the critical settings and points to the full tree.** The Run card has Steady or Transient always (it showed only for a time profile), the Solver engine and, for foamRun engines, the Pressure solver (CPU or GPU), with a note on where the GPU pays. Every Guided card ends with "More ... settings in the full tree": one click switches to Full, opens the step's stage, selects its node and brings its Details forward, and the link's tooltip lists what the tree holds beyond the card. The engine and the pressure solver are Basic solver settings in Full too, with readable option labels.
- **Fast mode Confirm is set up and chosen in the app** (ADR-0050). Settings > Compute takes the Python for Confirm's GPU solve, checks that it imports CuPy and nvmath before storing it, and says why when it does not; the Fast panel has a Confirm-on choice (Auto, GPU, CPU) beside the button.
- **The pressure on the GPU for foamRun runs** (ADR-0051). A Pressure solver setting (CPU, the default, or GPU) under the Run card's Execution: GPU solves the pressure of an `of14.incompressibleFluid` or `of14.fluid` run, steady or transient, with NVIDIA AmgX on one process, through FoamWin v14.0.0-win.9 or later and the CUDA 12 runtime. The answers match the CPU's; on meshes of tens of thousands of cells the CPU is faster, so it is for large meshes.
- `coupled.gpu` writes AmgX's `relTolReduction 0.1` (FoamWin v14.0.0-win.12; older builds ignore it): on a laminar duct 19.9 s became 17.0 s in the same iterations (ADR-0051).
- **Fast mode Confirm** (ADR-0050). Beside Stop while a preview runs, Confirm solves the steady laminar flow and the temperature on the preview's own cells by finite volumes to convergence, and sets its flow, pressure drop, outlet temperature and heat beside the preview's with the difference (`fast.confirm`). On the GPU with the user's own CuPy and nvmath-python (cuDSS), named by `STOKES_CONFIRM_GPU_PYTHON`, else on the CPU for small lattices. A 60 mm laminar duct: preview 0.102 Pa, Confirm 0.096 Pa, in 19 s on the GPU.
- `coupled.gpu` on native Windows finds the CUDA 12 runtime from FoamWin's handshake (`gpu.cudaBin`, FoamWin v14.0.0-win.10+) or `FOAMWIN_CUDA_BIN` (folders separated by `;`, such as the nvidia-*-cu12 pip wheels' bin folders) as well as `CUDA_PATH`, and requires cuBLAS, cuSPARSE and cuSOLVER to all be found (ADR-0049; FoamWin #5).
- FoamWin v14.0.0-win.8 is the recommended native Windows engine for `coupled.gpu`: the GPU solver now runs over Remote Desktop on Windows Server, conjugate cases run on the CPU builds too, and periodic (cyclic) conjugate cells are coupled (ADR-0049).

- **A GPU solver engine, `coupled.gpu`** (ADR-0049). coupledSimpleFoam with its linear algebra on one NVIDIA GPU through NVIDIA AmgX: the coupled velocity-pressure system and the temperature are solved on the GPU, on one core, with the coupled engine's models and limits. On a public 2.1M-cell duct on native Windows (FoamWin) it took 45.8 s against 166.9 s for the coupled engine on 10 cores and 904 s for the default SIMPLE engine; heated, 73.3 s against 245.8 s and 1711 s, with the same heat flux. Needs the AmgX build of coupledSimpleFoam (FoamWin `bin/amgx`, `coupledSimpleFoamAmgX` on Linux) and the CUDA toolkit; Stokes says how to get it when it is missing.
- **Fast mode runs on the CPU too, and you choose the hardware** (ADR-0047 addendum 9). The Fast panel has a Hardware choice, set before Start: the GPU (the default, as before), any other GPU the computer has (an integrated one beside a discrete one), or the CPU, which runs the same solver through the system's software adapter (WARP, built into Windows; on Linux, Mesa's lavapipe from `mesa-vulkan-drivers`). The CPU is far slower (about 45 M cell updates a second on 24 threads, against 4,500 M on an RTX 4000 Ada), so keep it at fidelity 1 or 2; on a computer with no usable GPU, Fast mode is now offered with the CPU preselected instead of being hidden. API: `fast.start`'s `device` (`gpu`, `cpu` or an adapter's id), `fast.check`'s `devices` and `default`, and `fast.status`'s `device` and `adapter.software`.
- **The Results card reads like an inspector** (2026-11-25). Velocity or Pressure and the field on top; Display (the six looks as one segmented control, with that look's controls) and Colour scale (range, map, bands, lines) fold, and a folded section says in one line what it holds ("Auto · Viridis · Smooth", with the map's strip); the flow and pressure drop are stat tiles; Probe, Line, Views, Export, Report and More are one row of icons; Analyse folds. The card is about half as tall, and a step's main button stays pinned to the card's bottom edge when the card scrolls (Results' "Next: Optimise" was cut in half).
- **Seven more colour maps** (2026-11-25): Inferno, Plasma, Cividis, Mako and Rocket, and the diverging Blue-red and Spectral. The picker groups the maps as sequential and diverging and marks the ones that read the same to colour-blind viewers.
- **The colour legend moves** (2026-11-25). Drag it anywhere, over the side panels too; it snaps to the window's edges, and a small toolbar on hover lays the bar flat or stands it upright, puts it back in its place, or hides it (a Legend chip brings it back). Where it is, which way it runs and whether it is hidden are remembered. The bar is rounded with tick marks, and the unit is drawn apart from the field's name.

- **Fast mode runs Spalart-Allmaras and follows the solve's turbulence model** (ADR-0047 addendum 8). `turbulence: "spalart_allmaras"` (a choice in the Fast panel) solves the one-equation RANS model on the lattice's cells, with the wall function on its wall cells and an eddy diffusivity in the temperature; left at Automatic, the preview now runs the model the solve is set to (laminar: laminar; every RANS model, k-epsilon and k-omega SST included: Spalart-Allmaras, and the panel says "the solve uses kOmegaSST; the preview runs Spalart-Allmaras"; LES Smagorinsky and WALE: that closure), and a closure chosen by hand wins. On a turbulent pipe at Re 5,000 it reads the friction +32 % of Petukhov's where the LES read +210 % (+65 % with the wall function; a preview, not an estimate). On a square duct it goes unstable at the cell Reynolds numbers the LES holds, so a preview that follows a RANS solve drops it for the LES closure and says so; a pipe at Re 10,000 from rest at fidelity 4 was lost with it. The cell Reynolds limit (`RE_CELL_MAX` 200, so Re 19,200 at most even at the finest fidelity) is unchanged.

- **Fast mode wall function** (ADR-0047 addendum 6). The turbulent preview takes a `wall_model` (`auto`, `spalding`, `off`; a Wall model choice beside Turbulence in the Fast panel): Spalding's law of the wall sets the effective viscosity of the cells next to a wall, so the wall shear follows the law where the first cell is far from the wall. Laminar previews never take it and read as before. `fast.status` reports the request and whether it is in force (`wall`). Every wall cell takes the same formula (no switch by y+, no laminar-or-turbulent choice per location); `auto` drops it if the run goes unstable. With the cell Reynolds cap as shipped (200) the first cell's y+ is at most about 5 to 10; at Re 5,000, fidelity 2, it takes a turbulent pipe's friction from +215 % to about +70 % of Petukhov's (a pipe at Re 20,000, which needs a patched cap, read too chaotically to say: its earlier improvement is withdrawn), and `spalding` keeps it where `auto` would drop it.

- **Fast mode runs 2D cases in 2D** (ADR-0047 addendum 10). A case whose mesh settings are 2D planar is previewed on a lattice one cell deep that wraps onto itself across the plane, at up to 768 cells across the plane's smaller side; plane Poiseuille flow comes out within 0.02 % of the exact pressure gradient. A cylinder at Re 100 in a channel 20 diameters high sheds at St 0.172 with a mean drag coefficient of 1.40 at 38 cells across the diameter, 25 s of flow in five minutes. For scripts, the runner can sample chosen points after every batch of steps (a probe time series) and keep running at full speed once the run passes the steady test.

- **Boundary values that vary in time** (ADR-0022 addendum 16). An inlet's speed or mass flow, an outlet's pressure and an inlet's temperature can follow a table (pasted from a spreadsheet if you like), a sine or a pulse instead of one constant: a pulsating intake inlet, pressure pulses at a runner's end, a warming inlet. On the Guided Boundaries card each value has a **Varies in time** button beside it that opens the editor with a plot of the waveform over the run; the same editor is on a boundary's page in Full mode, and the tree marks a boundary that varies. A transient run writes OpenFOAM 14's own sine, square and table functions (checked by running them: the inlet value in every written time folder followed the table to 1e-13 m/s); a steady run uses the time-mean and the set-up check offers the switch to transient, which the Run card also offers with the end time and time step. The Results history says which report follows a varying value. Fast mode holds a varying value at its mean and says so; the coupled solver, steady only, refuses; a conjugate (multi-region) case is solved steady for now, so it runs on the mean and is not offered transient; two bodies meshed as one region (cfMesh, Gmsh or a box domain) run transient like any case. A sine's amplitude is a swing: "5 [degC]" there is 5 K. A pulse whose high is below its low gets a note in the editor's preview, and so does a temperature swing that came out as a level (a parameter holding "5 [degC]", or "5 [degC] + 1 [K]", is 278 K and more inside an expression); one that would take the temperature to 0 K is refused on the amplitude, with that reason. An inlet whose temperature varies is no longer told it still has the default 300 K. A paste whose every line has thousands commas says why it took no rows instead of landing in the cell. Full mode's Results panel has the time slider and Play, and the History caption wraps instead of hiding the max. A table pasted with units or under a header such as "Time (ms)" keeps them, and the editor says which lines it left out. Changing a boundary's kind or direction (from any command) drops the profiles it can no longer vary, in the same undo step, and says which. API: `boundary.set_profile`, `boundary.profile_preview`.

- **Fast mode holds three to seven times the cells** (ADR-0047 addendum 4). The lattice keeps one set of populations, read and written in place, where it kept two; the panel's new **Storage** choice (`fast.start storage="f16"`) keeps them in 16 bits (scaled half precision, rounded at random in proportion so a steady flow has no bias; arithmetic stays 32-bit). A cell takes 108 bytes of GPU memory in 32 bits and 70 in 16, against 184, and the cap is what one buffer of the GPU holds: 28 million cells in 32 bits and 56 million in 16 on a card with a 2 GiB buffer limit, where the cap was 8 million, so fidelity 5 is no longer coarsened on a long duct or the plate exchanger. Measured against the two-buffer lattice: the same results to seven figures in 32 bits (duct, pipe, a duct at 30 degrees, a ball in a box), within 0.02 % in 16 bits; as fast or faster on every case but one small turbulent grid (9 % slower in 32 bits). A GPU without 16-bit shader storage runs in 32 bits and says so.

- **A fine Fast preview starts from a coarse one** (ADR-0047 addendum 4). Asked for at fidelity 4 or 5, a preview first settles a fidelity-2 lattice (the panel says "Warm start") and starts the fine lattice from that flow; a fidelity changed while a preview runs keeps the flow instead of starting from rest. Measured to the same answer in about a third of the time on a square duct (fidelity 4: 35 s against 90 s; fidelity 5: 131 s against 384 s) and half on a ball in a box. `fast.start warm_start=false` (the panel's tick box) starts from rest as before.

- **Fast mode has the WALE and Vreman closures** (ADR-0047 addendum 4). The panel's Turbulence choice and `fast.start`/`fast.configure turbulence=` take `wale` and `vreman`: both give a laminar shear no eddy viscosity by construction, so a laminar duct or pipe run as a turbulent preview reads its friction within 0.4 % (plain Smagorinsky reads it 5.5 % high). Automatic is unchanged (shear-improved up to a cell Reynolds number of 30, Smagorinsky above): above 30 the two new closures leave more noise in the picture than Smagorinsky does, and the addendum has the numbers.

- **Fast mode: the way to high resolution is written down** (ADR-0047 addendum 4). What the papers say about in-place streaming, 16-bit storage, sparse grids, the WALE and Vreman closures, cumulant collisions, preconditioning, curved walls and wall functions (and which of them were read, which only in abstract, which not at all); which OpenFOAM 14 options a lattice can carry and which Fast mode refuses; a ranked plan from the measurements of the earlier addenda. Everything is written clean-room from the published methods.

- **Fast mode previews conjugate heat transfer** (ADR-0047 addendum 2). A project with several bodies (two fluids and the solid between them, a heated solid cooled by a fluid) runs as it is set up: each fluid has its own flow and they never mix, and the temperature is solved through fluids and solids from the regions' materials, the inlets' temperatures and the walls' thermal conditions. The panel names the bodies, colours the plane by temperature (through the solid too) and lists each stream as the Results stage does: flow, pressure drop, temperature in and out, heat, and the heat balance. Checked against a duct's Nusselt number (-0.2 %), two conducting layers (exact) and a counter-flow exchanger (+4 % against effectiveness-NTU). A fine lattice core (the gyroid plate exchanger) runs and shows where the heat goes, but its duty reads about three times the solved case's at the cells a preview can afford: the ADR says why.
- **Fast mode's turbulent preview has a closure that leaves laminar flow alone.** Automatic takes the shear-improved closure where the cells are fine enough (a laminar duct's friction read 5 to 7 % high before, now within the entrance's 2 %), plain Smagorinsky above; the panel's Turbulence choice and `fast.configure turbulence=` set it by hand.
- **A steady preview holds.** Once steady the lattice steps slowly, so the GPU is the viewport's again, and the panel says so; any edit resumes it.
- **Fast mode in WSL.** `STOKES_FAST_ALLOW_NONCONFORMANT=1` lets Fast mode use the GPU through Mesa's Dozen (Vulkan on Direct3D 12), the only Vulkan route to the GPU in WSL, which wgpu hides as non-conformant. Off by default; how to build Dozen is in `docs/INSTALL-LINUX.md`.

### Fixed
- **Changes to a run are kept after the project is opened again**: a new name, its state or its values were written beside the run's folder and lost at the next opening.
- **A run that blows up is stopped at once.** A solver prints `nan` and goes on, each iteration slower than before, to the end of the run. It is now ended as soon as its residuals are no longer numbers, and marked failed with the field and the iteration; Stokes then says what can be changed, as for any divergence.
- **snappyHexMesh in 2D: a thin slab in cells larger than it is thick** was refused as "not a closed solid". The point inside the part is now looked for in the part's own box too.
- **Gmsh: layers on a body inside a tunnel, on half a body at a symmetry plane, and in the space between two pipes.** An opening that no layers end on is now left as it is, and one with a hole in it is closed round the hole; both used to stop the mesher. A tunnel's sides are also no longer left with their own few large triangles beside a finely drawn body.
- **Results of a run on another computer than its mesh's**: a case meshed here and solved on an SSH machine finished, but its fields could not be loaded. They are now.
- **Steady runs converge in far fewer iterations.** The velocity was no longer solved once its residual was below 1e-5, although the run was to go on to 1e-6, so many runs crept there or stopped at the last iteration. The linear solvers now go to a tenth of the residual target. A lid-driven cavity of 4,096 cells: 481 iterations instead of 1,730, with the same answer.
- **Surface mesh, then fill: a tunnel's ends are no longer as fine as the body in it.** Every opening was given the triangles of the finest wall with layers; now only an opening that meets such a wall is. A ball in a tunnel: 6,854 triangles instead of 545,336, and a mesh in 18 s where the fill had not finished in 100.
- **snappyHexMesh round a part in a large, plain tunnel** could start from a point lying in the inlet, and then meshed the inside of the part. The point is now always well clear of every face.
- **Flow over a mesh of tetrahedra could blow up** after a few hundred iterations. The velocity carried to each face is now limited there; wall friction is worked out as before. GPU runs on tetrahedra get schemes the GPU programs read.
- **Heat flux, shear stress and y+ on the walls of a warmth-driven flow** (Boussinesq density): they were missing from its results.
- **A Fast preview whose GPU stops answering fails instead of freezing**: a read from the GPU waited without limit, and a card that another program held kept one waiting 21 minutes. After two minutes the preview now stops with `fast.unavailable` (reason `gpu_stalled`).
- **Stopping a Fast Confirm stops its solve at once**: the stop and the one-hour limit were read only when the solver wrote a line, so a stopped Confirm kept its solver (every core, gigabytes of memory) running through a step of minutes. A Fast preview also releases its GPU device when it ends instead of leaving it to the garbage collector.
- **A parallel run no longer fails because Microsoft's MPI launcher broke off on a busy computer.** When it ends before the program has written a line
  ("Failed to post close command error 1717"), the step is launched again, up to three times in all.
- **Refining by a run put small cells at every wall of a cfMesh mesh**, whether the flow needed them there or not. These meshes write -1 as the neighbour of an outside face, and it
  was read as the mesh's last cell, so every cell at a boundary was compared with that one. For the same reason the wall forces of such a mesh could fail to
  be read, and a loose piece of a cell zone could be taken for part of it. Run `mesh.adapt` again for meshes refined by a run before this.
- **Stokes stood still for minutes after a run on a polyhedral mesh.** Results are now read in a process of their own, so the app keeps answering, and the reading itself is much faster: 22 seconds instead of more than five minutes for 245,000 cells.
- **Vorticity and the Q-criterion were wrong on meshes with polyhedra.** They came from a gradient that is far off on such cells. y+ and wall shear stress were not affected. Read the results of earlier runs again to see the right figures.
- **snappyHexMesh's layer figure said the wrong thing.** "Layers on 65 % of the faces" was how thick the layers came out against what was asked, not how much of the wall has them. The Mesh card and the Layers page now say so; the number is the same.
- **Wall heat flux in Results was far too low.** Against OpenFOAM's own figure in a heated pipe it was 12 % low on a plain mesh, and 48 to 101 % low with layers; it is now within 1 %. Read the wall heat flux of earlier runs again. The streams' heat and the heat balance were not affected.
- **y+ and wall shear stress on thin layers and coarse wall cells.** On curved walls y+ was taken from a cell several layers up (20 where it was 1), and the shear stress from a gradient smoothed over the cells round each point, up to a third low. Both now come from the wall cells themselves; the largest stress on a turbulent pipe is within 3 % of OpenFOAM's own. **Read the results of earlier runs again before relying on their y+ or wall shear.**
- **Pressure loss and wall friction on tetrahedra.** They read 5 to 13 % high at every cell size, because the usual gradient does not converge on such cells. Runs on meshes with tetrahedra now use gradients that do: 0.3 to 3.5 % high in a slow pipe flow, and 6 to 9 % with the energy equation on, which Stokes says before such a run.
- **Long runs and large meshes were stopped by the clock.** A solve was ended after two hours and called failed, whatever its size; it may now take a day. Meshing, checking and splitting get more time in proportion when Max cells is above 5 million.
- **Flows with solids stopped before the heat had settled** at the usual residual target, up to 11 % short, without a word. The solids had no target at all. Heat now has its own, a hundred times tighter, and a run takes about twice the iterations. Run such cases again.
- **The coupled engine gave no heat, pressure drop or temperatures for a flow with solids**: the figures are worked out after the run and were looked for in the wrong folder, and then taken for a volume flow.
- **Swept meshes lost their corners** where a corner lay inside one boundary: a duct of 20 x 10 mm in 1 mm cells came out 1.25 % too small. The outline's corners are now marked, and the duct is exact. Generate swept meshes again.
- **A sphere can be built again**: Create > Sphere and `cad.build`'s `sphere` were refused with "the profile crosses the revolve axis".
- **A journal with `cad.build` replays**: the bodies and tags got new ids, so the first record after it that named one failed.
- **A mesh is not made from a body that is still being rebuilt**: `mesh.generate` waits for it, or says which one.
- **A stopped or timed-out Confirm says so**: on Windows it could fail with "the process cannot access the file" instead.
- **An import says what it added before the read changes it**: a very quick read could replace the part first, so the events came in the wrong order.
- **A STEP part can be read again in a session**: it was refused for the unit Stokes itself had stored.
- **A wall's own number of layers is kept** where it meets another wall without a corner: a wall set to 2 beside one set to 5 got 5 (cfMesh types). Mesh such a project again.
- **Layers on one wall and none on the wall it runs into** gave a mesh that failed its quality check. With StokesMesh the layers now end there cleanly.
- Parts imported from STL, OBJ and 3MF files were invisible in the viewport: they were taken for patches of the computed mesh and hidden with it.
- **Two flows through one part**: filling every separate passage (`fluid_volume` with `all_volumes`) named only the first one's openings. Each now has its own, counted on: `opening_3`, `opening_4`, `walls_2`.
- A fluid taken out of a part with `fluid_volume` can be meshed together with that part: its tagged walls are recognised as the shared wall.
- **A Fast preview no longer fails as unstable because the GPU is busy or slow.** A start sends a pressure wave through the part, and the check took the climb to its peak for a runaway. It now compares the peaks and lets a wave that dies away pass, which also cures long pipes that failed at every start.
- **The model stays put while you orbit**: a drag turns about the centre of what is shown, not about a point a zoom to the cursor or a pan had moved off the model, so it no longer swings out of the picture. In a close-up it still turns about the detail in view. Opening or folding a card moves a view you set with the free area instead of re-centring it.
- **Results no longer time out on a mesh with a few badly distorted cells.** Such a cell's centre can lie far outside the mesh, and the search for the cell nearest each wall point then walked the whole mesh every time (over ten minutes on a 639,000-cell car, past the time limit, so the run had no fields or forces). Those centres are now searched apart: half a second, with the same answers.
- **A size changed right after a script opens a saved project rebuilds the part.** The service that rebuilds was made too late to hear of the change: `cad.update` answered ok and a run solved the old shape. The app was not affected. `cad.update` now also checks that every feature was made from its present sizes.
- **A boundary may have a name of its own:** `inlet` on the tag `opening_1` was refused before the solve as a boundary the mesher had lost. Paired device openings had the same fault.
- **A mesh size may be a formula** in `mesh.configure` (`"D / 12"`), as the agents' guide said, and it stays one.
- Results: y+ now reports its unit as `1` (dimensionless), like every other unitless field, instead of an empty string.
- **A feature that fails no longer empties the view:** the body it read comes back until a run succeeds.
- **A sketch or patch on a face that had been moved** missed the face by a few nanometres and marked nothing.
- **Lattices are drawn in seconds:** finding the faces of a fine lattice took minutes; the faces are the same.
- **Solids whose properties were measured near room temperature say so** when the material's range goes well beyond it.
- **A stopped Fast preview gives its GPU memory back at once** (ADR-0047 addendum 12). About 340 MB stayed until Python next cleaned up, so a few runs could use up a small GPU's memory.
- **A change of size is quick** (ADR-0065): an operation's worker stays for the next one of the project, so a fillet is rebuilt in about 0.1 s where it took 1.5, and edits re-run 150 ms after the last change (it was 300).
- **Boundaries stay on their faces when a dimension changes**, however it was changed. A boundary whose face is gone is left for you to pick again and never moved to another face.
- **One parameter that drives several features** no longer runs one of them on a body half way through the update.
- **A GPU run solves the pressure with the solver you chose.** `gpu.simple` and `gpu.pimple` wrote nothing in the case for AmgX and left it to the program, whose default is gpuAMG in newer builds; the case now always says which. FoamWin up to win.21 ran the right one.
- Finishing a sketch no longer jumps to the next step; picked edges and points are drawn on real parts; a small round edge is sampled round instead of as a square; a body that a later feature replaced is not offered, meshed or given a role.
- **Arrows are drawn in colour.** They came out black, and had they not, they were coloured between the slowest and the fastest arrow rather than over the legend's range. **Streamlines were paler than the legend** and stretched over their own speeds in the same way; they now match it and are shaded round. **Iso-surfaces are shaded**, so their shape shows.
- **A fluid body can be chosen again after a file was split into its bodies.** One chosen while a STEP of several solids was still being read stayed on what became a group, and every later choice was refused (`mesh.body_role`: "node type 'group' has no parameter 'simulate'").
- **An example keeps its content.** A copy closed without saving reopened empty, because only the empty project had been written; it is saved once built, and again once its import has been set up.
- Residual plots give eight series eight colours (six residuals shared four); volumes, areas and flows read in the unit that suits them (240.9 cm³, 5.643 L/s); the folder browser names folders on Windows; the Geometry card no longer shows an error for a guess of its own; the Console no longer fills with lists the start screen asks for.
- **A finished run says when the set-up has moved on**: `solve.check` compares each finished run with the case as it now stands (settings and run basis) and marks it `stale`, returned as `stale_runs`; `run.status` and `project.digest` (which now includes `solve.check`) carry it. Run reads "Run · stale", the Results and Optimise steps ask to run again, where they kept saying Converged. A boundary with no faces is marked in the Boundaries card.
- **GUI pass (Mesh, Results, Optimise, Full layout, Assistant)**: opening Results for a run whose job the host cleaned away no longer prints `agent.not_found` (`run.monitors` returns `gone`); Optimise lists only the quantities the case reads and suggests half, same and double the value; a stale pick's error names the Boundaries button as well as `tag.rematch`; the output drawer no longer widens the window, the viewport's toolbars move above each other instead of overlapping when the view is narrow, and the Assistant's column takes the theme's panel colour (it was white in the dark theme); layout saves and the Assistant's model list no longer fill the Console; the palette ranks a command named by its words above a parameter that only contains them; model labels read "Qwen 3.5 4B (compact) · 3.0 GB".
- **"Where to run" is about this computer, not the one it was fitted on**: the estimate's local rows use this computer's probe from the session (nothing new is contacted): a computer with no NVIDIA GPU, or without an engine's program, gets its row marked not ready and is never suggested, and the GPU row is named for the GPU found. The table fits the Guided card (machine with the engine under it, time, cost), marks the suggested row and says why it was chosen.
- **The engine list follows the host**: `solve.engines` now says which programs each engine runs (`needs`), and the Run card and Details list an engine whose program the solve host lacks as unavailable, naming it, as the Mesh card does for meshers (it used to offer all thirteen and refuse only after Run). The host check and the estimate read the same table, so `coupled.gpu` is checked for gpuSimpleFoam, which it runs, instead of coupledSimpleFoamAmgX.
- **y+, wall shear stress and wall heat flux in Results are read from the cells on the wall.** They came from gradients smoothed over several cells. On curved walls with thin layers y+ could read about 20 where it was near 1, shear stress up to a third low on coarse wall cells, and heat flux 12 to 101 % low on four heated pipes; the heat flux is now within 1 % of OpenFOAM's own there. **Read these three again for earlier runs.** Pressure drops, stream heat and the heat balance are not affected.
- **The Residuals page opened from the tree shows the last run's curves**; after reopening a project it said "No run yet".
- **Heat in Boussinesq flows:** the air carried 1.29 times its heat. Earlier Boussinesq runs read as out of date; run them again.
- **A solid's heated or cooled outer wall** in a case of several regions was solved as insulated. Run such cases again.
- **Flat CAD faces between bodies, and monitors on a solid's wall**, no longer stop the solver.
- **A solid smaller than the flat CAD face it sits on meshes as its own region**; it was refused as sharing no wall.
- **An iso-surface follows the time shown** in a transient run.
- **A run started from another keeps fields without a unit**, and a resumed transient run reads as finished.
- **The mesh is listed once in the tree.** It was drawn under both "Global size" and "Mesh", which left stale rows above Geometry and stopped the arrow keys there.
- **Very small flows fit their tile** (9.998e-6 m³/s, not 0.000009998 cut off), and the forces on walls stay when the mode changes.
- **Pictures and reports can be saved from the desktop window**, which ignored every download.
- **Sweeping a slice quickly no longer fails** with a server error now and then.
- **A pressure inlet can be solved**; it was offered and then refused.
- **Stop saves the iteration and ends the run at once.** OpenFOAM 14 watches a file named `stop` and Stokes created another, so a Stop waited a minute and then cancelled the run, losing everything since the last save.
- **Stream heat of the coupled engines was too small by the fluid's density** (about a thousand times for water): an incompressible engine reports a volume flow, which was taken for a mass flow. Check heat figures read from `coupled.simple` and `coupled.gpu` runs before this version.
- **A diverged run is no longer reported as simply finished:** a solver that carries on with nan or a blown-up mass balance is recognised, while it runs too.
- **Picking faces on two bodies no longer tints both whole**, Same colour looks on other bodies too, and the eyes of folders, boundaries, tags and mesh patches, and Guided's surface chips, work in 3D.
- **Save a copy works in the browser**, and the copy keeps the name you gave it.
- **The app no longer stops with React error #185 while a run starts.** The Residuals tab's selector built a new empty list on every snapshot while the active run was not in the list yet; a test now refuses any store selector that returns a fresh `[]` or `{}`.
- **`run.status` before any run answers `state: "none"`** instead of raising "no run (current)", and `run.start` says why it reused a result (`reused_reason`, and a message naming `force: true`).
- **A run an agent starts shows live in the app.** The server never announced a new run (`run.started`) or relayed its residuals (`run.residual`), so a run started through the API or MCP left the app charting the previous run until it was reloaded; the app's own Run button only worked because it resets the chart itself.
- **A wall with a heat flux or convection runs on a single-fluid case.** OpenFOAM's `externalTemperature` condition lives in a library the `fluid` solver does not load, so foamRun stopped at "Unknown patchField type externalTemperature" (FoamWin win.19); the agent now loads it for such a case, serial or parallel.
- **A perfect-gas case set from the app compiles.** The Density model's "perfectGas" reached the case writer under that name, which it did not know, so the run was refused with "has no Foundation 14 fluid writer"; it is now mapped to the writer's ideal-gas law.
- `stokes case run` waits for the run's outcome: past `run.start`'s two-hour wait the command returned and its process, which owns the job, ended a run still going.
- An orthogonal mesh (checkMesh's maximum non-orthogonality under 5 degrees) is written with no non-orthogonal corrector: every pressure solve ran twice on a blockMesh box for nothing (ADR-0053).
- **A long healthy run is no longer killed by the log limit.** The agent stopped any step whose log passed 64 MB; an 8-core hydrogen flame (11 species, about 4.5 kB of log a step) was killed at 0.294 s of its 0.3 s with nothing wrong, and the error named the pressure-solve line as the one "repeated most". Past 64 MB a step is now stopped only when one message is at least 40 % of its recent log (a flood, such as the thermo range warning); a healthy log goes on to 512 MB.
- **A long run's time, last residuals and monitors are read in full.** The residual history was read from its first 1 MB only, so a 14,766-step run reported the time and residuals of 30 % of the way through; its monitor values were read from the first 256 kB of their files and the last row was cut mid-number (a 293 K inlet read 2.9). The agent's `job.read` takes an `offset` (negative: from the end); the history is read whole in pieces and the monitors from their last rows; an older agent is read as before, less a cut line.
- Fast mode's flame table no longer fills the materials worker's log with a Cantera warning per point for a 293 K stream.

- **Fast mode no longer crawls after dropping its wall model.** When the stability guard held the flow it halved the lattice speed, then dropped the wall function, which was the real cause, and kept the halved speed: a city block in a wind tunnel ran at 0.004 instead of 0.05 and took 1,586 s for 8 s of flow. Dropping the wall function now restarts at the full lattice speed: 192 s for the same flow.
- **Fast mode keeps the flow when it slows the lattice.** When the stability guard halved the lattice speed it started the flow again from rest, so a hard case lost its developed flow at every halving (a city block in a wind tunnel was halved from 0.05 to 0.004 and kept starting over). The velocities and pressures are now rescaled to the new speed and the run goes on.
- **A run stopped at the log limit says what filled the log.** `agent.log_limit` now quotes the line the step repeated most (numbers aside) in its message and in `repeated`: a reacting run that wrote OpenFOAM's `janafThermo ... out of temperature range` 160 000 times failed with only "wrote more than 67108864 bytes of log".
- **A reacting species run no longer lets a slow flow take steps longer than its ignition** (ADR-0052 addendum). An adaptive reacting run now writes `maxDeltaT 2e-5`: at Co 0.8 a slow hydrogen burner's step grew to 1e-4 s and the chemistry overshot to 6200 K, past the thermo table, until the log limit stopped the run. Reacting runs made before read stale; inert mixing and fixed steps are unchanged.
- **A velocity inlet set to "normal" whose faces face several ways now blows in through every face.** The solve wrote one vector for the whole boundary, taken from one face, so of four tangential swirl slots one blew in, the opposite one sucked out and two blew along their own faces; the cells at the outflowing slot sat at the thermo table's 3500 K ceiling. An inlet whose faces are not one plane (`tag.anchor`'s new `flatness` below 0.9: slots on several planes, a curved opening) is now written as `surfaceNormalFixedValue`, each face along its own inward normal; a flat inlet is written as before and keeps its basis. Such an inlet with a speed that varies in time is refused (`compile.unsupported`): split it into one boundary per plane.
- **A wrong opening face is named.** `setup.defaults` warns when a picked inlet or outlet faces back into its own body. On a body cut by a boolean the face numbers do not follow the outer shape: an outlet picked as face 4 of a wind tunnel less its buildings was a building's front, and the preview blew up with no word on why.
- **Two Linux timing faults** (2026-11-26, found by running the suite natively in WSL Ubuntu 24.04). Linux stamps files from a coarse clock (about 4 ms a tick), so two writes in one tick had the same time. The results' plane cache could then drop a plane you had just viewed instead of the least recently used one, and a crash-recovery copy written in the same tick as a save was not offered on the next open. Both now stamp their files explicitly.
- **Gmsh meshes on Linux.** A distribution's Gmsh built without Netgen (Ubuntu's 4.12.1) exited with an error after saving the whole mesh, so every Gmsh mesh failed. The mesh is now kept, with a warning that its tetrahedra were not Netgen-optimised. Layers need Gmsh 4.15 (`docs/INSTALL-LINUX.md`).
- **Fast mode says why a GPU cannot run it**: an adapter without compute shaders (WSL's OpenGL driver) and a grid larger than the GPU's largest buffer binding are refused by name, where wgpu's validation error came before.
- The agent's log cap now also fails a step that went over it and exited between two size checks; such a step was reported done.
- **A panel alone in a side slot can be closed again** (Fast mode among them): its close button never appeared, because it showed only on a slot with several panels. It is now always faintly in the corner and brightens on hover. The top bar's **Fast** button now toggles the panel, like **Tree**: lit while the panel shows, with a pulsing dot when a preview keeps running with the panel put away.
- **Recent projects whose folders have gone** are one line on the start screen with a Clear button, not a grey card each (test runs had left seven "duct · Not found" cards above the real projects).
- **Settings no longer offers Docker Desktop's or Rancher Desktop's WSL distribution** as a place to run OpenFOAM.
- **Small words and numbers:** viscosity in mPa·s or µPa·s (water 0.854 mPa·s, not 0.000854 Pa·s); the Streams figures as m³/s and m²/s² (from `m3/s`, `m2/s2`); the Fast panel's fidelities as "2 · 32 cells across"; the Geometry step's "fluid: fluid" for a body named fluid; no single word or unit left alone on a card's last line; the command palette opens on its actions, the API commands after them.

- **A long transient parallel run is no longer lost while its frames are put back together.** `reconstructPar` had a fixed 30-minute limit; a 336,723-cell run on 12 cores that saved 200 frames took about 30 s a frame, ran past it and was marked failed with its solve finished. The limit now grows by a minute for every time the run writes (30 minutes for a steady run, at most a day).
- **The server keeps listening on Windows when a browser drops a connection.** It ran on asyncio's proactor loop, whose accept loop closes the listening socket on `WinError 64` (a client that resets before the accept completes); the process stayed up and refused every request, so the window and any open page went dead. It runs on a selector loop on Windows now; a test resets 1,800 connections from four threads and the server still answers.
- **The time slider explains, rather than sticks, when another program holds the run's fields.** Showing another time swaps the run's fields file, and Windows refuses that while another handle has the old one open (a second Stokes process on the project, a copy, a scan). One refusal left the slider unable to move with a bare `WinError 5`; the swap is now retried for about four seconds and then says another program holds the file. The all-times colour range also uses a scratch file of its own process, so two processes on one project no longer collide on it (`WinError 32`).
- **CoolProp is held below 8.1.** CoolProp 8.1.0 (released after 2026-11-22) gives different nitrogen and methane viscosities from the ones the built-in material records were fitted to, and lists one more fluid, so a fresh install failed the materials tests. Moving to 8.1 means refitting those records.
- **A part changing no longer walks the whole tree.** Each part event looked through every node for boundaries with a temperature profile; announcing 4,500 part changes took 5 s instead of about 0.1 s. Only the regions' boundaries are read now.
- **Energy convection is second order** (fluid writer `of14-fluid/7`). `of14.fluid` cases, and each fluid region of a multi-region conjugate case, write `div(phi,e)`/`div(phi,h)` as `bounded Gauss linearUpwind grad(e)` (steady; `Gauss linearUpwind grad(h)` transient) where they wrote `bounded Gauss upwind`: on a fixed-wall gyroid test section upwind read h.a_v 10-20 % high, and a conjugate mini exchanger converged with linearUpwind on FoamWin 14. A mesh above the non-orthogonality bar keeps upwind. Momentum and turbulence schemes are unchanged. Earlier energy runs show as out of date.
- **A conjugate mesh couples the walls its bodies share** (ADR-0042). The multi-region snappy staging wrote most of each fluid's wall into `unassigned.stl` as well as into its zone surface, so snappyHexMesh made it an adiabatic wall baffle: on a small gyroid plate exchanger 241,774 of the 304,501 `unassigned` triangles lay on the zone surfaces, 74 % of the hot wall by area was uncoupled, and the duty read about half. Triangles wound the wrong way no longer probe their own body, a triangle another body repeats is an interface, small islands of "outer" skin inside a shared wall are interface, a collar triangle is a boundary face only, and no `unassigned` triangle lies on a zone surface (on that exchanger: 47,032 `unassigned` triangles, none on a zone). Re-mesh a conjugate project to pick it up.
- **A conjugate mesh also couples walls its bodies tessellate differently** (ADR-0042). A boundary triangle was left out of `unassigned.stl` only when a zone triangle had the same centre, so where two bodies share a wall but not its triangles (a block meshed finer than its channels, or bodies tessellated apart) the solid's collar stayed on the fluid's zone as a baffle: 12 of 320 mm2 on two channels through a block, 5.8 of 336 mm2 on the same case from the implicit mesher. A triangle lying in a zone triangle's plane, near parallel and inside it, is now left out too; the regression tests measure the area of boundary on a zone, and run in CI on gridded bodies without the Rust mesher.
- **A conjugate mesh with two or more solids keeps its outer skin closed** (ADR-0042). Only the last solid is the region no zone surface bounds, so with a second solid the block a channel runs through is a zone surface too, and a channel's wall triangle crossing the block's face at a mouth lay half on it: dropped whole when its centre was on the zone, it left a hole of 0.3 to 1.1 mm2 in the outer skin outside each mouth (the leak the collar closes); kept whole, up to 0.8 mm2 of boundary lay on the zone. A boundary triangle partly on a zone surface is now cut along the zone's triangles and only the part off it staged; the tests add a second solid made before and after the block. Re-mesh a conjugate project to pick it up.
- **A stream's temperatures and duty are flow-weighted** (`results.streams`, run monitors). The run monitors' `T_mean` was an area average, and the duty computed from it read a third low on a plate exchanger. Each energy run now records `T_bulk`, the mass-flow-weighted (bulk) temperature of every inlet and outlet, and `results.streams` takes its temperatures and heat from it; the area average is kept as `T_area`. A run made before this has no `T_bulk`, and its heat is not given.
- **Fast mode no longer runs a fluid cut in pieces or reports a runaway as valid** (ADR-0047 addendum 5). Parts of a union that share a face exactly (a core box and a plenum meeting at one plane) are one fluid at every fidelity: cells whose centres fell on the shared face were solid, and the preview showed no outflow and a pressure climbing past megapascals. A fluid whose inlets and outlets the lattice's cells do not join is refused (`fast.invalid`, detail `fast.disconnected`, naming the fluid). A lattice that goes unstable without going NaN (outflow and inflow apart with the guard on or without settling, the guard holding the flow, a pressure out of range; a core filling with pressure is not one) marks its frames unstable (`instability` says why), restarts slower twice, then fails with `fast.unstable`; the panel says the numbers are not valid.
- **A sketch or shape in a project a few folders deep builds on Windows.** The implicit mesher ran in a folder named after its 64-character cache key, which pushed the working directory past Windows' 260-character limit ("The directory name is invalid"); two runs of the same request also shared that folder and removed it under each other. Each run now has its own short-named folder.

- **A transient run's results read as a transient run's** (ADR-0022 16.9). The Run card says "Finished: 0.4 s simulated in 400 steps" instead of "not converged", and has a **Save every** field with a suggestion of about 20 frames a profile period (50 over the run), offered when the run writes too few; a time step longer than the run is refused under the field. The pressure drop under the legend, the Monitors table and the Streams follow the time slider and say which time they are at. The colour range spans every written time by default, so a playback's colours compare (This time is a choice, and Play keeps one range). The History plot leaves out the start-up spike by default (Full and "from t =" show the rest), says min, mean and max instead of "settled", and an inlet's flow reads positive into the model. Residuals are drawn against time without the steady convergence line. API: `run.monitors_at`, `run.time_ranges`, `solve.write_suggestion`, `results.streams time=`.

- **Full mode's Conditions panel no longer blanks the app** on a project with a finding that has no fix (`setup.needs_physics`): its Fix button read the fix without checking for none.

- **Fast mode's round 4, corrected after an independent check** (ADR-0047 addendum 4). A reset no longer builds the lattice in host memory first (4.7 GB of host RAM at 26 million cells, 5.5 GB at 54 million in 16 bits; now none, and a hundredth of a second for three). A 16-bit store draws anew at every place on every step (the draws were sixteen a batch, reused about 125 times). The panel's status lines and Start/Stop stay in view when the window is short, the status says "Warm start from fidelity N" until the flow is steady, and the cell count shown is always the fluid's (one case read 130 k cells, then 97 k). The addendum's speed table is re-measured over a fixed window, the plate exchanger's rows say that its lattice speed was lowered four times (each a start from rest, so cold and warm were the same run), and the WALE constant is cited to a source that was read.

- **Fast mode keeps its flow in narrow passages, closes a heated solid, and says when it is under-resolved** (ADR-0047 addendum 3). Interpolated walls now keep each cell's mass (a gyroid plate exchanger's outflow was 10 % under its inflow; now within 0.5 %). Once the flow is steady the temperature runs ahead, so a solid heated by a flux closes on its power in half a minute (3.12 W of 3 W; it read 2.76 W after eight times as long). The panel says "Under-resolved" with the cells across the passages when they are fewer than ten. An opening tagged with slivers of the faces round its rim is taken as the opening. **A fine core with throats is still not to be read**: the plate exchanger reads about twice the solved pressure drop and three times its duty, and the addendum has the measurements that show why; a coarse gyroid core without a throat reads its duty within 16 %.
- **Fast mode on a restrictive core** lowers its lattice speed as far as the core needs instead of one fixed step (a pressure drop of 250 inlet dynamic heads left the outflow a quarter short of the inflow), refuses a fluid with an inlet and no outlet by name, takes a plane's offset as a length (`"2 [mm]"`), can be switched off with `STOKES_FAST_DISABLE`, and typing "Fast" in the palette finds its panel before the raw commands.
- **Fast mode's plane is drawn** (ADR-0047 addendum). In the Geometry, Fluid and Boundaries stages, where the panel is offered, starting a preview faded the body and showed nothing inside it: the plane was only drawn where the stage shows a mesh. It now shows in every stage, reaches the walls (it stopped half a cell short), and no longer comes back after Stop.
- **Fast mode's numbers are sounder** (ADR-0047 addendum, each measured). The volume flow no longer follows the pressure (it fell 5 % along a duct; fRe on the square duct goes from +1.6 % to -0.05 %); a slow, viscous flow keeps its flow rate (a fifth of it got through at Re 0.5) and settles; the turbulent preview is smooth (it carried cell-to-cell noise of the inlet speed's size behind an inlet) and holds its outlet up to the fidelity's limit; an inlet delivers its area times its speed whatever way it faces.
- **The Fast mode panel is a card with a legend.** Its text lay straight on the view. It now shows the colours' range (pressure in pascals), the flow in and out with their difference, a slider that moves the plane along its axis, the automatic plane again while running, and a note when the fidelity was raised or the grid coarsened. Stopping a preview no longer puts a 404 in the browser's console (the plane's routes answer 204 when there is no plane).
- **Fast mode can be found.** The top bar has a **Fast** button, lit while a preview runs; before, the panel was hidden and the palette listed the raw `fast.*` commands above "Open Fast mode".
- **A default FoamWin install is found without `STOKES_FOAMWIN_ENV`.** Discovery now looks in `%LOCALAPPDATA%\OpenFOAM-14-win` (and the same folder under Program Files), where FoamWin's setup installs by default; before, an unconfigured window reported no engine.
- **The no-engine and no-tutorial-folder messages name the Windows variable.** Both said only what to do on Linux (`STOKES_OPENFOAM_BASHRC`); they now also name `STOKES_FOAMWIN_ENV`.
- **Importing an OpenFOAM case and saving a study's points no longer fail with "Access is denied" on Windows.** Both ended in a bare rename, which Windows refuses while a virus scanner or the indexer has the just-written file open; they now retry briefly, as project saves already did (`stokes.model.persist.replace_with_retry`, now public).
- **blockMesh says when it drops part of a tag.** A tag that reaches the box sides but also holds faces inside the domain (a `walls` tag with a channel's sides and the pins within it) lost those faces from the mesh with no warning and the mesh marked OK; on a 20-pin channel, 5.7 % of the fluid. The result now warns with the count ("20 faces of tag walls lie inside the domain and are not in the mesh"), and the pre-mesh check says the same before anything runs (`mesh.faces_not_meshed`).
- **Poly-hexcore meshes with boundary layers no longer fold cells at concave junctions.** On a pipe tee and a branch manifold the dual step kept the concave rim where the pipes meet as a feature and left 7 and 8 negative-volume cells (checkMesh: 5 failed checks). With layers, `polyDualMesh` now gets a 120 degree feature angle (70 without layers, unchanged): both pass every check, with the same geometric fidelity. Layered poly-hexcore meshes made before this are marked out of date (driver `cfmesh/4`).
- **A WSL or SSH host whose Python lacks `msgpack` now says so.** The agent printed its address, accepted the connection and failed on the first message, so the desktop reported only `CancelledError`; it now stops first with the install command (`sudo apt install python3-msgpack`).
- Re-attaching to a finished `of14.fluid` run after reopening a project no longer reports "no executor for this engine".
- **Gmsh on lattice bodies**: two tags meeting on a smooth surface are no longer merged into one patch, the staged surface's self-crossings and cut-off pockets are repaired first, and a tessellation already finer than the sizes asked for is meshed as it is. On the gyroid exchanger this gives a tetrahedral mesh (no layers; layers are refused where the surface folds sharply), but its quality follows the display tessellation and the flow solve on it diverged: use snappyHexMesh or cfMesh for lattices.
- **A solve refuses a mesh with cells of negative volume** (`solve.negative_cells`), saying to mesh again with smaller cells, thinner layers or another mesher; the quality now also reads a mesh in pieces (`regions`) and its unused points from checkMesh. Seen on cfMesh's polyhedral mesh of the gyroid exchanger: 12 negative cells, and the solve had run.
- **A surface or body size now refines the walls left untagged**: the untagged skin (`unassigned`) was always meshed at the base size, so on a body whose walls are mostly untagged (a lattice exchanger) the size refined nothing and cfMesh at 0.8 mm with a 0.4 mm surface size lost the outlet. With neither size set nothing changes.
- **A multi-region (conjugate) solve no longer goes NaN on sealed fluid pockets**: a new mesh step (`pruneZones`, `stokes_agent.zones`) keeps each fluid zone to the cells face-connected to its inlets and outlets before the mesh is split; sealed pockets go to the solid. On the gyroid exchanger at 0.6 mm the hot region had 3 disconnected pieces and the cold 7, and the first pressure solve of each was NaN; after pruning (680 and 6 cells moved) each is one region and the solve runs.
- **A moved or rotated imported body is meshed once**: a CAD `transform` now takes its input out of the simulation as the modeller's operations do; before, the original body stayed a body of its own beside the turned copy. 3-D contour levels are spaced inside the range the legend shows, so each takes its own colour. Two compute tests that need an OpenFOAM install skip with the reason on a host without one.
- Results: a quantity that exists on walls only (wall shear stress, y+, heat flux) no longer fails on an inlet, an outlet or a slice: there it has no value and those surfaces keep their own colour (it was an error for every surface, and choosing a component of it did nothing).
- Results: Full mode's Probe panel told you to press Probe but had no Probe button; it has one. The Guided card's Time row is shown for transient runs only (a steady run's written iterations were offered as times).
- Results: colouring by a velocity component (Ux, Uy, Uz) showed no legend at all; it now has one, ranged over every surface. An XY plot against the radius no longer fails when a curved wall is among the surfaces (it takes the axis of a flat one beside it), and an Analyse error no longer stays on screen after the choice that caused it has changed.
- The first mesh estimate, precheck or Generate after any edit no longer freezes the app for 10 to 20 seconds on a drawn body: finding the point inside the fluid now takes about 0.2 s and picks the same point.
- A shape that fails to build after Finish (or after an edit, with no card open) now says why in a message instead of simply not appearing.
- An adjoint cycle or gradient check on a project set to solve on several cores no longer meshes for minutes and then fails with "the adjoint runs on one core for now": the cycle runs the adjoint on one core itself.
- Revolve works on every named profile at its default size: the default distance from the axis is 20 mm (at 10 mm the default slot reached the axis and was refused).
- The pull arrow can be dragged by its head: the depth label sat on the arrowhead, so a drag there opened the depth field.
- The sketcher hides the docks it covers and the selection toolbar, which showed through the drawing; a repeated message replaces the one on screen.
- Check gradient on a length now steps by 5 % of it or four mesh cells, and by at most half the value. It stepped every length by 50 mm (the length rule was keyed on the unit spelled "meter" and never ran), so a 3 mm corner cut was checked at 53 mm and at -47 mm and failed with "a loop of the profile crosses itself".
- A sketch coordinate or size typed as `10 + c` or `30 - c` is read in millimetres, as the plain numbers beside it are, instead of being refused with "cannot apply + to and mm".
- The view frames a body again when it grows or moves (a longer pull, a changed dimension) while the camera has not been touched, so the body and its pull arrow no longer run off the window.
- A line's four coordinates fit on one row of the sketcher's table; the Start and Check gradient buttons of the Optimise panel stay in view on a short window; "Leave out" no longer wraps in a body's role chips; the two edge handles for a hidden tree and Details no longer sit on top of each other; a project card's initials no longer show through its thumbnail; the selection toolbar no longer covers the view buttons; the viewport toolbar keeps its labels on a 1280 px window; the orbit hint no longer covers the sketcher's status line.
- "Generate the mesh first" replaces "run Mesh first" on the Run card.
- Optimise no longer opens automatically from a saved workspace when a project starts; open it from Results or the command palette when needed.
- A sketch dimension typed in millimetres now shows in millimetres in Details (40 mm, not 0.04 m), and the value field of the add-dimension row is no longer squeezed.
- A new body no longer shows a "changed" dot on the Advanced disclosure when its size is still at the default of 0.
- One stray speed sample no longer sets the colour range of the streamlines, so the lines use the full colour map.
- After Combine, Details shows the new body instead of "Several selected" for the two bodies it consumed, and a new sketch body is selected after Finish instead of sometimes being left unpicked.
- Double-clicking the top bar maximises the window, and dragging it still moves the window.
- Creating a project no longer moves the Create button under the pointer while you type a name.
- The fluid body is no longer painted solid orange once a fluid is chosen, and the grey square in the middle of the model (a marker for the fluid region) is gone.
- The "Drop a CAD file" box no longer covers the view while you model or beside the Geometry card; the sketcher no longer shows the view buttons and axis gizmo through its edge; the Pull handle shows only in Geometry.
- Fit to view keeps the model clear of the build ribbon.
- A new project's mesh starts at a size suited to the model (Coarse) instead of a fixed 5 mm.
- The Run card's residual chart has a legend, and its target label no longer covers the curves.
- Optimise: a sketch dimension is named as typed ("dimension H"), the internal path under a variable is gone, the best value is written as 1.439×10⁻⁵, a gradient refusal names the quantity and boundaries in words and clears when you switch gradient, the progress and Stop buttons stay in sight, and finite-difference runs count optimiser cycles with "solve k of n" so Stop after this cycle stops where it says.
- The Mesh card lists a mesher the selected host does not have as not available, with the missing program named, instead of failing when you press Generate.
- cfMesh meshers now run on the WSL host: the OpenFOAM environment was captured without the account's name, so programs built in your own OpenFOAM folder were not found.
- An arc drawn in the sketcher keeps its exact circle when pulled or revolved, so its face is smooth instead of a row of narrow flats with ragged lines between them.
- Flat faces of a combined body that a curved surface crosses at a shallow angle are no longer merged into one face, so their edges stay sharp and each face can be tagged on its own.

### Added

- **Fast mode: a GPU preview that follows your edits** (ADR-0047). The **Fast mode** panel (Geometry and Solve; palette "Open Fast mode") solves the case on this computer's GPU on a grid of cubic cells straight from the shapes made with Create: no mesh, a picture within a second, and an edit (a pin radius, an inlet speed) in the next frame with the flow kept. It reads the same set-up a solve does (the fluid region's material, velocity inlets, pressure outlets, no-slip walls; inlets and outlets must be flat) and shows a plane coloured by velocity or pressure with the pressure drop, the inlet speed and whether it is steady. Laminar flow is checked against the square duct's fRe = 14.227 (1.5 %); faster flow runs as a turbulent preview (LES), switched on by itself where a laminar lattice would not hold. Any vendor's GPU through Vulkan, Direct3D 12 or Metal (`wgpu`, the new optional extra `fast`); 2,000 to 3,900 million cell updates per second on an RTX 4000 Ada. The commands are `fast.check`, `fast.start`, `fast.configure`, `fast.status`, `fast.stop`, and the plane is served at `/api/fast/slice` and `/api/fast/field` (`docs/engineering/fast-schema.md`). It is a preview: run the case for the numbers you rely on.
- **A coupled solver engine, `coupled.simple`** (ADR-0044, M5 step 1). coupledSimpleFoam solves velocity and pressure as one coupled system; Stokes writes its case (the incompressible case plus the `COUPLED` dictionary: iterations, residual target, serial `SparseLU`, refused with the measured reason on a 3D mesh above 80,000 cells, where it runs out of memory or time) and runs it, then evaluates the monitors with `foamPostProcess -latestTime` because the solver does not run function objects. Laminar, k-epsilon and k-omega SST; steady and one core only, refused otherwise in plain words. Heat transfer works as its passive temperature (`solveEnergy`, `Pr` from the material, temperature and heat-flux walls); gravity is refused because it has no buoyancy. It runs wherever coupledSimpleFoam is installed: a Linux or WSL host, or natively on FoamWin built with FoamWin's `scripts/build-coupled.sh` (serial, Eigen); a host without it says how to get it. The Guided Heat transfer switch keeps an engine that already solves a temperature instead of always switching to `of14.fluid`.
- **The coupled engine runs in parallel, and beats SIMPLE on long through-flow** (ADR-0044 decision 9). With cores set to 2 or more, `coupled.simple` decomposes the case and runs coupledSimpleFoam over MPI on its PETSc backend (Schur field split with hypre AMG, adaptive inner tolerance, preconditioner reuse, pseudo-transient damping), with no 3D cell limit; one core keeps the serial direct solver and its 80,000-cell 3D limit. On a public 1M-cell square-duct case (Re 100, 6 ranks) it converged in 16 iterations and 70 s against SIMPLEC's 795 iterations and 280 s, with the same friction factor; with heated walls (800k cells, Pr 7), the whole Stokes run took 73 s against `of14.fluid`'s 447 s, with Nusselt numbers within 0.05 % of each other and 0.7 % of Shah & London. It is still slower on closed recirculating flow such as a lid-driven cavity, which the engine's description now says. The temperature equation is no longer relaxed (the SIMPLE case's `".*" 0.9` had caught it and made heated runs take 267 iterations instead of 16), and its inner tolerance is looser (relative 0.01). On native Windows a parallel coupled run is refused with what to do instead, because FoamWin builds the solver without PETSc.
- **Parallel coupled runs on native Windows** (ADR-0044 decision 10). Where FoamWin has coupledSimpleFoam's PETSc build (`bin/msmpi`, from FoamWin's `scripts/build-coupled.sh`) and Microsoft MPI is installed, the agent uses that build and runs `coupled.simple` over MPI natively; a 1M-cell square duct on 6 cores took 77 s natively against 70 s on WSL, with the same friction factor. With heated walls, the whole Stokes run took 107 s natively against `of14.fluid`'s 714 s, with the same Nusselt numbers as on WSL. Without it, a parallel coupled run is still refused with what to do instead.
- **Relaxation factors you can set** (ADR-0045). The solve settings have a Relaxation section with pressure, velocity, turbulence and energy under-relaxation for a steady run, each greater than 0 and at most 1. Leave a field empty (it shows Automatic) for the engine's own value; a set value is written into the case for the engines that relax that equation, and the page shows only the factors the chosen engine and model read. `solve.configure` takes `relax_pressure`, `relax_velocity`, `relax_turbulence` and `relax_energy`, and null clears one. With none set, every case is written exactly as before and no earlier run is marked out of date.
- **Stokes can install its own engine on Windows** (ADR-0046). When this computer has no OpenFOAM, **Settings → Compute** offers **Download and install FoamWin**: it names the release and size, downloads FoamWin's portable package from its GitHub release, refuses it unless its SHA-256 matches the one the release publishes, and runs FoamWin's own setup into your user folder (no administrator rights, no WSL). Stokes finds it there with no setting. A new `scripts/setup-windows.ps1` sets up a fresh GitHub download in one command: it installs Stokes, builds the front end, looks for FoamWin or OpenFOAM 14 in WSL, offers the same download when there is none, checks Microsoft MPI and writes a launcher. API: `host.foamwin`, `host.foamwin_install`, `host.foamwin_cancel`.
- **Choosing a mesher that makes no boundary layers says so.** blockMesh ignored a layer count with no word, and the tetrahedral type refused only once Generate was pressed. The mesher catalogue (`mesh.meshers`) now carries `layers` and `layers_why`; the Guided Mesh card, the Mesh page and the Boundary layers page show "3 layers requested; this mesher adds none" (or "This mesher adds no boundary layers") with the reason on hover, the Layers step row says the same, the pre-mesh check warns (blockMesh) or blocks (tetrahedral), and a blockMesh result carries the warning.
- **Gmsh as a mesher** (ADR-0043): "Tetrahedral + prism layers (Gmsh)" meshes a part's own volume in tetrahedra and, with layers set, grows prism layers on every wall (openings must be flat under layers); on sharp inside corners the stack must stay under about 0.6 of the wall cell, and a job that fails there says so.
- **A section cuts bodies made with the modeller solid** (`geometry.section`): the cut is computed from each body's own field and filled in its colour with its outline, so a lattice plate cuts as a plate with its channels through it instead of showing the hollow inside (the stencil cap needs a closed display mesh, and a lattice's is not). Imported bodies keep the stencil cap. 0.1-0.6 s a body on the gyroid exchanger.
- **3-D contours**: the Iso look's Count draws 3, 5 or 8 iso-surfaces of the field at once, evenly spaced through its range, each coloured by its value and see-through (Look › Glass, or Solid) so the inner levels show through the outer ones, with the walls faded, as in CFD-Post or Tecplot. The viewport's line says how many levels are in. The run's host keeps the case open between levels, so each level after the first is quick.
- **Streamlines run the whole path through narrow passages**: with At walls › Follow (the default) a line that meets a wall slides along it and goes on (`run.streamlines` `follow_walls`, traced by `stokes_agent.walk`), so lines through a lattice or fin core reach the outlet. Measured on a gyroid plate exchanger: the median line from the hot inlet ran 24 mm and stopped 4 mm into the core before; now 47 of 50 lines reach an outlet. The Stream look adds Direction (down, up, both), At walls (follow, stop) and Length (1× to 10× the model), says how many lines reached an opening and why the rest ended, and colours the lines by the field the view shows when they carry it (temperature on a heat exchanger), so lines and legend agree.
- **The section cuts through the mesh's cells** (`mesh.section`): on the Mesh stage (or with Mesh with cells on) the section plane shows every cell it passes through, outlined, filled by region (solids grey, hot and cold fluids warm and cool), in place of the hollow a clipped boundary surface showed. The mesh's host cuts it; the first cut of a large mesh reads it (13 s for 1.2 M cells), later planes take under a second.
- **Move, rotate, mirror and scale imported bodies**: the `transform` operation does to imported (STEP, IGES, BREP) bodies what the modeller's Transform does to bodies made with Create, with the same parameters; pick one or more imported bodies and use Create > Transform (Move, Rotate, Mirror, Scale). Faces keep their ids, so tags follow the body. Mesh-only bodies (STL, OBJ) are refused with what to do instead.
- **Conjugate heat transfer across several regions** (ADR-0042): a project whose regions hold more than one body (two fluids and the wall between them, a fluid and a heated solid) is meshed as one snappyHexMesh mesh, split into regions and solved with `foamMultiRun`, each fluid with its own material, inlets and outlets and each solid with its own material. The temperature is continuous through the walls the regions share. The result is shown on the whole mesh, so a cut plane or an iso-surface runs through fluids and solid alike; residuals are listed per region (`hot.Ux`, `wall.e`). Needs the energy equation on; steady, one process and one body per region for now. Two fluids that touch are refused, before meshing and after it.
- **Streams** in Results (Guided card and Full mode's Monitors): each fluid stream's mass flow, pressure drop, inlet and outlet temperature and heat Q = m cp (T out - T in), with cp from the stream's own material, and how well the heat the streams gained and lost agree (`results.streams`).
- **Keep tools** on Combine's difference: the bodies subtracted stay bodies of their own, so a solid can be cut around the fluids it holds and all of them solved together.
- Iso-surfaces of the Q-criterion, vorticity magnitude and the turbulence fields (k, omega, epsilon, nut), beside speed, T and p.
- Streamlines carry the temperature and pressure they pass through: Full mode's Streamlines section offers Colour by Speed, T or p without tracing again.
- A transient run keeps every time it writes, so playback and the animation export have every frame (it kept the last two).
- A lattice's **channels** are bodies of their own: Create > Modify > Lattice has the forms Channel A and Channel B, the fluid either side of a sheet's wall. The flat ends of a lattice body are faces that can be picked (they were merged into the lattice wall).

- Results: every variable a run can show is in one field picker (Guided card and Full mode's Contours panel): grouped (Velocity, Pressure, Temperature, Turbulence, Flow features, Wall, Time-averaged, Functions), searchable, each with its symbol, units and a one-line meaning; a variable the run cannot compute is listed with the reason (`results.variables`).
- Results: derived quantities. Dynamic pressure, total pressure and the pressure coefficient (reference speed and pressure from the run's inlets and outlets) are built-in field functions; vorticity, the Q-criterion, wall shear stress, y+ and (with heat transfer) the wall heat flux are computed by the agent from the velocity gradient when it extracts a run's fields (`stokes_agent.derived`). Each reports, plots and colours like any field, with its units. A run read before this lists them as not yet available, and the picker offers "Read the fields again" (`run.time` at the time shown) to get them.
- Results legend: the variable's name and symbol with units written with powers (m²/s²); labels at the band edges of a banded map; a cap on an end of the bar and a "data … to …" line when the colours span less than the data.
- Results: a hover readout. Moving the pointer over the coloured model shows the field's value there (symbol, value in the legend's format, units) in a small tag, with no mode to turn on; it reads the values the surfaces are coloured with, linear on each triangle as the probe is.
- Results: a Show row on the Guided card lists every boundary and slice as a toggle, so a wall can be hidden to see the slice inside without leaving Results.
- Results: clip to range (Full mode, Contours): values outside the colour range keep the model's own colour instead of the end colours, as Fluent's "Clip to Range" does. Fit is offered in Full mode's range menu too.
- Results: the colour map is chosen from a list that shows every map as it is drawn, with the diverging maps marked and Reverse beside them.
- `web/walk_results_gui.mjs` presses every Results control in both modes on a solved project and lists what goes wrong.
- **Lattice** (Create > Modify): fills a body with a gyroid, Schwarz P or diamond surface, as a sheet (a wall of a given thickness with a channel network either side, the heat-exchanger form) or as a network (one solid, with a bias for how much of the volume it takes), with the cell size and the origin of the cells.
- **Fillet** in the sketcher: with Select on, a radius and Round put a tangent arc on every corner where two lines meet, or on the corners between the selected lines; one Undo takes them back.
- Guided mode shows more of what a run needs: the Run card has the **residual target** (also a Basic field of the solver settings now), and the Mesh card says how many cells the chosen size is expected to give before Generate is pressed.
- The tree's Explore section opens **Shape optimisation**, the **Design table** and the **Plots**, so Full mode reaches what the Optimise step opens in Guided mode.
- A step's card fades in when the step changes, and the step that is working pulses in the flow strip.
- `web/record_bend_walkthrough.mjs` records the walkthrough from a sketch to an optimised 90° bend, and `web/cut_walkthrough.mjs` turns the recording into an mp4 with the waits run fast. The GUI walks can drive an installed Chrome (`STOKES_WALK_CHANNEL=chrome`) and record video (`STOKES_WALK_VIDEO`).
- The flow strip has a seventh, optional step, **Optimise**, after Results: its card opens the Optimise panel (shape optimisation, with a status line for the running cycles) and the parametric studies (new study, design table, plots); it is done once an optimisation finished or the project holds a study, and the app never opens it by itself.
- An adjoint gradient for the equal flow split, from the open-source adjoint solver (ADR-0041, proposed; experimental, its verification runs are pending). Where the compute host's OpenFOAM install has `adjointFoam` (beside the solvers, or the copy Stokes bundles as a separate GPL program in `bin/openfoam-adjoint`; built from `of14-adjoint`), `shape.optimise` and `shape.check` accept `gradient: adjoint` for `objective: flow_split`: the case is written for `adjointFoam` (zero adjoint velocity at the inlet, the objective's outlet conditions, `system/adjointDict` with the flow-rate partition over every pressure outlet and equal targets), one solve per cycle instead of N + 1. Finite differences stay the flow split's default; adjoint rows say `gate: unchecked` until a passing check of the same part, quantities, objective and outlets in the session. Without the program the adjoint is refused before any meshing (`solve.adjoint_missing`, with how to get it); a split that leaves a pressure outlet out takes finite differences only. `shape.gradients` says which gradient sources the host allows, and the Optimise panel offers Adjoint for the flow split only then. The pressure-loss adjoint case is unchanged byte for byte (golden files), and so is every earlier run's basis.
- Equal outlet flows as a shape-optimisation objective (ADR-0040, proposed): `shape.optimise` takes `objective: flow_split` (J = Σ (Qᵢ/Q − 1/N)² over the pressure outlets) with `gradient: finite_difference` (N + 1 ordinary solves per cycle, rows labelled `finite_difference`, each solve a `shape.probe` event), `fd_step`, `target` (stop at max |Qᵢ/Q − 1/N| ≤ 0.01 as `target_reached`) and `noise_floor`. The agent's `job.sensitivity` returns each port's flow, backflow share and mean pressure (`flows`, from `phi`), and with `adjoint: false` runs on an ordinary case. A cycle whose flows do not balance (over 0.5 %) or whose outlet takes flow back in is refused. Coplanar outlets keep their own caps when the part is rebuilt (nearest-centre retag). `tools/manifold_demo.py` builds a one-inlet, four-outlet manifold through the API and runs the whole optimisation headless.
- The adjoint is gated (ADR-0040): `shape.check` takes several quantities (`parameters`) and `objective`, tests each finite difference for consistency and signal (`inconclusive` with a suggested step when it fails) and returns `verdict` (`passed`, `failed`, `inconclusive`, `no_adjoint`) and the cosine; adjoint rows say `gate: verified | unchecked` and a failed check blocks the adjoint. `shape.optimise` refuses the adjoint for a quantity that moves or resizes a port, stops at the second cycle as `gradient_disagrees` when J moves against the gradient, and reports `improvement` and whether it is `significant` against the noise floor. The default check step no longer collapses for a quantity at zero.
- The flow split in the Optimise panel (ADR-0040): the objective is picked from Pressure loss, **Equal flow split** and Reach a volume; the flow split lists the project's pressure outlets to share among (`shape.optimise` takes `outlets`, at least two) and a target in percentage points of the equal share. The gradient source is chosen and labelled with its cost: Adjoint (one solve a cycle, laminar only, unverified until a check passes; not offered for the flow split) or Finite differences (N + 1 flow solves a cycle, with the step as a percentage of each variable's span). Check gradient runs over every variable and says **verified**, **inconclusive** (noise or curvature, with the step to try) or **disagrees** (with the wrong sign named), with the finite difference and the adjoint per quantity. Each cycle's share per outlet is tabled against 1/N, the largest deviation is charted against the target, the CSV carries the shares, and the result says whether the improvement stands above the noise floor.
- `shape.apply`: Apply best point on a part made with Create now sets the values (one undo step), runs the part's operations again and finds its boundary tags on the rebuilt surface (planes and nearest tagged centre), so the tags are current and the case meshes; before, every tag on the part was stale after an apply. It runs in the background and reports `shape.applied`. `web/e2e_manifold_gui.mjs` walks the manifold from a new project to the optimised geometry.

- Direct sketch and pull (ADR-0039, proposed): the sketcher now lies over the 3D view registered to it (the camera is held face-on and orthographic to the sketch plane, so the grid and the entities line up with the model behind, dimmed), and a new sketch starts by choosing XY, YZ or ZX from thumbnails. **Finish pulls the profile at once** with a default depth (half its larger side, rounded) instead of opening a card, and selects the new body. A body made by an extrude carries a **Pull handle**: drag the arrow to change the depth (one `parameter.update`, one undo step), or click the value at its tip and type a length or an expression. While dragging, and until the rebuilt body arrives, a translucent ghost of the target shape is drawn in the browser from the 2D profile, so the view is never empty. Implicit bodies are shown at a coarse cell first while their display mesh is made (measured: the first body on screen 1.4 to 2.2 s after an edit instead of 3.7 to 4.4 s for a 40 × 20 × 20 mm pull).

- MCP connector for Claude Code (ADR-0010): `stokes-mcp` (`python -m stokes.mcp`) serves four tools (`stokes_search`, `stokes_describe`, `stokes_run`, `stokes_events`) over the whole command API on standard input/output, needs the `assistant` feature, and sends instructions so Claude reaches for Stokes on CFD tasks. `connectors/claude-code/` holds the plugin (manifest, `.mcp.json`, skill, README). Not yet published.
- Implicit geometry, slice 1 (ADR-0035): three new operations build parts from closed-form fields. `implicit_primitive` makes a box, rounded box, cylinder, cone, sphere, torus, capsule or half-space, `implicit_transform` moves, turns, mirrors or scales an implicit part, and `implicit_boolean` unions, intersects or subtracts them. The parts (`family: implicit`) get a display mesh from the new `stokes-implicit-mesh` program (Rust, on Fidget; `native/implicit-mesh`, built separately; see its README) and re-run when an upstream parameter changes. Their surfaces are closed and free of folded triangles (the mesher removes the ones dual contouring leaves), and they shade smooth with sharp creases. In the app, **Create** (viewport toolbar, Guided Geometry card, the empty project's hint, the palette) offers Shape ▸ Box…Half-space, Transform ▸ Move/Rotate/Mirror/Scale and Combine ▸ Union/Subtract/Intersect; the card and Details show only the parameters the chosen kind uses, edits re-run the chain, and the tree says each operation's kind and main value. B-rep operations refuse implicit parts and the other way round. Contract: `docs/engineering/implicit-schema.md`.
- Gradient-based shape optimisation (ADR-0038, proposed):
  - An **Optimise** panel in Explore (Commands palette: Open Optimise). Pick a part made with Create; choose from the quantities that shape it (`shape.variables`), each with suggested bounds. Start (`shape.optimise`) shows J and |∇J| per cycle, and Apply sets the best point as one undo step (`parameter.assign`).
  - Two objectives: "reach a volume" (exact gradients) and **pressure loss (adjoint)**. Each adjoint cycle runs on a private copy of the project: rebuild the part, find its inlet, outlet and walls again (`stokes.geometry.retag`), mesh, run FoamWin's `adjointShapeOptimisationFoam` (engine `of14.adjoint`), and read J and the wall sensitivity in the agent (`job.sensitivity`). Long work runs in the background and reports through `shape.step`, `shape.cycle` and `shape.finished`; Stop is `shape.cancel`. **Check gradient** (`shape.check`) compares the adjoint gradient with a central finite difference on the user's own case.
  - Fixed while checking it against finite differences: the sensitivity's sign, and the adjoint inlet velocity, which must be −U_in at full speed rather than the solver tutorial's unit vector. `tag.rematch` with a given result now stamps the part's current version even when the face ids are unchanged.
  - The pieces underneath:
    - the adjoint case writer (`stokes.compile.of14.adjoint`), for Foundation 14's `adjointShapeOptimisationFoam` with laminar flow and the porosity off;
    - the wall sensitivity, read from the solved case (`stokes_agent.sensitivity`, `stokes_agent.foamascii`, run by the agent as `job.sensitivity`);
    - its gradient on an implicit part (`stokes.geometry.sensitivity.wall_gradient`);
    - the SLSQP and L-BFGS-B driver (`stokes.explore.optimise.gradient`).
- GUI walk-through of the whole path on a new project (`web/e2e_adjoint_gui.mjs`: start screen, a box minus a sphere from the build ribbon, Fluid, Boundaries, Mesh, Run, Results, adjoint optimisation, gradient check, Apply) and the problems it found, fixed:
  - the adjoint cycle stopped on a project whose walls were left "wall by default": it now tags the faces nobody tagged as the walls of its private copy;
  - the cycles' private copies were listed on the start screen as recent projects (24 entries after one session): a private session is never listed;
  - Optimise had no title or card, showed a truncated path for the variable, wrapped its result badly, squashed its chart, and ran under the view buttons: it is now a card that scrolls, names the variable ("sphere Radius · now 4 mm"), shows values in mm, draws a marker per cycle, and defaults to the pressure loss when a flow is set up;
  - Optimise is reachable from the Results step ("Optimise…"), not only from the command palette;
  - the build ribbon: the "Drag to orbit" hint no longer covers its tools and its right end no longer runs under the axis gizmo; the context toolbar keeps clear of an open operation card; a multi-selection lists names, not ids.
- Parametric geometry (ADR-0037, proposed):
  - Every number of the Create operations can be an expression: positions, sizes and centres per component (`R / 2`), and counts as whole numbers (`N`).
  - Changing a parameter re-runs every operation that reads it.
  - Drawn sketches have named dimensions, and their coordinates can be expressions of those dimensions (`W / 2`).
  - Studies take `engine=geometry`, which rebuilds the shape at each point and measures volume, area, extents and centroid (`geometry.parts.<part>.volume`).
  - `implicit.normal_velocity` and `implicit.gradient` give shape derivatives for adjoint coupling.
  - New commands: `geometry.measure` and `expression.evaluate`.
- Sketcher and modelling tools (ADR-0036, proposed): a 2D sketcher in the app draws lines, rectangles, circles, three-point arcs, splines and polygons on the XY, YZ or ZX plane, with snapping to ends, midpoints, centres and the grid, dragging, an editable entity table, undo and a closed-loop check; Finish pulls or revolves the drawing (`implicit_sketch` with `profile: custom`), and **Edit sketch…** reopens it from the sketch or from a body it made. New operations: `implicit_split` cuts a body by a plane into two parts, `implicit_offset` grows, shrinks or shells a body, `implicit_pattern` makes linear and polar patterns, and `implicit_boolean` takes a `blend_radius` that rounds every seam. **Create** is now a build ribbon along the bottom of the viewport with Sketch, Shape, Transform, Pattern, Combine (with Split) and Modify groups, each tool with its own icon; the palette gains `create.pattern` and `create.modify`. Body rows in the tree no longer say "0 m" before a mesh size is set.

### Changed
- **Hex-dominant cfMesh meshes solve faster**: once the mesh is finished, its cells are numbered so that neighbours lie close together in memory. Measured up to 1.1 million cells: 14 to 21 % less time per iteration on one core and up to 6 % less on four, for 0.4 to 4 s once. The other meshers' meshes did not gain and are left as they are.
- **Larger cases on your own computer**: one job may now hold half of the free disk (at least 1 GiB, at most 64 GiB) instead of 1 GiB, and a mesh over 2 GiB can be taken into its run. `STOKES_AGENT_MAX_JOB_BYTES` still sets it.
- **Meshing no longer slows to a crawl when the computer is busy** (cfMesh and StokesMesh meshers on Linux): threads that wait for each other now soon go to sleep instead of holding the processor.
- **GPU runs converge in fewer iterations**: gpuSimpleFoam now gets the CPU engine's SIMPLEC settings, and gpuAMG solves the pressure unless you choose AmgX. In the solver's own tests one case took 329 iterations instead of 867 and another 34 s instead of 61 s. Needs FoamWin win.22 or later; an older one is named before the run starts. Earlier GPU runs are shown as out of date.
- **Mass-flow inlets report their flow and pressure**, so finished runs of such projects read as out of date once.
- **Incompressible pressure is in Pa** in the legend, the pressure drop, the probe, averages, streams, monitors, iso-surfaces and the report, from the density the run was solved with; p/rho is in the tooltip. A colour range saved in the old unit is not applied.
- **STL export asks for a name and a folder**; it starts in the project's `exports` folder.
- Shape optimisation: the adjoint's wall sensitivity now comes from the solver when it wrote one (ADR-0041 decision 8). `job.sensitivity` returns the open-source adjoint's own `shapeSensitivity` (written by `adjointFoam` at each solution time) when the case has it on every wall patch, and reconstructs s from U and Ua as before otherwise (Foundation's `adjointShapeOptimisationFoam`, older cases). On the snapped T-junction meshes this takes the adjoint/finite-difference ratio from 1.34–1.49 to 1.14–1.24. The answer says which (`source: solver | reconstructed`); adjoint rows carry it as `detail.sensitivity_source`, `shape.check` as `sensitivity_source`, and the Optimise panel shows it beside the best point and the check verdict. A written field with a value that is not finite is reported as an error.
- Front end: Vite is 8.3.8 (8.3.0 to 8.3.2 had a high-severity advisory for the dev server), and `web/package.json` declares Node 22.12 or newer with `engine-strict`, so an older Node stops `npm ci` with a clear message instead of failing later in the build.
- Install guides: `npm ci` instead of `npm install` (Node 22's npm 10 rewrote `package-lock.json` and left every new checkout modified); the real download size; FoamWin is found without configuration in its default folder; notes on OneDrive-synced folders, the unsigned FoamWin installer and SmartScreen, and cloning the documentation-only `main` branch by mistake.
- Mesh: `mesh.generate` no longer blocks the server while it prepares the case (ADR-0024 addendum 2026-11-14). It answers `preparing` at once; a worker builds the surfaces, checks the host, writes the case files, sends them and starts the job, announcing each step (`mesh.preparing`, with the bytes sent while staging) and the end (`mesh.prepared`). The Mesh panel, card and stepper show the step by name with a bar that moves, and **Cancel now works during preparation**: before the case is replaced the previous mesh stays as it was; after, the new result ends cancelled and a half-sent job is deleted. The CLI, `wait=true` and journal replay run the same steps in place, as before.
- Optimise panel, from the Windows walkthrough of 2026-11-13: variables are chosen by name ("Sketch 1 · pull distance", the full reference under the row and on hover) with bounds typed in mm or degrees; J and |∇J| are drawn on numbered axes with J's unit (m⁵/s³), with a per-cycle table and **CSV** export of the history; a run shows its cycle, step (of six) and elapsed time, with **Stop after this cycle** and **Cancel this cycle**; the gradient check is its own run, shown as "Check 2/3", with its own Cancel and result line, and no longer repeats the optimisation's last status. `shape.step` now carries `cycle`, `step_number`, `steps`, `elapsed` and, for a check, `check`/`checks`/`check_run`; `shape.cancel` takes `now` to stop the CFD cycle under way; `shape.check` can be cancelled between and during its three evaluations (`status: cancelled`); `shape.variables` gives each label's `body` and `quantity`.
- Mesh: while a Generate press prepares the case (surfaces, case files, staging), the Mesh panel, card and stepper say so with the host and the time so far instead of "Working on the last request" (the named steps and Cancel are in the entry above).
- Sketch Finish: a status line at the top of the view says what is being built, the pull depth, the run's progress and the time, with Cancel; a toast names the depth Finish chose, and the body's Pull field opens as soon as its handle is on screen. The "Drop a CAD file here" hint no longer stays over a body being built.
- Boundaries card: a flat unassigned face says the axis it faces ("Face 3 · flat, facing −Z"), from the server's mean normal. Start screen and Open dialog: one row per project however its path is spelled, a location long enough to tell same-named projects apart, and the full path on hover. The build ribbon folds away on leaving the Geometry stage.

- Geometry cards and the ribbon after the live review: the modeller's cards, pages and tree count in millimetres and degrees whatever the solver's display units (a bare number means the same in every field), and a part's size is printed in the scale bar's unit. Cards are titled by what they make or do (Cylinder, Move, Subtract, Sketch · Pull), choices read as words (Rounded box, Subtract, XY plane), the dimension captions and the raw outputs JSON are gone, Enter in a field runs the card, the unit chip takes no Tab stop, and "Run on change" is the operation's page setting ("Update automatically"). A transform or a combine names its target and its tools ("Cut from plate, Cut with pin") with a swap; a new body is called what it is (cylinder, extrusion) or keeps the name of the body it changes; consumed steps sit under their operation in the tree instead of among the bodies. Deleting a body that operations are built from asks first, names them and deletes them with it (one Undo brings all back); deleting a body made by an operation deletes that operation, so no stale operation is left. The context toolbar steps aside while an operation card is open and the scale bar moves clear of the card. The ribbon's Sketch group is the sketcher's own tools (Line, Rectangle, Circle, Arc, Polygon, Spline open the sketcher with that tool), the ribbon folds groups into menus when it does not fit, its close button sits after the tools, and while it is open S sketches, P pulls, M moves and C combines. Double-clicking a body, the top of its context menu and its context toolbar offer "Edit sketch" or "Edit <operation>", and the body's Details shows the values that drive it.
- The sketcher (ADR-0036 addendum): it owns the keyboard while open (L line, R rectangle, C circle, A arc, S spline, P polygon, V select, F fit, G grid snap, Esc, Enter; nothing reaches the app behind it), sizes are typed while drawing (after a rectangle's first corner `40 Tab 20 Enter`; a line's length and angle; a circle's radius or diameter), rectangles and polygons stay one entity with their sizes drawn on the sketch and editable there (a size may name a dimension, `W`), undo and redo (Ctrl+Z, Ctrl+Shift+Z, Ctrl+Y, buttons) take back the drawing, its bindings and its dimensions together, Cancel asks before it drops an edit, a bare number is millimetres everywhere in the sketch including dimension values, an expression that does not evaluate is flagged on its field and stops Finish, a line chain ends on any open end, re-editing starts in Select, right-click finishes a chain, and Finish is one command (`parameter.update`: set several parameters of one node as one undo step and one rebuild). The drawing is translucent over the viewport and covers the side docks instead of squeezing when the window is narrow.
- Documentation: the README is rewritten with the elbow case in nine screenshots (geometry, boundaries, two meshes, residuals, velocity, temperature, streamlines, Full mode) in one orientation, plus montages of the three themes in dark and light and of nine colour maps, install guides for Windows (`docs/INSTALL-WINDOWS.md`, FoamWin) and Linux (`docs/INSTALL-LINUX.md`), a usage tour (`docs/USAGE.md`) and a Buy me a coffee link (`.github/FUNDING.yml` adds GitHub's Sponsor button).
- The Mesh settings gain a **Speed** profile for snappyHexMesh: **Fast** uses two cells between refinement levels and shorter snapping and layer loops, so it makes about 17 % fewer cells and meshes quicker at a slightly coarser result (ADR-0048). It is the Guided Mesh card's **Fast meshing** switch and `mesh.configure { values: { speed: "fast" } }` in the API; balanced stays the default and produces the same dictionaries as before. Measured on the Ahmed body at 2 ranks: 34.6 s / 198,268 cells against 40.4 s / 238,131 balanced, with `checkMesh` still reporting only the tutorial's known finding. No GPL code is used; the app still drives stock `snappyHexMesh` as a process.
- Found by running Fluent's mixing-elbow example (water, 0.4 m/s at 20 °C and 1.2 m/s at 40 °C, realizable k-ε, energy on) through every mesher from the Guided screens:
  - **A lost inlet no longer gives a silent wrong answer.** cfMesh's Cartesian mesh at 5 mm cells dropped the 25 mm hot inlet (a patch with 0 faces), checkMesh said ok, and the run solved one cold stream (293.4 K at the outlet against the 296.3 K energy balance). The Mesh card now says which inlet or outlet has no faces, and Run refuses with `solve.boundary_not_meshed` until the mesh has it.
  - **Parallel heat-transfer runs work on Windows.** decomposePar stopped at "Unknown patchField type compressible::alphatJayatillekeWallFunction"; the agent now loads the generic patch fields for decomposePar and reconstructPar on Windows (a fixed library it names itself; `-libs` stays refused from clients).
  - **Tetrahedral and other high non-orthogonality meshes solve.** Above 70 degrees the case uses `limited corrected 0.33`, a second non-orthogonal corrector, upwind for the kinetic energy term, a cell-limited velocity gradient and tighter under-relaxation; the elbow's tet mesh (79.8 degrees) had diverged to a negative temperature at iteration 67. An ordinary mesh's case and run basis are unchanged.
  - **Energy runs are steadier** (fluid writer `of14-fluid/6`): every equation is under-relaxed, the turbulence fields included (k-omega SST had gone to NaN in its first omega solve), and each energy case carries a `limitTemperature` constraint at Fluent's own limits (1 to 5000 K) so a first-iteration energy overshoot no longer stops the run with "Negative initial temperature". Earlier energy runs show as out of date.
  - The Mesh card says what "quality needs a look" means (each check above its limit), and shows real progress for every mesher (only blockMesh had step names, so the others showed an indeterminate bar).
  - Boundaries can be renamed in place (double-click the name; the tag, and so the mesh patch, follows), and two of a kind show their names ("cold_inlet", "hot_inlet") instead of a cut-off "Inlet · inl…".
  - The Guided card stops above the viewport toolbar when the Console drawer is open (the Fluid card's Next button was under it), and the Mesher choice is wide enough to read.
  - The view cube is no longer cut in half by the section plane a Results slice turns on.
  - A reopened tutorial shows its mesh after a page reload too (the tree could arrive after the runs).
  - **k-omega SST converges on the polyhedral mesh.** cfMesh's `pMesh` left the symmetry plane bent along the edge where a pipe wall meets it (49 points up to 3.3 mm off, with 5 mm cells), and SST diverged from those cells; the same case converged on the snappy and hex-dominant meshes. The polyhedral type now meshes a planar symmetry face as `symmetryPlane`, flattens it with cfMesh's `improveSymmetryPlanes` and sets it back to `symmetry` (driver `cfmesh/2`); SST then converged. The agent allows the two new steps, with `foamDictionary` pinned to that one edit of `constant/polyMesh/boundary`.
  - **A bent symmetry plane is reported.** After every mesh, each planar symmetry patch is measured from its own points (`meta.symmetry_flatness`); one with points more than 2 % of a cell off the plane makes the mesh "needs a look" with a sentence saying how many points, how far, and that a run can diverge there. checkMesh passes such meshes: the tetrahedral one (2.8 mm off) said "Mesh OK" and its run diverged. The Guided Mesh card now shows the mesh's warnings.

- Tutorials solve on several cores: the Run card's **Cores** (the solver settings' `cores`) now applies to an imported case. A tutorial whose Allrun is already parallel runs its parallel steps on that many MPI ranks; a serial one with a single `foamRun` solve is decomposed, solved over MPI and reconstructed by Stokes; `decomposeParDict` is written for the core count. Multi-region cases, legacy solvers and meshing stay on one core, and the run says why. Measured: pitzDailySteady on 4 ranks converged in 293 iterations (285 serial). On Windows the generic patch fields library is loaded for a decomposed run, without which decomposePar stopped on pitzDaily's unused `0/v2`.

- Standard views are easier to pick: a row of **Front / Back / Left / Right / Top / Bottom / Iso** buttons sits against the view cube (hidden with it), the cube's negative axes are labelled -X, -Y, -Z in their axis colours, and the seven views have default shortcuts Alt+1 to Alt+6 and Alt+0 (Iso).
- A tutorial's settings can be changed in Guided mode: its Fluid, Boundaries and Run cards show the case's own flow model, viscosity, boundary values and types, end time, time step and write interval, edited with the same `case.set` overrides (and revert) as the Full-mode case panel.
- The Guided Mesh card has a **Mesher** choice (blockMesh, snappyHexMesh, the cfMesh types), as the Full-mode Mesh panel does.
- The tutorial list now says **coded** for cases whose Allrun copies runtime code in from `resources/` (angledDuct, mixerVessel2D, sloshingTank, ...), which the import refuses; before they were listed as ready. A `#calc` the import can evaluate no longer makes a case coded in the list.
- A refused tutorial leaves nothing behind: `tutorial.open` closes the project it made, removes its new folder and drops it from Recent (`project` is null in the reply).
- A tutorial's mesh is drawn on every step once it is built (Mesh, Run, and Results before a field is chosen), and after reopening the project; Show mesh cells draws its cell edges. A tutorial has no wall patches, so its mesh is the results slice, which was drawn only in Results with a field chosen and so never appeared after a mesh-only Generate.
- The measure readout says "Distance between the two picked points" for two clicks on one face, instead of "two vertices".

- Tutorials open on the Mesh step with a **Generate** button. A case from the start screen has no CAD, so Guided mode now lands on Mesh, and Generate runs only the case's own mesh steps (blockMesh, createZones, transformPoints, ...; `run.start {case, mesh_only}`, a run record of `kind: mesh`) and shows the mesh before anything is solved. Run then solves it; a full Run still builds the mesh too.
- A tutorial that cannot be imported no longer leaves an empty project open: the start screen stays and says which file and why. Before, the reason was a toast that vanished over a blank project ("nothing loaded").
- ballValve (both versions) and other tutorials now import: plain-arithmetic `#calc` in a case's copy is replaced by its value (ADR-0033; anything else is still refused), a case's own function files (`system/wallsSurface`) count for `#includeFunc`, and the allow-lists accept `potentialFoam -pName`, `transformPoints -pointZone` and `createNonConformalCouples <patch> <patch>`.
- Transient runs gain three controls in Solve settings → Transient: **Adaptive time step** with **Max Courant** (`adjustTimeStep`/`maxCo`, starting from Time step), **Write every (time)** in physical seconds (`adjustableRunTime`, or `runTime` with a fixed step; zero keeps writing every N steps), and **Time-averaged fields** from **Average from** (`fieldAverage` writes UMean, pMean and nutMean or kMean, and TMean with energy). Off by default and ignored for steady runs, so no existing case or result changes. Checked on FoamWin with a WALE LES: the step grew from 0.0006 s to 0.002 s under Co 0.8, fields were written every 0.01 s, and the averages were written. Results does not list the averaged fields yet.
- Every turbulence model in the Flow model list now runs on the incompressible solver. The incompressible case writer only knew laminar, so k-ε, k-ω SST and every other model the list offered (including Guided mode's two Turbulent choices) was refused when the run started; it now writes the model's `momentumTransport`, initial fields, schemes and solvers from the same module the thermal solver uses, and writes transient cases (PIMPLE, Euler) for the LES, DES and SAS models that need one. Laminar steady cases are written exactly as before. Also fixed: `SpalartAllmarasIDDES` named a delta OpenFOAM 14 does not have (`IDDESDelta`), `dynamicLagrangian`'s `flm`/`fmm` fields had the wrong dimensions, and `DeardorffDiffStress` is offered for the incompressible solver only (OpenFOAM 14's compressible form stops on its first step). Checked by running every model on both solvers on FoamWin.
- Stop keeps what the run solved. Pressing Stop on a running solve now asks the solver to write the iteration it is on and end cleanly (every case carries OpenFOAM's `stopAtFile` function, and the agent's new `job.stop` creates the file it watches), so the run finishes as a result: its fields can be shown in Results and a new Resume button (`run.resume`) continues it from that iteration on the same mesh (`startFrom latestTime`, the newest time folder copied in by the agent) up to the Iterations limit. Before, Stop killed the solver and everything since the last scheduled write was lost. A run with no solver going yet is still cancelled. New: `run.stop`, `run.resume`, agent `job.stop` and `job.times`, `copy_from.latest_time_from`; run records carry `stopped` and `resumed_from`.
- Choosing a turbulence model (k-ε, k-ω SST, …) now clears the "needs the turbulence models: choose them in Physics → Flow model" note on every inlet and outlet, as turning energy on already did for the energy equation. The note stayed after a model was chosen, so turbulence looked unconnected although the case was written and solved with it.
- Measure works again and reads like a CAD measure. A pick on a curved face (a pipe's barrel) and a flange printed "—": the barrel was treated as the tangent plane at the click. Curved faces are now measured as surfaces, by the exact minimum distance over their triangles, and the dimension line is drawn between the two closest points rather than the two clicks. A Measure panel beside the view picks the target (Vertex, Edge, Face, Body; the edge or vertex under the pointer is highlighted before the click), names the two elements, and lists the distance with dX, dY and dZ, the angle between two planar faces or straight edges, each element's own length, area or volume, and a vertex's X, Y, Z; Clear starts again. Two parallel faces' dX/dY/dZ now describe the normal gap (the line used to lie along the first face).
- The Guided Mesh card takes the number of cores snappyHexMesh runs on (the mesh settings' own Cores). Before, only Full mode showed it, and the Run card's Cores is the solver's, so a mesh made in Guided mode always ran on one core.
- Four more mesh types, chosen from the Mesher list (ADR-0032): Hex-dominant (cfMesh cartesianMesh), Tetrahedral (cfMesh tetMesh), Polyhedral (cfMesh pMesh) and Poly-hexcore (cartesianMesh then polyDualMesh). Each meshes the fluid part's own volume, keeps the boundary names and types, takes the local sizes and wall layers already set (the tetrahedral type refuses layers, which this cfMesh build cannot grow cleanly), and runs as a background job with progress and cancel; Cores sets cfMesh's OpenMP threads. The agent now allows cartesianMesh, tetMesh, pMesh and polyDualMesh.
- Results reports and plots in the style of Fluent and Discovery (`docs/engineering/results-postprocessing-gaps.md`). The Results card has an Analyse block: **Report** gives surface integrals on any boundary or the slice — area, area- and mass-weighted average, volume and mass flow rate, min/max, standard deviation and the uniformity index, per surface and net, with units and a CSV (`results.surface_integrals`); **XY plot** plots a field against x, y, z or the radius from a surface's own axis, so an outlet shows its velocity profile (`results.surface_plot`); **Histogram** shows how much of a surface's area is at each value (`results.histogram`); **History** plots the solver's flow-rate and mean-pressure reports against the iteration or time; **Functions** saves your own fields as expressions over the run's fields with units checked (`p_total = p + 0.5 * U_mag^2`), kept with the project, and they report, plot and colour the model like any field (`results.function_save`, `_list`, `_remove`, `results.evaluate`).
- The Range row has **Fit**: the colour map is spread over the area-weighted range of what is on screen (`results.range`), so a slice whose core flow is nearly uniform no longer draws in one colour because the walls are at 0. The Guided card has contour **Lines** on the slice at the band edges, and `results.contour_lines` draws them on any surface through the API.
- Transient results: the Results card has a **Time** row when a run wrote more than one time — a slider over the written times, step back and on, Play (each frame shown once it has been read) and Loop. A transient run still keeps only its last two written times (`purgeWrite 2`), so playback has two frames until that changes.
- Results show the time-averaged and turbulence fields when a run wrote them: `UMean` (with its magnitude `UMean_mag`), `pMean`, `kMean`, `nutMean`, `TMean` on the thermal solver, and `k`, `epsilon`, `omega`, `nut`, each with its units. They are in the field list's "more" menu and every report, plot and function can use them; a run without them shows exactly what it did.
- A Guided card taller than the window scrolls in place instead of running off the bottom.
- Vector arrows are lifted off the dark end of their colour map, so the slow bulk of a flow no longer draws as black specks on the viewport.
- Guided mode now sets up the physics a real case needs, so nobody has to switch to Full mode for it. The Fluid card has Flow (Laminar, Turbulent k-ε, Turbulent k-ω SST) and Heat transfer (Off or On; On also picks the thermal solver), the Boundaries card takes an inlet temperature when heat transfer is on (beside the speed when you assign an inlet, and under each inlet in the list), and the Run card takes the number of cores beside Iterations. These are the Solve settings' own values, so the two modes agree.
- A left drag orbits from anywhere in the view by default (the "Orbit" mouse scheme, ADR-0021 amended). Before, a drag on the empty background drew a selection box, so a first-time user could not rotate the model and a stray box changed the faces picked in the Boundaries step, while the hint said "Drag to orbit". A click still selects; Shift-drag draws the box; the Lasso button now also works under this scheme; middle- or right-drag pans. CAD, Blender and Select / Orbit stay in the Mouse menu, and a scheme you saved is kept.
- From the mixing-elbow walkthrough (Fluent tutorial case, 2026-11-04): New project accepts a name with spaces ("mixing elbow" is saved as `mixing_elbow`); the Boundaries card describes each unassigned face ("Face 1 · flat · 39.2 cm²", `boundary.uncovered describe=true`) and names two boundaries of one kind ("Inlet · inlet_2"); with the energy equation on, an inlet's temperature shows beside its speed instead of under Advanced; the Mesh card names the step that is running (it said surfaceFeatures through a whole snappyHexMesh); the mesh steps' Boundary layers row shows the layer count instead of "off".
- snappyHexMesh's background grid has exactly the base cell size and is anchored at the part, so the part's bounding planes lie on cell faces: a symmetry plane is now meshed flat (the elbow's was bumpy by about 2 mm, which slowed the flow on it and stalled the residuals) and the meshed volume of the elbow is within 0.2 % of the CAD (was +2.5 %).
- A run the agent refuses at start is recorded as failed with the reason, instead of staying "Run · starting" with a Stop button; such a record left by an older version reads "interrupted" when the project opens. A run shows "Run · it N" as soon as its solver runs (it stayed "starting" for a whole serial solve).
- Streamlines and vectors fill the volume and are drawn correctly (ADR-0030 amendment 1). The Stream look starts its lines on every inlet (the host spreads them over the inlet faces and moves them into the fluid) and no longer turns the mid-plane slice on, whose cut clipped every line on its near side; the walls fade instead, and lines and arrows are depth-tested so they have a front and a back. The Vectors look samples the velocity on an even lattice through the fluid (`run.vectors`, the agent's `vector.sample`), with a Where choice to put the arrows back on a slice. Arrows on a slice are spread evenly over the whole cut (all its regions) instead of crowding into the fastest flow, and an arrow's length is proportional to its speed (it was its place in the min..max range, floored at 15 %). The Streamlines section in Full mode traces through the volume first too.
- The simulation tree's stage groups and their folders show what they hold (Geometry, Mesh, Physics, Solve, Results, Explore with the top bar's stage icons; Materials, Regions and Boundary conditions with their own) instead of the same folder icon on every row.
- A signature look built on flow. Each recent project and example card without a saved thumbnail draws its own streamlines, potential flow around its monogram, with the flow angle and lift taken from the project's path, so no two cards look alike; hovering a card makes its lines flow in the accent colour. While a run is going, Stop in the top bar is the run's live readout: the accent fills it as the run advances, a sparkline shows the worst residual falling, and the iteration count ticks. The rail between the steps in the top bar fills once a step is done. The viewport backdrop has a soft studio vignette and a fine grain under the model; the render and its exports are unchanged.
- A visual pass over the app (web and Windows window alike). Buttons are 8 px rounded rectangles with a faint fill, and only the primary action stays a pill. A row of choices in the guided cards (field, axis, range, bands, material) is now one segmented control. The step strip in the top bar stays on one line: the open step's hint moves to its tooltip, so the strip no longer changes size when you change step, and finished steps show a soft check instead of a solid green disc. The Settings dialog has a title bar, a sidebar and a footer separated by hairlines. Recent-project cards show their monogram on a raised tile and lift on hover. Command descriptions in the palette no longer show Markdown marks.
- Streamlines: a Rake seed (between the two points picked with the Line tool; off until they are picked) and a Style choice, Lines or Tubes (tubes have a width in the model, 0.4 % of its diagonal).
- Streamlines are traced through the solved case's 3-D volume by the run's host (`stream.trace`, `run.streamlines source=volume`, ADR-0030): lines leave the mid-plane and run the length of the model, colour by speed, and each says why it stopped. The Stream look falls back to the old trace on the slice when the host cannot trace. Seed generation (line, plane, sphere, patch) is in `stokes.post.seeds`. The surface tracer takes up to 20,000 steps and no longer ends a line after 2,000.
- The Mesh card's How fine is a slider with Coarse, Medium and Fine marked on it, and a box to type a cell size (millimetres, or with cm or m). The slider is a log scale from half as coarse as Coarse to twice as fine as Fine; a typed size that would give an absurd cell count is refused.
- In the Cupertino themes the flow strip no longer shows as a grey slab with a shadow on the top bar.
- The viewport asks for a redraw when the streamlines change (the lines were in the scene but the frame was not redrawn). Not yet confirmed in the Windows app.
- Double-click the title of the results legend to switch it to print size (larger text and bar), and again to go back.
- Double-click the top or bottom value of the results legend to type that end of the colour range; the range switches to Manual.
- An imported OpenFOAM case's files can be edited as text in the app: Edit text beside the file list opens the whole file. The text is checked by the same rules the agent applies when a case is staged, so code directives and unknown libraries are refused with the line; a saved text replaces the key edits of that file, can be reverted to the copy, and each save is one undo step (`case.file_read`, `case.file_write`, `case.file_revert`).
- Opening a project in a folder whose path is long (over 180 characters on Windows) shows a short warning, because deep case files can hit the 260-character limit. `project.new` and `project.open` return `path_warning`.
- Gravity and the operating pressure show in the solver settings only with the energy equation on.
- A batch of part meshes is read with eight threads, which brings the cold load of 4,500 parts inside its budget on Windows.
- The mass-flow inlet runs: it is written as `flowRateInletVelocity` with `massFlowRate` and `rhoInlet` (keywords from the OpenFOAM 14 `squareBend` tutorial), with zero-gradient pressure and the same temperature condition as a velocity inlet. It is refused with a turbulence model, which needs a speed at the inlet.
- Condition kinds the solver cannot write yet (mass-flow inlet, pressure inlet) are shown greyed out with the reason in the Assign menu, the value panel and a boundary's Condition list, and `setup.check` reports a boundary that holds one (`setup.kind_unsupported`) before you run. `boundary.kinds` takes an `engine` and says which kinds it supports.
- The opening screen now prioritises New/Open project and recent work, with examples and tutorials kept separate. It no longer mounts a hidden viewport. Empty projects and geometry imports never display the demo pipe as a fallback.
- Mesh and solver editors show one settings category at a time, with cross-category search and an optional overview. Solver selection is a compact dropdown; Solve Controls opens configuration separately from run monitoring.
- Mesh and solver settings now include search, expandable optional sections, beginner explanations and an essential-view shortcut. Rejected fields open automatically. The simulation tree includes navigation help and a visible app Settings entry.
- Imported cases can run the installed `setFields`, `setWaves`, `boxTurb`, `dsmcInitialise`, and `mdInitialise` utilities under the external profile, with bounded argument validation. The profile also accepts `subsetMesh -noFields` and `reconstructPar -noLagrangian` or `-newTimes`.
- An imported case keeps the files no solver reads (a tutorial's `validation/` plots, its README, helper scripts) in an `extras` area of its copy: shown by `case.files`, never linted as dictionaries and never staged. Before, such a shell script was linted as a dictionary and refused the whole case (found by the tutorial sweep).
- A new gate, `tools/check_no_foam_content.py`, fails when the OpenFOAM banner or a copied OpenFOAM dictionary is found under `stokes/`, `agent/`, `web/` or `native/`, so no tutorial content can ship by accident (ADR-0029 decision 2, T-318). It runs in CI beside the IP gate.

### Fixed
- Results: the slice no longer has holes where VTK would not cut a cell ("non-manifold triangulation ... cannot be contoured"). The agent finds the cells the cutter skipped, splits them into tetrahedra and cuts them again; any still not drawn are counted, and the Fields panel says "n cells not drawn in this slice" (`run.fields` `slice_skipped`). VTK warnings no longer reach the agent's stderr; errors still do.
- An event listener that threw ("Cannot read properties of undefined (reading 'length')" in the Windows walkthrough's log) no longer stops the other listeners getting the event, and it is logged with the event's name and the stack; any other uncaught error or rejection is logged with its stack too. The Optimise panel reads every `shape.*` reply and event through checked readers, so a missing array is an empty one.
- A drawn sketch now pulls to clean flat faces. A 60 × 20 mm rectangle pulled 25 mm came out of the implicit mesher with ridges, sawtooth edges, vertices up to 8.7 mm off the box at the coarse cell and 0.45 mm at the display cell, and thousands of feature-angle patches (21 to 66 shading groups instead of 6); it now meshes to the same six faces as the named rectangle, every vertex within 2e-5 mm of its plane, in a sixth of the triangles (4,382 instead of 54,328) and at about the named rectangle's time. The drawn profile's field took the square root of a squared distance that is zero on the boundary, so its gradient was 0/0 exactly where dual contouring samples it; it is now a union of convex pieces made of the edges' half-planes, and a drawn circle is the exact circle (ADR-0036, addendum of 2026-11-14).
- Linux engine attachment and multi-rank runs work from a sourced shell. `FOAM_INST_DIR` that names the parent of the installs is scanned, `which foamRun` names an install, and the caller's `LD_LIBRARY_PATH`/OpenMPI prefixes and `USER` survive the bashrc capture; before, `etc/bashrc` alone left every utility at exit 127 with `libmpi.so.40` missing, and OpenFOAM built a `~/OpenFOAM/-14` user prefix. OpenMPI 5 gets `--oversubscribe` for `cores > 1` (it counts physical cores, so 4 ranks on a 4-thread host were refused). Measured: a 54,183-cell elbow solved on 4 ranks and reconstructed in 103 s; see `docs/LINUX-READINESS.md`.
- A Linux desktop with no WebGL 2 (QtWebEngine blocklists Mesa llvmpipe) now says so in the viewport instead of leaving a black canvas: "3D view unavailable on this display", the driver's reason and what to check. Every panel, command and status line keeps working. Verified on X11 and Wayland with `--screenshot`. **`python -m stokes.app --software-webgl` (or `STOKES_SOFTWARE_WEBGL=1`) restores the 3D view on such a machine** by running WebGL on SwiftShader with software compositing; verified rendering the elbow on both X11 and Wayland. It is opt-in because it costs frames where a GPU works.
- The default residual target is now 1e-3 (it was 1e-4), for a new project's solver settings and for a run whose settings carry none. A solve stops when every field's initial residual falls below it, so default runs now stop earlier; the elbow's runs sit near 2e-3 after 500 iterations and were never reaching 1e-4. A project that already stores a target keeps it, and the Run settings still change it.
- The tetrahedral and hex-dominant meshers now flatten a planar symmetry plane as far as the cells allow. cfMesh left their points off the plane along the edge where a wall meets it, up to 1.2 mm with 5 mm cells on the elbow, and `improveSymmetryPlanes` inverted cells on both. A new agent step (`flatten`, `stokes_agent/flatten.py`, runs before `checkMesh`) moves each point onto the plane by as much of its move as its neighbouring cells allow, keeps every cell valid, rewrites only the points it moved, and never fails the mesh job; its report is in the step's log. Mesh jobs may take this one action and nothing wider (a patch name only). On the elbow tet mesh 72 of 76 points go fully onto the plane in 2 s, `checkMesh` still says "Mesh OK", and the mesh warning drops from 70 points up to 1.1 mm to 4 points up to 0.58 mm. The app's own realizable k-epsilon case on the tet mesh, which died at iteration 113 with a negative temperature (a runaway that starts in cells beside the plane), now runs its 500 iterations: peak speed 2.1 m/s, temperature 293 to 313 K, energy residual 1.7e-3 and slowly falling, as on the other meshes. A fixed 79.75 degree non-orthogonality at the outlet edge remains, and the Mesh card reports it (`docs/TASKLIST.md`).
- Large STEP imports are faster, and saved projects open cold in a fraction of the time. On the 4,500-solid, 52 MB pin grid (24-CPU host, unloaded) an import takes 41 s instead of 75 s, and a saved project of it opens cold in 1.5 s instead of 49.5 s. Both tessellation passes now run in helper processes that start before the file is read (`stokes/geometry/helpers.py`; `STOKES_GEOMETRY_HELPERS` sets how many, 0 turns them off), the per-part cache files are written on four threads (more made them slower), and the import writes the project's mesh pack so the first open reads one file instead of 4,500. A helper that fails hands its batch back to the worker, so an import never depends on one. The 26.5 s OCCT read is now the floor; see `docs/engineering/performance.md`.
- Meshes made by other meshers are kept and can be viewed (ADR-0034, amending ADR-0024's "latest only"). Generating keeps one result per mesher and replaces only that mesher's previous one. The Mesh card shows a "Mesh to use" picker when more than one finished mesh is kept. It chooses the mesh the viewport draws and the one Run solves on, and moves the Mesher setting with it. `mesh.use result=<id>` does the same from the API, and `mesh.list` marks the result in use. Going back to a mesher whose mesh is still current takes the kept mesh without meshing again. Before this, each Generate deleted the previous mesher's mesh, so only the last one could be seen.
- Autosave: unsaved changes are kept in a recovery copy beside the project file (`recovery.json`, never written over `project.json`). The copy is written once a minute while there are unsaved changes, through `project.autosave`. After a crash or a server restart, the next open shows "Unsaved changes from … were kept" with Restore (`project.recover`) and Discard (`project.discard_recovery`). Saving or closing without saving removes the copy. Before this, a restart before Ctrl+S lost the whole set-up. The design is recorded as an assumption, U3 in `docs/00-open-questions.md`.
- The Run button no longer sticks on "Starting… Working on the last request" after a run diverges. The diverged run's monitors were NaN, which the server wrote as bare `NaN` (not JSON), so the browser dropped every run list that held it. The server now sends non-finite numbers as `null`. A reply the browser cannot read now fails its request instead of leaving it waiting. "Starting…" now covers only the start request itself.
- The mesh and run progress lines now name the step that is running. The agent announced only the first step's start, so a step that had just ended stayed on the line until the next one ended. A parallel snappyHexMesh run read "decomposePar" from start to finish.
- A boundary's marker is now drawn on its faces. The centroid of a non-convex face lies off it, so the mixing elbow's L-shaped symmetry plane had its marker floating in the empty corner. `tag.anchor` now also returns `position`, the point on the faces nearest the centroid, which the viewport draws at. `centroid` is unchanged, since the run snapshot reads it.
- A project opened in a hidden or minimised window no longer shows a screen filled with colour, which looked like a camera inside the part. The boundary markers were sized for a 1-pixel-high canvas, 28 times the height of the view. They are now skipped while the canvas has no height and resized whenever the canvas is. A fit also stays a fit when the canvas or the free area beside the cards changes after it, until you move the camera. Before this the opening view stayed framed for the wrong area, and the elbow spilled off the bottom.
- A left drag now rotates the model under every mouse scheme: under CAD, Blender and Select/Orbit the left button was bound to nothing, so only the middle button turned the view. In the Results stage a left drag always orbits, and entering Results keeps a view you have already turned (it still frames the slice).
- A "vtkOutputWindow" window no longer pops up on the desktop when a run finishes: the agent now silences VTK's Windows message window before reading a case.

- Selecting synthetic outline pages such as Solve → Controls now opens the corresponding Details page instead of leaving the previous checklist on screen.
- On Windows, checking whether an agent process is alive no longer sends a console interrupt.
- Imported shared blockMesh dictionaries now bring along bounded local includes and lint their contents; a missing or unsafe include is refused during import.
- Imported tutorials can copy a bounded set of shared resources with a single filename wildcard; no shell is run.
- A tutorials `resources` folder that links outside the tutorials tree is refused.
- Imported recipe removals before the first step remove the intended staged path.
- Monitor files in FoamWin's Windows-encoded function-object folders can be listed and read.
- Indented multi-region solver time and execution lines now update run progress without combining residuals from different regions.
- Legacy DSMC and molecular-dynamics runs report time-step progress.
- The Start screen no longer logs "no project is open" in the Console on launch. Its Tutorials card header now shows the whole folder's case and ready counts while a filter is typed, and the out-of-date note about case import is gone. `tutorial.catalogue` returns the unfiltered counts as `totals`.
- The New project dialog no longer says "Enter a name." before anything is typed; the Start screen's dialog has the Browse… button the project menu's has; and the "will be created at" line breaks only after a folder separator and follows a chosen folder (`project.defaults` takes `folder`).

### Added

- 2D runs (ADR-0031). The Mesh settings and the Guided Mesh card have a 2D switch with Planar or Axisymmetric and a plane picker (XY, XZ, YZ); `mesh.configure` takes `two_d`, `plane`, `thickness` and `wedge_angle`. blockMesh meshes one cell across the plane with an `empty` `frontAndBack` patch, or, axisymmetric, a wedge (default 5°) about the plane's first axis with `wedge` front and back and a collapsed `empty` axis; snappyHexMesh meshes a slab part and `extrudeMesh` (now on the agent's allow-list) turns it into one cell with `empty` front and back. Those patches are the mesher's: their names are reserved, and every `0/` field writes `type empty;` or `type wedge;` on them whatever boundary names them. Solver settings are unchanged. In Results a 2D project is shown face-on in an orthographic view with rotation off. Checked on FoamWin: a planar channel (pressure drop 1.09 × plane Poiseuille at Re 50, with the entrance region) and a backward-facing step on snappyHexMesh both converge (`tools/e2e_two_d.py`).
- Picking faces a boundary already holds is warned before the assign: the context toolbar, the Assign menu, the value panel and the selection card name the boundary (decisions log G10: allowed while preparing, refused by the case compiler), and an assign that overlaps says so. The Conditions panel lists, per part, the faces no boundary holds ("box · 4 of 6 faces"), and a click picks exactly those. New read-only queries `boundary.overlap {members}` and `boundary.uncovered {part?}`.

- A run's own monitor tables, the `postProcessing/` files its function objects wrote (forces, probes, spectra), are listed by `run.monitors` and read as columns by `run.monitor`. The case card plots each column against time. The agent gains a read-only, bounded `job.outputs` listing (T-311).
- The CLI runs tutorials headless: `stokes tutorial list|open` and `stokes case import|settings|set|reset|diff|run|results` (T-316). For example `stokes case import demo.stokes --tutorial incompressibleFluid/cavity`, `stokes case set demo.stokes /cases/cavity system/controlDict endTime "1 [s]"`, `stokes case run demo.stokes /cases/cavity`, and `stokes case results demo.stokes --time 0.5`. In Git Bash, set `MSYS_NO_PATHCONV=1` so a node path such as `/cases/cavity` is not rewritten into a Windows path.
- An imported OpenFOAM case has its own card in Details: what it is and where it came from, its solver and recipe, the Allrun lines that are not run and why, a file-by-file settings editor (click a value, type, Enter; known physical keys take a unit; an edited value shows what it was and reverts in one click), Run case with its live state, and the written time the Results show. After a run the case's own mesh is drawn and coloured by any of its fields in the Results stage (T-313 to T-315). Checked in the browser on the install's cavity: edit `endTime`, run, and |U| on the lid and the cavity at 10 s.
- A tutorial opens from the Start screen in one click: each row of the Tutorials card opens that case in a new project of its own (`tutorial.open`), named after it and never over an earlier copy. The case appears in the tree under Solve > OpenFOAM cases, a row that only projects with imported cases show. A case the safety check refuses still opens its project and says which file and line (T-312).
- The results of an imported OpenFOAM case show every field the case wrote (`k`, `epsilon`, `nut`, `alpha.water`, ...), not just `U` and `p`, each in the unit its own file declares, OpenFOAM 14's named dimension sets included. `run.fields` lists every written time, and `run.time` shows a finished run's fields at any of them; planes and iso-surfaces follow the chosen time (T-310). Verified on the install's cavity: `U`, `p`, `k`, `epsilon` and `nut` at 0.25 s and at 10 s.
- `run.start case=<node>` runs an imported OpenFOAM case on the local install or a host: every file of its copy with the edits applied, and its recipe's steps, under the agent's new `external` job profile, which judges each file and step against the agent's own read of the install. Version 1 runs on one rank (decompose and reconstruct steps are left out and listed). The install's `incompressibleFluid/cavity` runs end to end on FoamWin with an `endTime` edit, and its residuals reach `run.residuals` (T-309).
- An imported OpenFOAM case's settings can be edited without touching its copy. `case.set` records an edit as one undo step: a typed token, or a quantity with its unit for known physical keys (`endTime`, `deltaT`, `nu`, `rho`), which is written in SI. `case.reset` drops edits. `case.settings` shows a file as it will be staged, `case.diff` shows every edit as a unified diff, `case.preview` lists or shows the staged files, and `case.boundary` reads the patch-by-field grid of the initial conditions. Unedited files stage byte for byte, and an edited file changes only in the edited values (writer `of14-external/1`, T-308).
- `case.import` copies an OpenFOAM 14 case, from a tutorial id or a folder, into the project as a read-only, content-addressed `foam_case` node under `/cases` (one undo step, journaled with its snapshot hash); every copied file must pass the external lint profile, and a refused case adds nothing. The run steps come from the case's Allrun through a restricted parser that never runs a shell and lists the lines it does not understand, or from the default `[blockMesh, application]`. `case.get`, `case.files` and `case.remove` read and remove imported cases (ADR-0029, T-306/T-307).
- The Results panel has an Iso-surface section: choose `T` or `p`, type a value in the field's unit and press Show iso; it shows `ready` with the triangle count, follows a `cutting` answer through `run.iso_ready`, and explains out-of-range, too-large and host-unavailable refusals. A ready surface is drawn in the viewport, coloured by its value on the results colour map, with the walls faded as for a slice; a new value replaces it, "Show in viewport" switches it off and on, Hide takes it out, and the viewport's top line reads `iso T = 300 K, N triangles` while it is shown.
- `run.iso_surface` cuts an iso-surface of `p` or `T` from a finished run, at a value given with its unit; `GET /api/results/iso/{run}?field=&value=` serves it to the viewport. Values outside the field's range and surfaces over two million triangles are refused.
- The energy equation can be enabled on the `of14.fluid` engine: steady, laminar, constant properties, with gravity and an operating pressure (ADR-0027). Verified natively on a mixing elbow to 300 iterations (temperature within the inlet range, outlet mean within 0.1 K of the mixing balance), with residuals not yet converged to 1e-4.
- The kOmegaSST turbulence model runs with the energy equation on the `of14.fluid` engine: inlets take intensity with a viscosity ratio or a length scale, walls use wall functions, and the energy wall uses the Jayatilleke function (ADR-0028). `solve.check` still refuses kOmegaSST without the energy equation. The native elbow run with kOmegaSST completes 300 iterations, but residuals stay above 1e-4 with 0, 3 or 5 wall layers (ADR-0028).

### Fixed

- **A `gpu.simple` run shows its progress.** gpuSimpleFoam ends each iteration with a `LoopTime` after `ClockTime`, which the agent's log reader did not accept, so a run reported iteration 0 and no residuals until it finished. It now reads those lines; a 600-iteration run on a city block counted all 600.
- snappyHexMesh's background box around a `part` domain is 5 % of the part's largest side (at least two base cells) instead of a flat 0.05 m, which around a 130 mm part at 1 mm meant 3.7 M background cells and minutes of refinement thrown away. **Every `part`-domain mesh basis changes**, so existing snappy results of such projects show as out of date and remesh once.
- Shape optimisation state (work under way, cancel requests, history, checks) is per session behind a lock instead of module globals keyed by node id, so two sessions on copies of one project no longer block or cancel each other; `shape.cancel` with `now` cancels through the mesh service and run store instead of a second `session.execute` from another thread; a finished run keeps only its best and last cycle folders; an unexpected failure is reported as `shape.internal`.

- The agent's dictionary lint refuses `#include "geometry./x"` and similar spellings with a trailing dot, space, other case or `:stream` on a reserved folder (`geometry`, `polyMesh`), which Windows opens as the reserved folder itself; it was accepted before. This is the only change to the current lint profile.
- The external lint profile decompresses a gzipped surface under `constant/geometry/` to the end and refuses it if it expands past the 8 MiB limit, instead of checking only its first 4 KiB, and accepts a quoted `"libs"` key with the same probed-library check as a bare `libs`.
- With nothing selected on the Results stage, the Details pane shows the step card with a hint to select a field, slice, residual or report, instead of the whole Results page. A selected row still shows only its own settings.
- `run.iso_surface` accepts a value only the interior of the volume reaches: the range is now each field's min and max over every cell, measured by the agent when it extracts the fields and reported by `run.fields` as `volume` (ADR-0026 amendment 2).

- Opening the Capping row under Mesh shows the capping card (Close openings, or the existing cap operation's page) instead of the Mesh panel.
- The pressure of an energy run is labelled `p` in Pa in the field list, the tree, the legend and the monitors table, not `p/rho`.
- A finished run in a reopened project shows its residual chart again: `run.residuals` reads the history back from the run's host (answering `loading` meanwhile) instead of reporting it unavailable.
- Energy runs (`of14.fluid`) with gravity not normal to the pressure outlet no longer blow up: the outlet holds the set pressure at its centroid and a hydrostatic profile across its faces (ADR-0027 step 6). Energy runs on two MPI ranks are verified.
- The simulation tree shows Capping under Mesh, after Global size; the row was built but the default tree never listed it.
- Residuals name the energy equation: OpenFOAM's `e` (or `h`) reads as "Energy (e)" in the residual legend and the final-residuals table.
- An agent iso-surface cut no longer fails on packing (the surface has no plane) or on its artifact name (`T` and `1e+05` were not valid names).
- Mesher selection uses a compact dropdown in shared Mesh/Properties settings, preserving unavailable choices with reasons and saved values.

- CAD opening/import and Fit to View centre the projected model in the available dock-free area, including visible region bodies. Late-mounted panels update the opening fit; repeated perspective and orthographic fits do not accumulate offsets.

- Saved layouts that put Mesh, Conditions, Solve, Results or Properties in the right dock while Details sits beside the tree now hide those duplicate editors on load. The migration keeps dock widths and unrelated panels; layouts without the tree-and-Details arrangement keep their chosen editor placement.
- Tree names yield space to fixed action and status columns in narrow panes; shared SVG and menu icon sizing is consistent across desktop and browser hosts.

- Solver and mesh settings share labelled, collapsible groups in their panels and Properties, with mesher and layer-mode applicability.
- Properties uses validated configure commands for canonical settings; both mesh and solver Execution groups expose editable core counts.
- Disabled boolean and box controls now respect job and connection locks. Guided mesh settings use buffered, unit-aware fields and refresh after model edits.
- Stage navigation opens the matching outline section while preserving nested folder choices.
- Geometry Check distinguishes pending, disconnected and failed requests, refreshes after edits, rejects stale replies and offers a direct retry.
- Virtual folders no longer announce an undefined status.
- A guided mesh task page no longer repeats the generic next-step message beneath it.
- Mesh task headings follow the selected page, and task queries stop when the model is idle.
- Made the Sizing page component import explicit so Windows resolves the form instead of its similarly named helper.
- snappyHexMesh works on native Windows: older FoamWin builds cannot read a feature-edge mesh through an absolute drive-letter case path, so the agent runs that utility from the job's parent with `-case <job id>` (the same case meshes when named relatively). The repaired engine recognises drive-absolute `fileName` paths (`D:/` and `D:\`) while preserving drive-relative `D:foo`; an absolute `-case` with relative feature names now meshes too. The workaround remains for runtimes without the repair, feature names stay relative to `constant/geometry`, and the recorded step arguments and every other utility are unchanged.

### Added

- Native Windows engine hosts and MPI execution (ADR-0025): FoamWin discovery through `STOKES_FOAMWIN_ENV`, kill-on-close Job Object supervision, and 1–256 core counts saved separately for meshing and solving.
- MPI case plans for snappyHexMesh and foamRun: decompose, run the requested process count and reconstruct normal mesh/result files. blockMesh remains serial.

- **The Quality page.** The Mesh stage's task 8 shows the verdict line, the three quality histograms
  with the project's limits drawn on them, and the statistics — including the seven cell types
  checkMesh reports. The distributions are computed on the host after the mesh finishes (the result
  is done first), so the page shows them pending, ready or failed without ever holding the mesh back.
- **The Boundary layers page.** Every wall's layer set-up in one place, a one-call "Add 3 layers on
  every wall", per-wall coverage after a mesh, and a y+ helper that turns a target y+ and the flow
  conditions into a first-layer height (`mesh.layer_height` reads the fluid region's material at its
  reference temperature). The page says layers are *requested* until a mesh measures them.
- **Mesh quality distributions on the host** (the backend). A bounded ASCII polyMesh reader and the
  install's own quality definitions as numpy: non-orthogonality, skewness (boundary faces included,
  as checkMesh reports it) and aspect ratio, validated against checkMesh's own logs on four fixtures
  to the printed digits. The checkMesh parser now reads the seven cell-type counts. The service
  fetches the distributions as a follow-up task, after the result is finished — never holding it.
- **The Surface page, and a sharp-edge setting.** The Mesh stage gains its Surface page: the staged
  surfaces with their size against the staging limit, and a `feature_angle` setting (default 30°) that
  decides which sharp edges the mesher keeps — reaching both the feature extraction and the curvature
  refinement, where 30° leaves the dictionaries byte-identical to before.
- **The Sizing page, and surface sizes that work.** `surface_size` is no longer a dead setting: it
  feeds the snappy surface refinement behind a body's own size and a per-boundary size (each empty =
  inherit). A Sizing page shows the level each size really achieves per body and per boundary, and an
  honest cell-count range before anything runs — calibrated on the pipe and the flanged-pipe STEP,
  and warning with advice when the estimate clears the cell limit.
- **The guided-meshing stepper.** The Mesh stage's Details pane always shows the nine meshing tasks
  and what is next — a one-line summary in the pane's header, the full list as the first block of its
  body, collapsible by preference — with the first three task pages working: the geometry check with
  its fixes, the per-body role choice (one call, one undo step for a multi-selection), and the
  boundaries page with "Keep as a wall". `Alt+↑/↓` moves between tasks.
- **Boundary layers in the snappy mesh.** The mesh settings gain the layer set-up (count, mode —
  final-ratio or first-height — expansion, minimum thickness, feature angle); a body and a wall can
  each override it (empty inherits, 0 turns layers off, n asks for n, walls only). After meshing, the
  result reports per wall how much of its wall got its layers, and a wall under 80 % coverage warns
  with the wall named. A project that never asks for layers gets exactly the dictionary it always got.
- **A start screen's backend (T-179).** `project.recent` lists recently opened projects with whether
  each still exists and has a thumbnail; `project.recent.remove` clears a row without touching the
  folder; `project.browse` lists folders under two roots (symlinks and hidden names skipped); and
  `project.preview.set` stores a validated `preview.png` beside the project.
  `GET /api/project/preview?path=…` serves it with an `ETag`, so a start screen redraws without
  re-fetching a picture that has not changed. Contract in `docs/engineering/project-schema.md`. The
  screen itself is the front end's.
- **Slices and section-plane contours.** Results can cut the model at any plane (an axis and a position, or the Section view's plane), with show/hide, |U| or p, banded fills and contour lines (5 to 20 levels) per slice. With the Section view on in Results, the cut face is painted with the chosen field. A finished mesh now opens its results and patch rows in the tree, and the Mesh panel offers Show mesh / With cells when the mesh isn't on screen.

- **The Settings dialog (T-178).** Project > Settings… (`Ctrl+Shift+,`) opens Appearance, Units, Mouse, Workspace and About. The mouse scheme and the default import unit are remembered per user, never in a project or a preset, and Reset workspace clears them. The Display settings popover gains "All settings…". Escape in a dialog opened over another now closes only the top one.

- **The viewport context menu (T-172, T-173).** Right-click in the viewport opens a menu for a body, a face, the pick or empty space (Isolate, Hide, Name, Assign, Material, Prepare, Related, Rename, Copy name and path, Delete, standard views, Display, Mouse, Grid). A right-drag still pans, and in Edge, Point, Paint and Measure mode the right-click leaves the selection alone. The menu is checked under real presses, keys and four theme families by `check_context_menu` in the interaction harness.

- **Menu primitive and context target (T-170, T-171).** Menus open at a point, close on an outside scroll, wheel or window blur, support nested lists, keep disabled rows reachable by arrow keys with their reason announced, and take focus on open. A pure context target and action context, plus `enabled(ctx)`, `label(ctx)` and `group` on the action table, prepare the viewport context menu; new actions: Show all hidden bodies, Select parts of the same file, Select every face of the body, Clear the pick.

- **A `preferences` workspace section, user-only (T-176).** The mouse scheme (`cad`, `paraview`,
  `blender`, `toggle`) and the default import unit (`mm`, `cm`, `m`, `in`, `ft`) now have a home in
  the user's workspace document. They are **never** in the project file and **never** in a preset:
  `workspace.set scope=project` refuses them with `workspace.user_only`, and applying a preset leaves
  the user's scheme alone.
- **`app.info` and `app.notices` (T-177).** `app.info` reports the version, the Python and platform
  it runs on, and where the workspace files live — without the machine name or the user name.
  `app.notices` returns the third-party notices, from the packaged wheel when there is one and from
  the repository otherwise, so About works in a shipped build.

- **Serving field results to the desktop and the browser (T-215, T-216).** A finished run now fetches
  its fields into `<project cache>/results/<run id>.stkfld`, remembers them on the run record, and
  serves them: `run.fields` reports the names and their ranges, `GET /api/results/field/{run}/{patch}`
  is one float32 array in its own codec, and `/api/results/slice/{run}` and `.../slice-edges/{run}`
  are the cut plane as the existing transport v2 and edge payloads. A reopened project serves them
  from the cache with no host; a fetch that fails leaves the run `done` and says so in `error` rather
  than failing it. Contract: `docs/engineering/run-schema.md`.

- **The Solve panel, Run and Stop, and live residuals (T-217).** The top bar's and the ribbon's Run start a
  run (`run.start`) and become Stop while it goes; when the case is not ready Run is disabled and says why in
  the server's words (`solve.check`). A Solve tab beside Mesh holds the state and progress, a log-axis residual
  chart with a legend and the convergence target, the result, the job log and the solver settings
  (`solve.configure`, one undo step per edit). The Residuals tab draws the run's own residuals; the Log tab has
  an Events | Job choice; the drawer strip shows Mesh and Run readouts. `done_unconverged` reads "finished, not
  converged", `interrupted` is never a spinner. Names and shapes of the commands and events are one module,
  `web/src/panels/runApi.ts`. `tools/fake_run.js` plays the server half for the harness and for captures.

- **The mesh in the viewport (ADR-0024, T-211).** In the Mesh stage the boundary patches of the mesh are
  drawn in a matte `mesh` look and the geometry steps aside (a view filter: no part parameter changes).
  Display has **Mesh surface** and **Mesh with cells** (the cell edges, in the feature-edge colour).
  `SceneManager.setSourceVertexTint` gives a source a colour per vertex that survives a re-set source,
  the hook for fields on patches. `tools/mesh_demo_project.py` makes a project with a synthetic finished
  mesh, so the look can be captured without OpenFOAM.

- **The agent job supervisor and wire (ADR-0024, T-144a, T-202b).** `agent/stokes_agent/jobs.py` runs each
  step as the leader of its own process group, so cancel stops the whole group, and streams `log.lines`
  events and parser events such as `monitor.residual`. Each step's flags are checked against a per-utility
  allow-list (`flags.py`); `agent/stokes_agent/lint.py` refuses dictionary code such as `#codeStream` and
  `#calc`, and includes that escape the case.

- **The local runner and the host probe (ADR-0005, T-144c).** `stokes/run/local.py` gives a blocking
  `LocalRunner` that hosts the agent in-process. `host.probe` (`stokes/api/commands/host.py`) runs
  `probe_host` (`agent/stokes_agent/probe.py`); `refresh` probes again instead of reusing the stored result.

- **The OpenFOAM 14 case writer and dictionary printer (ADR-0008).** `stokes/compile/foam.py` prints
  OpenFOAM dictionaries from typed values (words, quoted strings, tuples, lists, dimensioned values,
  includes). `stokes/compile/of14/` holds the Foundation 14 writers, with `boundaries.py` for boundary entries.

- **The blockMesh driver and mesh commands (ADR-0024, T-145a, T-145b, T-146).** `stokes/mesh/drivers/blockmesh.py`
  builds the case and runs `blockMesh` and `checkMesh`. `stokes/api/commands/mesh.py` adds `mesh.meshers`,
  `mesh.configure`, `mesh.generate`, `mesh.cancel`, `mesh.status` and `mesh.log`. `agent/stokes_agent/parsers/checkmesh.py`
  reads the quality numbers, and `stokes/mesh/service.py` marks a result stale when its inputs change.

- **The Section view (T-065b).** `web/src/viewport/sectionCaps.ts` fills each cut in its body's colour.
  `web/src/app/SectionPopover.tsx` adds Invert, which keeps the other half, and a drag handle that moves the
  cut. `web/src/viewport/sectionPick.ts` makes picks land on the kept side of the cut.

- **Edge and vertex topology picking (ADR-0022 §15).** `web/src/viewport/topology.ts` decodes the topology
  data, and `topologypick.ts` keeps a stable candidate order so Alt + wheel cycles through occluded picks.
  Double-clicking an edge selects its whole loop (`web/src/viewport/wire.ts`); Ctrl-double-click removes it.
  A face pick does not yet expand to its bounding edges in Edge mode: the record carries each edge's faces, but the inverse conversion is not built.

- **checkMesh quality on the mesh result (T-146, T-208).** Every mesh job now runs `checkMesh` after
  `blockMesh`; the agent parses its log and the result carries the numbers, with `ok` = OpenFOAM's
  verdict **and** the project's thresholds, and a `warning` status when a real mesh misses the bar.
  Contract: `docs/engineering/mesh-schema.md` §Mesh quality.

- **`mesh.generate`, `mesh.cancel`, `mesh.status`, `mesh.log` (T-145b, T-207).** The command
  that meshes: it builds the case, sends it to a host as a job and keeps one result node. A result is
  not an undo step; a change makes it **stale** rather than re-meshing; a host without OpenFOAM is
  **`skipped`**, so a journal replays anywhere. `tools/mesh_slice.py` builds and meshes the duct
  from scratch. Contract: `docs/engineering/mesh-schema.md` §Generating a mesh.

- **The blockMesh driver (T-145a, T-206).** A box snapshot, the tag-to-side mapping, the
  `blockMeshDict`/`controlDict` writer and the mesh basis. The duct (0.5 x 0.02 x 0.02 m at
  2 mm) meshes to 25,000 cells and passes `checkMesh`. Contract:
  `docs/engineering/mesh-schema.md` §blockMesh.

- **Mesh hosts: `local`, and `host.list` / `host.probe` (ADR-0005, T-144c).** The agent runs
  in-process on Linux, behind a blocking `LocalRunner`; the registry remembers what a host reported so
  asking twice does not source the OpenFOAM environment twice. `SIGTERM` now runs the shutdown path, so
  a killed server does not leave a solver behind. Contract:
  `docs/engineering/mesh-schema.md` §Hosts.

- **The mesh model and its first commands (ADR-0024 draft, T-143).** `mesh_settings`,
  `mesh_result` and `mesh_patch` node types, the four-mesher catalogue, and `mesh.meshers`,
  `mesh.configure` and `mesh.list`. Sizes are quantities in metres, never snappy "levels".
  Contract: `docs/engineering/mesh-schema.md`.

- **The Ubuntu (Yaru) theme family: `ubuntu`, `ubuntu-dark` and `ubuntu-auto`.** Light and dark
  use the exact Yaru palette read from the installed gresources (`#fafafa`/`#2c2c2c` surfaces,
  `#e95420` orange accent, `#109b26`/`#f99b11`/`#c7162b` status), Ubuntu Sans and Ubuntu Sans Mono
  lead the font stacks, and the family follows the Ubuntu desktop's radii and flat buttons. The
  Style picker now offers Stokes, Cupertino and Ubuntu; the workspace, `--theme` and `?theme=`
  accept the new names. On Linux the Ubuntu family is preferred when no theme has ever been chosen,
  so a fresh window matches the desktop; a theme the user did choose still wins.

### Fixed

- **The packed mesh cache could serve an old mesh for good after its source file changed (T-101
  review).** An entry was stamped with the source file as it stood when the pack was written, so
  bytes made from an older file were vouched for as fresh; reopen after editing a STEP file and the
  old mesh came back, again and again. An entry now carries the stamp its own bytes were made from,
  the same verdict the per-part file gives. A part with no source (an operation's output) is covered
  by dropping the pack when such a part is rewritten. The pack layout is version 2: a version-1 pack
  reads as absent and is written again from the per-part files, so no project needs a migration.
- **Opening a project rewrote its whole pack and read every part file every time.** The pack is now
  written only when it lacks a part, and a per-part file is opened only for a part neither memory nor
  the old pack holds. The "11x" in `docs/engineering/performance.md` is the cache read alone, and the
  doc now says so.
- **A reader could keep a save from replacing the pack on Windows**, and a rewrite by another process
  was never noticed. The reader now stays away while the pack is replaced, and the store refreshes the
  header once per restore.
- **Every content change cost one full id-pass render (T-103).** The box-select programs are now
  compiled once per GL context and batch mode, not after every change.
- **On Linux the desktop shell filed the window under the interpreter, not under Stokes.** The
  Wayland `app_id` the compositor receives was measured as `"python3"`, so a dock or taskbar had
  nothing to match `Stokes.desktop` against and showed a generic entry. `stokes.app.icon` now sets
  the desktop file name at start-up (`set_desktop_file_name`, called beside the Windows taskbar
  identity before the first window exists); the compositor receives `Stokes`. The `.desktop` file
  itself is M8 packaging and is unchanged.
- `tests/test_geometry_pack.py`: the pack had no test; it now has 18 (round trip, damaged packs,
  stale source, rewrite invalidation, the held-handle replace, refresh, and the store's rebuild).
- **Measure can only measure between arbitrary picked points (T-113).** B-rep edge and vertex
  topology is now read from the shape: `stokes/geometry/topology_brep.py` enumerates edges and
  vertices in `TopExp.MapShapes` order (ADR-0022 §15.1), samples each edge as a bounded polyline and
  records its true B-rep length, centre, endpoints, tangent and curve type, plus each vertex's degree
  and incident edges, all in metres. A mesh-only part is refused with a message rather than given
  invented ids, and a versioned bounded codec (`topology_transport.py`) carries the record to the
  lazy endpoint. Measuring Face/Edge/Vertex itself still needs that endpoint and the pick paths
  (T-057+); this is the data they read, so T-113 remains open.
- **No part could report its B-rep edges and vertices, and none could be re-matched (T-055).** The
  worker now answers a `topology` job for one part — loaded through the shape provider, so a source
  file and an operation output both work — writes a versioned `<part>.topology` record whose sidecar
  is the commit, and the client reads it back as one header plus one float32 frame.
  `stokes/geometry/topology_fingerprints.py` adds per-edge (true B-rep length, centre, endpoints,
  tangent, curve type) and per-vertex (position, degree, incident edge lengths) fingerprints with
  the face matcher's one-to-one, ambiguity-aware matching, so two identical holes stay unmatched
  rather than being guessed between. The `tag` member schema is unchanged: typed edge/vertex
  members are T-056.
- **The set-up had no flat view of its own (T-048).** A **Conditions** panel lists each region with
  its boundaries beneath (proxy swatch, name, kind label, primary value in display units and a
  derived status dot — the same derivation the tree uses, from ADR-0022 D2.10), then the unassigned
  face count and the `setup.check` findings with a Fix button. It is registered through the workspace
  registry's plug-in route and placed as a default tab beside Properties in the right slot, in every
  shipped preset.
- **Setting up a flow by hand meant several operations and conditions in sequence (T-050).** The
  Prepare menu now leads with **External flow…** and **Internal flow…**: External flow opens the
  enclosure with a velocity field and an "Add default conditions" switch, and Internal flow runs the
  extraction and then takes the inlet and outlet caps in an Openings step — both then call
  `setup.defaults` in one undo step. They reuse the existing operation card, so there is no separate
  wizard.
- **Bodies could not be given a material (T-045).** The context toolbar gained **Material ▾**: the
  project's materials in a fluid and a solid section, the five most recent names (a per-browser
  convenience), and **Browse library…**, which searches `material.library_search` with provider chips
  and adds a record. An existing material is one `region.assign` (one undo step); adding from the
  library is two, and its toast says so.
- **There was no way to find the other faces like the ones picked (T-051).** The context toolbar
  gained **Related ▾** with the six relations the server supports (same area, coplanar, parallel,
  coaxial, tangent, same colour). A click adds the matches to the pick and a Shift-click replaces it,
  per ADR-0022 §6.4, and the result is reported as "4 faces on 2 parts". The angle relations' tolerance
  is labelled in radians because that is what the server takes, despite the ADR describing them in
  degrees. The hover preview is not wired yet.
- **A boundary had no marker in the viewport (T-046).** Each boundary now draws one glyph at the
  anchor `tag.anchor` reports — an instanced mesh per shape on its own render layer, so the outline,
  picking, shadow and batching never see it — pointing **inward for an inlet and outward for an
  outlet** and keeping a constant 28 px on screen as the camera moves. The catalogue's own `glyph`
  governs the shape, including its literal `"none"` (which the `wall` kind uses) for a kind that
  draws nothing. Hover, click-to-select and the `view.glyphs` toggle are not wired yet.
- **The tree showed `region` and `boundary` nodes as anonymous groups (T-047).** They now have
  proper rows: a region or boundary takes the **swatch and eye of the tag it references** (so the same
  tag cannot show two colours), a boundary shows its kind label and its primary value in the project's
  display units, and a plain group from before typed boundaries is marked as one rather than hidden.
  Each row's status dot is **derived** per ADR-0022 D2.10 — `failed` for a missing tag or invalid
  kind, `stale` for ids referring to an earlier B-rep, `warning` for a check finding — never stored.
- **The docs described the pre-ADR-0022 boundary model (T-052).** The UI design contract, the OpenFOAM
  integration note, the geometry schema and `web/DESIGN.md` now describe what exists: one `boundary`
  type with a condition `kind` (the boundary table gained the missing `pressure_inlet` and is marked
  as the intended M3 mapping, not a built compiler), tags that carry edges and vertices as well as
  faces with one shared basis and the differing numbering, the lazy topology endpoint, the four pick
  modes and element-aware Measure, the value panel and the set-up status readout.
- **Assigning a condition had no panel: the kind menu opened a small dialog (T-044).** Choosing a
  kind now opens the value panel of ADR-0022 §7.1 — a 360 px card listing the condition kinds by
  family with a colour dot each (an unavailable kind is disabled and names the milestone that brings
  it), with the boundary's defaulted unique name, the target line, and the kind's `when`-filtered
  parameters in the same `SchemaFields` the Properties panel and operation card use. Enter assigns
  (`boundary.assign`, one undo step), Esc cancels, and a refused value keeps the server's message
  under the field.
- **Measure could not target an edge or a vertex, and the set-up state was invisible (T-113,
  T-049).** The measure tool now takes a B-rep edge or vertex under the pointer (a vertex wins over
  an edge at a corner) and falls back to the face plane and then the surface point, so a mesh-only
  part still measures as before. The output drawer's strip shows the set-up readiness — a dot in the
  state's colour and one line such as "Set-up · needs an outlet · 12 faces unassigned" — from a
  debounced `setup.check`, which the front end had never called; clicking it lists the findings.
- **Edges and vertices could not be picked or seen (T-058, T-060).** The viewport now resolves a
  click in Edge or Point mode in screen space over the part's topology record, draws the hovered and
  picked edges and vertices as one accent line object and one marker object per set (batched across
  parts, rebuilt only when the pick changes, so body/face mode and the orbit path do no extra work),
  and offers all four pick modes in the mode pull-up. A click in Edge mode picks nothing rather than
  the face behind it, and an edge pick can no longer be assigned as a whole-body region — which it
  could have been, silently, before this change.
- **A tag could hold edges and vertices but nothing consumed them, and no part could report its
  topology (T-059, T-058 groundwork).** `OpContext` resolves a tag's `edges`/`vertices` to real B-rep
  topology, and the `cap` operation gained a `loop` tag parameter: capping a named opening closes
  just that one rather than every opening, and refuses with a message when the tag's edges lie on no
  closed loop. The client gained the topology record decoder, `fetchTopology` (404 meaning "this part
  has no B-rep"), and the lazy fetch lifecycle of ADR-0022 §15.2 — fetched only while Edge or Point
  mode is on, at most three parts at a time, the hovered part first, released on leaving. The edge and
  vertex *hover and selection overlays* are the remaining part of T-058.
- **Measure could only report a distance between two clicked surface points (T-113).** It now
  measures between *elements*: a B-rep face, edge or vertex. Two parallel faces report their normal
  gap (which a point-to-point measure cannot express), two non-parallel faces report that they meet,
  and edges and vertices use a clamped closest-approach. Face measurement is wired into the measure
  click today; picking an edge or a vertex still needs T-058's screen-space topology pick, so a
  click on one still measures its surface point rather than inventing a target the user did not pick.
- **The pick could only hold bodies and faces (T-057).** `PickMode` gained `edge` and `point`, and
  the live pick holds edge and vertex ids per part beside faces (ADR-0022 §15.4). `convertPick`
  follows the ADR's conversion ladder and refuses to invent a conversion it cannot compute. A new
  pure module (`web/src/viewport/topologypick.ts`) adds the screen-space edge/vertex hit tests of
  §15.3 — a device-pixel tolerance, nearest-first ordering with depth and stable-id tie-breaks, and
  the Alt + wheel cycle — with 28 tests. The scene wiring and the topology fetch lifecycle are T-058.
- **A tag could not hold edge or vertex members (T-056).** `tag` members now carry optional
  `edges` and `vertices` B-rep id ranges beside `faces`, sharing the member's one `basis`
  (ADR-0022 §15.1). The change is additive: pre-existing member text parses to exactly the same
  members it did before, a face-only tag's stored JSON is byte-for-byte unchanged, and every
  face-only reader is unaffected. `faces` is still required in stored text (an edge-only member
  writes `[]`), a basis may accompany any explicit id set but not a wholly whole member, and
  `difference` refuses to complement an edge or vertex set whose count it does not have rather than
  guessing. Re-matching a tag across a re-import drops edge/vertex ids and reports how many, because
  their fingerprints are not archived yet.
- **`GET /api/geometry/topology/{node_id}`** serves one part's edges and vertices through the
  versioned topology codec, cache-first and generated in the worker otherwise (ADR-0022 §15.2). The
  route is registered before the `/api/geometry/{name}` catch-all; a part with no B-rep (a
  mesh-only import, or a derived part whose operation has not run) is a 404 so the client shows
  "no edges" rather than inventing them.

### Changed

- **A reopened project loads its meshes from one file instead of 4,500 (T-101).** The T-096 profile
  put 84 % of a cold request in the per-file `open()`, and left the cause open: an antivirus filter
  driver would have made it deployment guidance rather than a code change. It is not — the cost is
  charged at `CreateFile` and our code chose to pay it 4,500 times. On this machine the measurement
  is unambiguous: **Defender's real-time protection was off during every run**, a metadata-only
  `stat()` costs 72 % of a full read, a directory scan that opens no file is 12× cheaper, and
  opening one file and slicing it costs 4.2 µs a part against 630 µs an open. Each project now keeps
  `cache/geometry/meshes.bin`, one pack laid out like the `adjacency.bin` archive already beside it,
  and reading a part is one `seek`+`read` on a handle the project holds open. **`read_cache` over all
  4,500 parts falls 5,732 → 465 ms (11.5×; 15.9× in a busier session), and the real server's cold
  transfer 3,558 → 2,248 ms.** The pack is additive: every part is still written as `<id>.mesh`, an
  existing project opens unchanged and gains a pack the first time it is activated, the pack is
  preferred and the per-part file answers on a miss, and a truncated, version-mismatched or
  out-of-bounds pack reads as absent rather than as valid. Design and numbers in
  `docs/engineering/performance.md`.

### Fixed

- **A reopened project read every mesh cache file twice (T-096).** When the first client connects,
  the server activates the geometry store, which starts a background `restore` pass that walks every
  part and loads its cached mesh — while the viewport's own batch requests are doing the same reads
  for the same parts. On the 4,500-solid benchmark a single page load made **5,620 to 5,710 cache
  reads for 4,500 parts**: about 1,150 of them were the same file opened twice, and the two threads
  held their first and last read over the identical window, so neither was warming anything for the
  other. `_load_cache` now claims a part under the store lock and a second caller waits for the
  reader instead of reopening the file: **4,500 reads, 0 duplicates**, and the restore pass stops
  contending after about 5.5 s instead of running the whole load. Measured with
  `tools/bench_read_timeline.py`; the wall-clock effect is below this machine's noise floor, and the
  profile behind it (84 % of the cold request is one `open()` per part) is in
  `docs/engineering/performance.md`.

### Added

- **Tooling: where the cold 4,500-part geometry load spends its time (T-096).**
  `tools/bench_batch_server.py` profiles `/api/geometry/batch` per request from inside the server
  process (route wall clock, store, cache read, decode, index lookup, with the requests in flight
  varied); `tools/bench_cache_read.py` separates the file read from the decode and compares one
  handle against 4,500; `tools/bench_read_timeline.py` timestamps every cache read by thread during a
  real page load; `tools/bench_single_cache.py` measures what a single-handle cache would save
  (3.9 s → 0.9 s cold) without changing any stored format.

- **Measure: point-to-point distance in the viewport (T-098).** `view.measure` (`M`, and the Modes
  island's Measure button, which now shows its active state) turns the tool on, and each click that
  meets a face records the surface point under the pointer: two of them give the distance between
  them. The measurement is drawn in world space — a line with a marker at each end, in the accent
  colour — so orbiting and zooming leave it exactly where it was measured, and the figure
  (`30 mm`, `2 m`, `1.5 km`: the scale bar's own unit ladder and formatter) floats at the projected
  midpoint, kept inside the viewport and clear of the top strip the scale bar and the import line
  share. A third click starts a new measurement at the point it picked, so two unrelated distances
  are never chained through a point nobody clicked; `Esc` leaves the mode and takes the measurement
  with it. View state only: no API command, no journal record, nothing to undo.

- **The 4,500-part project opens about twice as fast (T-096).** The viewport asked the server for
  meshes two batches at a time while it applied the replies, so it spent most of the load with either
  the server or the page idle. Four batches are now in flight, which is what the transfer bench
  measures with. On the 4,500-solid benchmark the window from the tree arriving to the last mesh
  drawn went from **23.5 s and 18.4 s** to **11.1 s and 12.8 s**; the server does the same total work,
  the replies simply overlap. Measured with the loader's own marks (`window.__stokesLoad`), and the
  correction that made it visible is in `docs/engineering/performance.md`: this time was previously
  recorded as 14 s of *browser* apply, which the instrumentation showed was really the page waiting on
  the server.

- **Default conditions for the two flow templates (T-039).** `setup.defaults` turns a prepared
  body — an enclosure output or an extracted fluid — into a ready set-up in ONE undo step: the tag
  names the operation gave it become the conditions (`inlet` a velocity inlet, `outlet` a pressure
  outlet, `far_field` a slip wall, `symmetry`/`ground`/`walls` their own, the extraction's other
  `caps` no-slip walls), the picked inlet and outlet faces become tags, every face no tag holds
  joins a `walls` wall, and the body's region takes its material or a built-in `air`/`water` made
  for it. `stokes setup defaults <project> <target> external --velocity '2 [m/s]'` is the same
  command from the CLI; the result names the boundaries with their tags, how many faces became
  walls, what was already there and what to know.

- **A scale crosshair at the top of the viewport (T-097).** The viewport had no scale at all, so a
  20 mm part and a 20 m one looked the same until you opened the tree and read the bounds — a bad
  gap in a CFD tool, where the model's size is the first thing to check. A vertical centre line with
  an arm either side and a tick at each outer end now sits at the **middle of the top edge**, with
  the length under it (`10 mm`, `2 m`, `1.5 km`). The arms together span what that length genuinely
  measures on screen, so the drawing IS the length rather than decoration beside a number, and the
  length is a round value from the 1-2-5 series. It is measured at the orbit target and says so on
  hover, because a perspective view has no single scale; under the orthographic camera it is exact
  everywhere. Its unit ladder is mm / m / km / µm with no centimetre, so a millimetre model is not
  silently converted. The top centre is used deliberately: the four corners belong to the islands
  and their offsets move as panels open and collapse, so a corner scale gets covered on a narrow
  window.
- **The 4,500-part viewport benchmark, and what it measured (T-089).** `tools/bench_scene.py build`
  tessellates `pin_grid(50, 45)` into a project with its mesh cache, so the benchmark needs no STEP
  file, and `measure` serves it, drives headless Chrome over the DevTools protocol and prints the
  orbit, box, lasso, hover and click figures — naming the WebGL renderer in every run, because a
  SwiftShader line is a regression baseline and never the budget. Run on the owner's Intel Iris Xe
  (the real GPU, not software): still frame p50 **12.76 ms** (30 fps budget met, 60 fps discrete-GPU
  budget not), face box 33 ms and both lassos 0.2 ms — and a **wide body box 588 to 1,262 ms against
  the 50 ms budget**, scaling with the number of bodies picked rather than the box area, which is
  recorded in `docs/engineering/performance.md` as the one M1 budget this fails. The click
  comparison landed the same way: the id buffer is 307.6 ms at p95 against the raycaster's 77.0 ms,
  so `idPickEnabled` stays off by default.
- **Selectable mouse schemes, so the view can always be rotated (ADR-0021 3.4, amended).** The
  bindings shipped as three.js's web defaults and a left drag on empty space drew the selection
  band, so the only way to orbit was to press on a part: a user reported "the left click only
  allows drag and selection now, there's no way to rotate the view". Rotation is now a choice, in
  the Modes island's **Mouse** menu, and every scheme rotates from anywhere in the viewport:
  **CAD** (default) rotates on the middle button and pans on the right, leaving the left for
  selecting and the band, as FreeCAD and SolidWorks have it; **ParaView** rotates on the left and
  moves the band to Shift; **Blender** rotates on the middle and pans on Shift+middle;
  **Select / Orbit** keeps the middle rotating and adds a switch for the left drag. The band keeps
  its meanings — plain replaces, Shift adds, Ctrl removes — Alt or the Lasso toggle still draws the
  lasso, and `Shift N` walks the schemes.
- **A capture setup hook (`--setup PATH`, T-088).** `python -m stokes.app --screenshot shot.png
  --setup script.js` runs that JavaScript in the page once it has loaded, before the shutter. The
  host could never drive the interface — the bridge goes from the page to the host and never back —
  so every review screenshot so far showed only the opening state: no open menu, no card, no
  progress line, no selection. The run adds `?drive=1`, which is what exposes the stores
  (`window.__stokes`) for that load only; the app is otherwise unchanged. Examples live in
  `.mailbox/shots/` (`prepare.js` opens an operation card; `pick-and-run.js` runs one for real).
- The M1 test set and its gate (ADR-0020 decision 9; T-034): `tests/m1_fixtures.py` builds ten
  synthetic STEP files — an assembly of 24 named solids, a filleted bracket with mounting holes, a
  hole grid, a body with one internal void and one with two, a thin-walled part and a box each with
  a 0.01 mm sliver step, an open surface model, an open pipe tee, and a housing of fused bodies —
  plus the open surface again as IGES, each written with OCP into `tmp_path` at test time, so no
  binary and no third-party licence enters the repository (CLAUDE.md §6 and §8). `tests/test_m1_gate.py`
  (marked `slow`) takes every file through `geometry.import` → `geometry.check` → one repair where
  the file needs it (`cap`, `slivers` or `sew`) → `enclosure` or `extract_fluid` → a tag over the
  fluid domain → `geometry.export_stl`, then replays the session's journal into a fresh project
  through the real `stokes replay` CLI path and compares the two STL files byte for byte; the
  per-file wall-clock goes to `tests/perf/results.jsonl` as a measurement, with no budget
  (`tests/perf/test_setup_check_perf.py`'s format). Measured 2026-10-05: 8.9 s to 24.0 s per file
  headless, 280 s for all eleven runs and their replays, every replay byte-identical. The owner's
  interactive five-minute run from `python -m stokes.app` remains outstanding.
- Operation cards, the Prepare menu and seed picking (ADR-0021 decisions 7 and 8, ADR-0022 7.3;
  T-029): **Prepare ▾** on the context toolbar (shown when the pick holds something) and on the
  Geometry task strip opens the geometry operations — Enclosure…, Extract fluid…, Boolean ▸ (Fuse,
  Cut, Common) and Repair ▾ (Heal, Sew, Close openings, Unify faces, Drop slivers, Remove faces,
  Fix orientation, Make solid) — as a data list whose entries are disabled with a reason when the
  pick does not fit or the type is not built yet. An entry opens the operation card, a floating
  glass card at the right of the viewport: its title is the type's label, its form is the node
  schema through `SchemaFields` (quantities in the display unit, enums as selects, switches, `json`
  members as "n faces of m bodies"), and its inputs and faces come from the pick it opened with.
  Run calls `operation.create`; the card then shows the run's progress text and a Cancel that
  calls `operation.cancel`, `geometry.op_done` closes it and selects the first output, and
  `geometry.op_failed` shows the message in its red error line (a cancel, `geometry.cancelled`,
  says itself in the quiet line: the user asked for it). The viewport's progress line shows
  an operation under way as well as an import, an operation node with status `stale` offers Run in
  its row menu, and the extract-fluid card's `seed` field has a **Pick in view** button: a one-shot
  point pick (crosshair, Esc cancels) that writes the point 1 % of the part's bounding-box diagonal
  inside the face. `selection.clear` (Esc) leaves the point pick first, then the card, then the
  pick. The four actions `prepare.enclosure`, `prepare.extractFluid`, `prepare.boolean` and
  `prepare.repair` are registered with no default chords.
- Mesh-only import (ADR-0021 decisions 1.2 and 1.3; T-017): `geometry.import` reads STL (binary
  and ASCII, one body per `solid <name>` block), OBJ (`v`/`f`, `o`/`g` bodies, fan-triangulated
  faces, negative indices, other keywords ignored) and 3MF (`3D/3dmodel.model` or the path
  `_rels/.rels` names, `<build>` items, components resolved to depth 8 with their 3x4 transforms,
  the model's `unit`). Such a part has `family: "mesh"` and no B-rep: its faces are the regions of
  the triangulation between feature edges (`meshfile.split_faces`, 30°), so a box gives six and a
  fine cylinder three. `units` stays the import's for STL and OBJ (default mm) and comes from the
  file for 3MF, which refuses the parameter. Untrusted input is bounded: a binary STL's record
  count must match its size, a 3MF member may hold no more than 512 MB uncompressed and 2 GB in
  total and its XML may not declare a DTD, and a NaN or infinite coordinate is refused. B-rep-only
  commands refuse a mesh-only part with `geometry.mesh_only`: the operations (`operation.create`)
  and `geometry.export_step`; `geometry.check` reports `brep: {checked: false, reason: "mesh-only
  part"}` and still checks the tessellation. `geometry.export_stl`, tags and the viewport work as
  on any part.
- Geometry operations, the framework (ADR-0021 decision 8; T-024): `operation.create(type,
  inputs, params, auto_run, wait)` adds an operation node under `/geometry/operations` as one undo
  step that also hides the parts it reads, and runs it in a worker; its outputs are derived parts
  (`derived`, `basis`, `units: mm`) with meshes, added as the run reports them. `primitive` (box,
  cylinder, sphere) and `boolean` (fuse, cut, common, with `fuzzy` and `simplify`) are built in
  this entry; the other ten types are declared here with their parameters and arrive with T-025 to
  T-028 (all twelve are built now — see those entries). Tags follow
  OCCT's history onto the outputs, and the faces they cannot follow are listed in the run's report.
  Changing a parameter, or re-importing an input, makes the operation stale and runs it again
  300 ms after the last change (`auto_run`); undo and redo give the same ids and tags; a journal
  replays it, waiting for each run. Also `operation.run`, `operation.cancel`, `operation.delete`
  (with or without the outputs), `operation.list`, `operation.info` and `operation.types` (the
  cards' schemas); events `geometry.op_progress`, `geometry.op_done` and `geometry.op_failed`;
  errors `geometry.op_invalid`, `geometry.mesh_only`, `geometry.op_failed`. Every part's B-rep is
  now cached beside its mesh (`cache/geometry/<part>.brep` with a sidecar), written by the import
  and by the operations, and loaded by the shape provider the worker jobs use; parts gain `basis`
  (the B-rep version tags compare, written when the file is read) and `derived`. Contract:
  `docs/engineering/geometry-schema.md` ("Operations").
- The `enclosure` operation (ADR-0021 decision 6.2; T-025): a box, cylinder or sphere around the
  bodies with six per-side margins, relative by default (`factors` multiples of the bodies' extent
  along each axis, or the absolute `margins`), a `flow` direction naming the `inlet` and the
  `outlet`, `symmetry` planes through the bodies' bounding-box centre that keep the positive half,
  `ground` for a floor at the bodies' lowest point, `subtract` (true) for the enclosure cut by the
  bodies, `fuzzy` and `tag_walls`. The output is a derived part whose faces are tagged `inlet`,
  `outlet`, `symmetry`, `ground`, `far_field` and `walls`, and the run's report carries the volume,
  the bounding box and the blockage ratio, with a warning above 1 %. `operation.types` says
  `built: true` for it; contract: `docs/engineering/geometry-schema.md` ("Operations").
- The `extract_fluid` operation (ADR-0021 decision 6.1; T-026): `cavity` mode takes the inner
  voids of the closed bodies it reads — every shell of a solid other than its outer shell, made a
  solid and oriented so its volume is positive, skipped below `min_volume` — and gives one derived
  part per cavity (`<input>_fluid`, `_fluid_2`, …); a body with no cavity at all, or none above
  `min_volume`, fails as `geometry.error` "no closed cavity in …". `region` mode collects every
  face of the inputs, the faces of the `caps` tag and, with `auto_cap`, a planar face on each
  closed free-edge loop (a loop no plane fits is reported in the run's report and warning, and
  left to the `cap` operation), makes the closed volume with `BOPAlgo_MakerVolume`, and gives the
  one solid that holds `seed` as `<input>_fluid`; when no solid does, the run fails with
  `geometry.seed_outside` and lists every candidate's volume and centroid, in the error's
  `details.candidates` and in the report. The faces the volume maker adds are the output's
  `cap_tag` tag (`caps` by default), so the ends of a pipe come out ready to be named inlet and
  outlet; tags the user made on the body's faces follow the history onto the fluid. Contract:
  `docs/engineering/geometry-schema.md` ("Operations").
- Paint select (ADR-0022 decision 6.5, T-043): `P`, or the Paint toggle in the Modes island, turns
  the canvas into a brush. A left drag paints instead of orbiting — the camera is held still for the
  whole stroke — and every face the pointer crosses joins the pick as the highlight follows it;
  Ctrl-drag takes faces off again. Body mode paints whole bodies the same way, and a press on empty
  space paints nothing and orbits nothing. It rides the hover pick that already exists, so it needs
  no id buffer and adds no work per face of a mesh. `Esc` leaves the mode first and clears the pick
  only on a second `Esc`; switching Body/Face keeps paint mode, which is not persisted. The bulk
  store action behind it, `pickMany`, is the one T-032's box and lasso will apply through.
- The four repair operations (ADR-0021 decision 5; T-027): `heal` fixes a body's topology with
  `ShapeFix_Shape` to `tolerance`, drops the edges below `small_edges` with `ShapeFix_Wireframe`,
  makes the edges' 2D curves agree with `BRepLib.SameParameter_s` and clamps what the result may
  carry to `max_tolerance` (`ShapeFix_ShapeTolerance`), reporting what the fixers' status flags say
  they did and the largest tolerance before and after. `sew` runs `BRepBuilderAPI_Sewing` over every
  input and turns each closed shell of the result into a solid, reporting the free edges before and
  after — counted across the faces of a compound, because `geometry.check`'s own count reports 0 for
  an unsewn compound of loose faces and tells the user nothing (the batch 4 review's finding).
  `orient` makes every solid forward with `BRepLib.OrientClosedSolid_s` and every loose shell
  coherent with `ShapeFix_Shell`, reporting the solids it flipped and the faces it reoriented.
  `solidify` sews the inputs and asks `BOPAlgo_MakerVolume` for the volume their faces bound, one
  output per solid (`<input>_solid`, `_solid_2`, …), and fails as `geometry.op_failed` "no closed
  volume could be built" when they bound none. Faces follow the sewing tool's `Modified` and the
  fixer's re-shape context, so a tag on a loose face reaches the solid it became; contract:
  `docs/engineering/geometry-schema.md` ("Operations").
- Box and lasso selection (ADR-0021 decisions 3.3 and 3.4, T-032): a drag on empty space draws a
  dashed accent rubber band; releasing it picks every body with a pixel inside (or, in Face mode,
  every face), through the same `pickMany` the paint stroke uses — Shift adds, Ctrl removes, plain
  replaces. `Alt`-drag, or the new Lasso toggle beside Paint, draws a freehand path instead and
  tests each pixel against it. What the pointer is over is answered by an offscreen id buffer: the
  part layer alone is drawn into an RGBA8 target, R,G naming the part and B,A the face
  (`web/src/viewport/idbuffer.ts`), one read-back per gesture end and no raycast per part. Each part
  mesh carries a per-vertex `faceId` attribute built from the transport's per-triangle face ids
  (`groupFaceIds`, +2 bytes a vertex) and each batch an instance-id to part-index texture, so a
  batched part is named as exactly as one drawn on its own; hidden and isolated-away parts are
  outside the pass and translucent ones are drawn. A patch past 65,535 faces logs once and loses
  face picking above that ordinal. The probe gains `idPick`, `idReadMs` and a switch (`idPickEnabled`)
  that moves click picks onto the buffer; it is off by default, because the benchmark that decides
  whether the buffer is the faster path has not been run.
- The other four repair operations (ADR-0021 decision 5; T-028): `cap` ("Close openings") finds
  the closed free-edge loops of its inputs and closes each with a planar face where a plane fits
  through the loop and with a `BRepFill_Filling` patch where none does (`planar_only` leaves those
  open), skips the loops above `max_size`, sews the caps on with the T-027 sewing tool and makes a
  solid of the closed shell. The caps become the tag `<input>_caps` (kind boundary), so the user
  renames them inlet and outlet and `extract_fluid` takes that tag as its `caps` — one test chains
  the two. `unify` merges the faces that lie on one surface with `ShapeUpgrade_UnifySameDomain` at
  a linear and an angular tolerance, keeping the faces a `keep` tag names apart (their edges go
  into OCCT's keep map with them: a face alone in that map is still merged on this OCP). `slivers`
  drops the sliver faces and edges below `size` with `ShapeFix_FixSmallFace` and
  `ShapeFix_Wireframe`, and, with `holes`, the inner wires below `size²` with
  `ShapeUpgrade_RemoveInternalWires`. `defeature` ("Remove faces") removes the picked faces with
  `BRepAlgoAPI_Defeaturing` and unifies what they left behind, composing the two histories with
  `BRepTools_History.Merge` so a tag follows both steps. Contract:
  `docs/engineering/geometry-schema.md` ("Operations").
- Analysis set-up, the check (ADR-0022 decisions 5.1 to 5.4, 2.7 and 2.10): the read-only
  `setup.check` answers with `{state, next, counts, findings}` — `not_defined` (no region holds a
  body), `incomplete`, `stale` (a region or boundary tag is stale or missing and nothing else is
  wrong) or `ready` — and with the sixteen findings of the contract's table, each carrying its
  stable code, its severity, a sentence, a suggestion, the nodes it is about and, where one exists,
  the fix that mends it. `uncovered_faces` and the faces `setup.overlap` reports come from the
  members' ranges, never expanded to face ids (4,500 parts); `setup.stale_tag` reads the staleness
  the session knows, so a CLI without meshes makes no such finding; `setup.needs_physics` stays
  information until the physics models exist (M3). The check never writes to the tree, emits
  nothing and is not journaled. CLI: `stokes setup check <project>`, which prints the answer and
  exits 1 while the state is `incomplete`. Contract: `docs/engineering/setup-schema.md`.
- Two read-only geometry queries over tags and picked faces (ADR-0022 decisions 8.1 and 6.4):
  `tag.anchor(tags)` (default every tag) returns one anchor per tag in metres — the area-weighted
  centroid and mean normal of the member faces, the summed area, and the diagonal of the bounding
  box of the faces' centroids, with `partial` when a member part has no mesh yet — for one glyph
  per boundary; `tag.related(members, relation, parts, tolerance)` returns the faces like the
  picked ones, the picked faces excluded, over every part with a mesh by default: `same_area`
  (2 %), `coplanar` (0.1 % of the part's bounding-box diagonal plane offset, angle fixed at
  0.035 rad), `parallel` (0.035 rad between open faces' mean normals), `coaxial` (the axis fitted
  from the picked facets' area-weighted normal covariance, 2 % of the picked radius; a pick whose
  smallest eigenvalue exceeds 5 % of the largest is refused, `tag.invalid`, and a pick whose
  facets share one direction wraps no axis and finds nothing), `tangent` (the 30°
  feature-angle flood of `tag.region`) and `same_color` (the `tag.by_color` parts of the picked
  faces' colours). Both read the per-face fingerprints and facets the session already holds, are
  not journaled, and change nothing; contract in `docs/engineering/geometry-schema.md`.
- Analysis set-up, the commands (ADR-0022 decisions 2.8, 2.9, 3 and 4): `boundary.assign` gives a
  condition kind and its values to picked faces, a tag, a boundary or a pre-ADR plain-group
  boundary in one undo step, making what is missing (the tag, the region `fluid` with its tag and
  `boundaries` group) and giving the tag the kind's colour; a second assign on a tag re-kinds its
  boundary instead of adding one. `boundary.set`, `boundary.delete` and `boundary.list` (tag,
  primary value, findings, derived status); `region.create`, `region.assign` (bodies join the
  region of their material; a fluid material on a solid region is refused,
  `materials.kind_mismatch`), `region.set`, `region.delete` and `region.list` (bodies, boundaries,
  faces no boundary covers). Every command is one journal record with the ids it chose, so a
  replay builds the same tree. References are guarded: `node.remove` refuses a node another refers
  to (`model.referenced`), `tag.delete` refuses a tag in use unless `force`, which deletes its
  boundaries and regions in the same step, and `parameter.set` takes `null` to clear an optional
  reference (`ParamSpec.required` marks the ones that may not be null). `tag.list` names each
  tag's boundaries and regions and warns of faces two boundary tags share (`tag.overlap`);
  `material.list` names each material's regions. Plain groups become typed in place with the new
  `ConvertGroup` model command. CLI: `stokes boundary assign|set|delete|list|kinds`,
  `stokes region create|assign|set|delete|list`, `stokes tag delete --force`. Contract:
  `docs/engineering/setup-schema.md`.
- The tree's style controls (T-022, ADR-0021 decision 4.3): a part or tag row shows its 12 px
  colour swatch between the type icon and the name, and its visibility eye between the value and
  the status dot. The eye shows on row hover, while the row's menu is open, on the selected row
  while the tree holds the focus, and always while the node is hidden or its card is open; it
  writes `{visible}` through `geometry.style` in one undo step and leaves the selection alone. The
  swatch opens `StylePopover`, the 220 px card that edits `color` (150 ms after the typing stops)
  and `opacity` (once per gesture) on that same command. A group that holds parts carries the eye
  alone — no swatch, no card — because it owns no colour or opacity: it hides every part beneath in
  one step. The row menu gains `Hide` / `Show` and `Colour and opacity…`, so the keyboard reaches
  both. The name gives way first: it stops at `calc(62% - 18px)` so it never runs under a control.
- Selection additions (T-042, ADR-0022 decisions 6.1, 6.2, 6.3, 6.7 and 11.2): switching Body/Face
  keeps the pick — the faces become the bodies that own them, the bodies become every face of the
  part (a part whose face count the transport does not carry is dropped) — and keeps the active
  member while it survives, instead of clearing. Clicking escalates: in face mode a double-click grows
  the face to its smooth tangent chain (`tag.region`, the same call Grow makes) and a triple-click
  takes every face of the body; in body mode a double-click takes the parts of the same import group,
  the clicked part first, and a triple-click adds nothing. Shift and Ctrl apply to the escalated set as
  they do to a click. `Alt` + wheel on the viewport cycles the candidates under the pointer (distinct
  bodies, or distinct faces), the highlight follows the one it stands on, a click picks it, and moving
  more than 4 px returns to the nearest; the wheel without `Alt` still zooms. The name of what the
  pointer is over — the patch, "face 12 of part_3" in face mode, and the `{label, index, count}`
  readout — goes to the store for the drawer strip (T-049 draws it). The palette gains
  `selection.previous` ("Previous selection", no default chord), which brings back the pick before the
  last change; the last ten are kept.
- Analysis set-up, the data model (ADR-0022 decision 2): the condition catalogue
  `stokes.physics.conditions` with eight kinds (velocity, mass-flow and pressure inlets, pressure
  outlet, wall, symmetry, cyclic, and the fluid-solid interface, which arrives in M5), each with
  its family, the `boundary` parameters it uses and when, their rules, the solver fields it fixes,
  the physics its parameters need, its tag colour and its viewport glyph. New node types beside
  `tag`: `region` (kind, tag, material) and `boundary` (kind, tag, and the union of every kind's
  parameters, stored in SI, so a change of kind keeps the node and its expression references).
  `boundary.kinds` returns the catalogue with each parameter's JSON schema, without a project. The
  commands that assign conditions and materials follow. Contract: `docs/engineering/setup-schema.md`.
- Geometry import (T-016, ADR-0021 decisions 1.1, 1.2 and 1.4): `geometry.import` accepts STEP,
  IGES and BREP through one reader entry point (`read_source`), with `geometry.import_step` as its
  alias so old journals replay; the `part` node gains `family` (`brep` | `mesh`, default `brep`);
  `units` (default mm) names the length of a BREP file, and STEP and IGES files, which declare
  their own units, refuse it; a reader's notes (an unknown IGES unit flag) reach the parts as
  `meta.warnings`; `geometry.formats` lists the formats and the picker's file filter;
  `stokes geometry import` takes every format and `--units`. An IGES file without solids gives
  its loose faces as one `faces` part, not six (they are not sewn: that is a repair), and
  `geometry.check` and `geometry.export_step` read a BREP part in the units it was imported in,
  so an inch BREP exports at its own size.
- Face and body picking (ADR-0021 decisions 3.1, 3.2 and 3.5): the Modes island starts with a
  `Body` / `Face` control and the `selection.mode` action toggles it (no default chord); then a
  click replaces, Shift-click adds and Ctrl-click toggles, in either mode. The store holds
  `pickMode` and `picked { bodies, faces }`, while `selectedPatch` stays the active member, so the
  tree, the properties card and Isolate and Hide keep working; Esc clears the pick. Picked faces
  are tinted together by one `SelectionHighlight` overlay (it borrows a single group's buffers and
  copies across groups and parts), picked bodies beside the active one are tinted whole, and in
  face mode the context toolbar anchors to the picked faces' union. The `?debug=1` probe adds
  `pick()` and `pickMs`.
- Naming picks and drawing tags (ADR-0021 decisions 2.2, 3.5 and 4.1): while faces are picked, or
  more than one body, the context toolbar leads with **Name…**, which asks for a tag name and runs
  `tag.create` on the pick (a `boundary` from faces, sent as ranges; a `region` from whole bodies),
  then selects the new tag row and keeps the pick; a name the server refuses stays in the dialog with
  its message. **Grow** replaces a face pick with the region the new read-only `tag.region (members,
  angle_deg = 30)` returns (the feature-angle flood of `tag.grow`, touching no tag, not journaled);
  **Clear** empties the pick. The palette lists `selection.name` and `selection.grow` (no default
  chords). Visible tags draw their faces in their own colour at their opacity, lit like the part,
  through the ADR's switch to a per-vertex RGBA8 `tint` attribute on every part geometry, mixed in by
  the look's shader and copied into the batches (`batchable()` now wants position, normal and tint):
  one overlay mesh per tag, measured first with one tag over every face of the 4,500-part
  benchmark, doubled the triangles drawn and added 10.6 ms to the GPU frame against a 1 ms budget;
  the tint draws the same calls and triangles as no tag. Where tags overlap the one lower in the
  tree shows.
  A tag with `visible: false` hides its faces (`scene.setHiddenFaces` filters the drawn index, own
  mesh and batch copy alike, so they are neither drawn, picked nor outlined; whole-part members hide
  nothing). The scene keeps both per part and applies them to every mesh a part gets, coarse or fine.
  Selecting a tag row picks its members (`tag.members`), and `patchForNode` gives tags no patch. The
  probe's `perf()` reports `tagTriangles` and `hiddenTriangles`.
- Materials slice 2 (ADR-0018): CoolProp (pure fluids, mixtures, incompressible liquids and solutions), Cantera (ideal-gas mixtures as JANAF) and REFPROP providers behind one protocol in a persistent worker process (CoolProp holds the GIL and takes several seconds to import); library search with transport-coverage flags; `fit.py` with the contract's candidate order and 1 % tolerance, background fits with progress, cancel and undo; `material.providers`, `refit`, `set_state`, `cancel_fit`; `add_from_library` with composition, basis, phase, range and tolerance; templates from the built-in catalogue; a library property edited by hand is marked detached; the `materials` extra.
- M1 slice 1 (ADR-0020): `named_selection` nodes with face-range members, per-face fingerprints and re-matching after a re-import, feature-angle growth over the tessellation, 13 `selection.*` commands with undo and journals, `geometry.check` (tessellation checks) and `geometry.export_stl` (one solid per selection, in metres); contract in `docs/engineering/geometry-schema.md`.
- B-rep checks and STEP export (ADR-0020 decisions 6 and 7), both run in the geometry worker (`stokes/geometry/brep.py`, job kinds `check_brep` and `export_step`). `geometry.check` reads each part's B-rep as well and reports validity (`BRepCheck_Analyzer`), free edges (`ShapeAnalysis_FreeBounds`), unclosed shells, and edges or faces under a micrometre, under a `brep` key, and it shows the result on the part's status dot (`warning` on findings, back to `ok` when clean). `geometry.export_step` writes the chosen parts, named, to a STEP file in metres.
- Face adjacency is built at import (ADR-0020): the geometry worker welds each tessellation batch once and the store writes one `adjacency.bin` per project at the end of the import (`stokes/geometry/adjacency_cache.py`), so `tag.grow` reads it instead of building. `selection_cache` uses an entry whose face and triangle counts match the mesh and builds adjacency otherwise. On a 300-solid fixture the build is 0.09 s, reading the archive for `grow` is 0.08 s against 0.18 s for the lazy build, and the import time is unchanged within noise (about 20 s, dominated by the STEP reader).
- `named_selection` is a built-in node type now: `register_builtin_types` registers the light `stokes.geometry.model` beside the study and material types, so every project knows it without the API loading its commands (ADR-0020). `tools/check_forbidden_imports.py` permits `stokes.model` to import that one module and keeps the rest of `stokes.geometry`, which imports OCP, out.
- `stokes selection VERB`: the `selection.*` commands from the command line, with one verb per command (`create`, `add`, `remove`, `set`, `invert`, `grow`, `rematch`, `rename`, `delete`, `list`, `members`, `by-color`, `by-name`). `--project` opens a project, a verb that changes it is saved after the command, and list or object arguments are JSON text: `stokes selection create walls --project demo --members '[{"part": "/geometry/parts/cube", "faces": [3]}]'`.
- ADR-0020: geometry selection and operations model (faces by part and face id, selections as nodes, operations as parametric nodes with shape history, GPU id-buffer picking).
- A `json` parameter kind: `ParamSpec` values are JSON-compatible data stored as is, deep-copied into undo snapshots and compared by value; `parameter.set` takes a JSON value and quantities and expressions do not apply. The optional `max_bytes` caps the serialised value (64 KB by default). `named_selection.members` moved from JSON text in a patterned string to this kind, so the schema describes it as structured data; projects saved before the change read back unchanged because their `members` text is itself JSON. The front-end types carry the kind and the inspector shows the value read-only, formatted.
- A `warning` node status (ADR-0020 decision 6): the model accepts it beside `ok`, `stale`, `failed` and `new`, the tree and the Properties card draw its dot, and the colour is the theme's existing warning token in every theme (dark, light, Cupertino light and dark). `geometry.check` now shows its result on the part's dot: a part with findings becomes `warning`, and a clean one goes back to `ok`.
- Old names keep working after a rename (ADR-0021 decisions 2.3 and 2.4): commands and node types take aliases (`CommandRegistry.alias`, `NodeTypeRegistry.alias`), and `Session.execute` replaces old command names, parameter names and node paths with the current ones before it validates, so journals record current names; `schema.commands` lists each command's old names in `aliases`. The tables are in `stokes/api/legacy.py` and stay empty until the tags rename fills them. Projects are now saved as schema version 2: a version-1 project is migrated when it opens (renamed node types; `/geometry/named_selections` becomes `/geometry/tags`), and earlier Stokes builds refuse a version-2 project. Rules in the Compatibility section of `docs/engineering/geometry-schema.md`.
- `geometry.style` (ADR-0021 decisions 4.1 and 4.2): one command styles many parts, tags or groups of parts at once — `visible`, `color` and the new `opacity` on `part` (`number`, 0 to 1, default 1; readers treat an absent value as 1 and clamp to [0, 1]) — as one undo step and one journal record, with a `node.changed` per changed node and parameter. Nodes already in the target state come back unchanged, and a call that changes nothing pushes no undo step. Hiding the 4,500 parts of the benchmark tree is one step, measured at 0.25 to 0.28 s on the development laptop (not a budget yet).
- Per-body opacity in the viewport (ADR-0021 decision 4.4): a part's `opacity` below 1 draws it
  translucent, in tenths (from 0.95 a part draws opaque, and at 0 it still shows at 0.1), in both
  render paths. A batched part moves to the batch of its opacity bucket, whose key gains
  `|o<bucket>` (an opaque part keeps the key and the batch it had), drawn through a translucent
  clone of the kind's look (`transparent`, no depth writes) with the opaque batches' kept draw
  list, so nothing is sorted per frame. Below the batching threshold, and while it is highlighted,
  a part draws through a translucent clone of its own look. Translucent parts stay pickable and keep
  their contact shadow, but no longer hide the selection outline, so the outline of a part behind
  glass shows whole. Their shaders are compiled in the background after a load: compiled at first
  use, they held the frame of the first opacity change for 0.7 s. The `?debug=1` probe's `perf()`
  adds `translucentBatches`. Orbit figures with 50 and 500 translucent parts of the 4,500-part
  benchmark are in `docs/engineering/performance.md`.

- **Many-part rendering (ADR-0019, decisions 1 to 5).** From 100 parts on, the viewport draws parts
  through `THREE.BatchedMesh`, one batch per look, so the draw calls follow the number of looks
  and not the number of parts; colour and visibility are per instance. On the 4,500-part
  benchmark (20,250 faces, integrated GPU, other agents loading the CPU) an orbit now runs on the
  GPU timer at a median of 10.6 ms per frame and a p95 of 16.6 ms, so the 60 fps orbit gate is
  met, against 250 ms before. **The look fixes have landed**: a batched part looks as it does
  drawn alone. Below 100 parts nothing changes.
- `/api/geometry/batch`: the meshes of many parts in one request, as a binary frame. The layout is
  written down in `_batch_frame` in `stokes/server/app.py` and read by `readBatch` in
  `web/src/api/client.ts`; change both together. All 4,500 parts transfer in 7.9 s cold and
  0.23 s warm (26.2 MB) over loopback, where replies are uncompressed, and in 13.5 s cold and
  1.73 s warm (2.82 MB) for a remote client, where they are gzipped at level 6; one request per
  part took about 113 s.
- The tree scales with the part count (ADR-0019, decision 6): virtualised rows (4,513 rows in the
  DOM become 26), node event patches instead of whole-tree reloads, `node.tree` built in short
  slices and WebSocket per-message deflate turned off. `node.tree` of 4,514 nodes fell from 38 to
  149 ms to 9 to 25 ms, the longest event-loop stall from 169 to 269 ms to 30 to 45 ms, and
  expanding the 4,500-part group from 9.3 s to 60 ms.
- `units.convert`: converts a number between units and returns the factor and offset of the
  conversion, so a caller can convert more values (`25 degC` is `298.15 K`, factor 1, offset
  273.15; `0 m` in `mm` has factor 1000). They are read off a one-unit step, so a temperature keeps
  its offset and a tiny value keeps its factor. An unknown unit, units of different dimensions or
  unit text over 64 characters fail with the error code `units.convert`.
- `stokes units convert VALUE FROM TO` prints that result as JSON.
- `stokes material VERB`: the `material.*` commands from the command line, including `list`,
  `create`, `library-search`, `library-info` and `evaluate`. `--project` opens a project, which
  `list`, `create` and `evaluate` need and the library queries do not (`stokes material
  library-search water`); `evaluate` takes `--temperature` and `--pressure` as a number or a
  quantity such as `25 degC`.
- `tools/bench_viewport.py`: headless benchmark of geometry import and mesh transfer, so load
  time can be compared before and after a change. Note it sends `Accept-Encoding: gzip`; without
  that it measures a transfer the browser never makes.
- The viewport exposes a read-only `__stokesScene` hook (`perf()`, `measureRender()`,
  `measurePick()`, `projectAllPartBounds()`) reporting frame cost, draw calls and pick latency.
  Frame cost is time inside a render, not a `requestAnimationFrame` interval, so it is not masked
  by the display's refresh rate.
- M0 foundations: repository skeleton, agent constitution (`CLAUDE.md`) and
  engineering references, CI gates (lint, types, tests, forbidden imports, IP
  gate, licence audit, pip-audit).
- `stokes.units`: quantities with dimension registry, three display unit
  systems, and a unit-checked expression language (`25 [mm]`, `U_in * 1.5`).
- `stokes.model`: project tree with node schemas, parameter nodes, commands
  with undo/redo, expression dependency tracking, JSON persistence.
- `stokes.api`: command registry with generated schemas, `Session`, events,
  journals with replay.
- `stokes` CLI with JSON output over the same commands.
- `stokes.license`: Ed25519 licence files and feature flags (free tier needs
  no file).
- `stokes_agent`: length-prefixed msgpack protocol, asyncio server and
  client, host probe.

### Changed

- **The selection tint is drawn instanced, not copied, and the pick no longer scans every patch
  (T-095, the box-select budget).** Two costs sat on a wide box release, and both had to go for the
  50 ms budget:
  - `Viewport.tsx` looked for each picked body's patch by scanning **all 4,500 patches**, so a
    3,625-body pick was about **16 million iterations**. It is now one index of the patches and a
    lookup per body.
  - The tint copied every picked triangle into one world-space geometry — transform each vertex,
    dedup through a `Map`, then walk the result again for the bounds. A wide body box is 3,624
    bodies and **565,992 triangles**, which alone measured 417 to 458 ms. The bodies already have
    world matrices, so the tint is now one `InstancedMesh` per group of picks sharing a geometry and
    a face filter: one geometry, one matrix per body, no vertex touched on the CPU. The pick
    signature is a rolling hash instead of a 3,624-name string, and a repeated gesture reuses the
    instance buffers.

  A wide body box over the 4,500-part benchmark went from **556–626 ms to 19–27 ms** across five
  consecutive runs, against the 50 ms budget. A face pick that filters triangles still borrows or
  copies. The overlay's own rebuild is a further 25–70 ms, but it runs in the frame after the
  release, and `tools/bench_scene.py` now reports it separately with a `selection_fresh` stamp so a
  stale figure can never be misread as the release cost.
- **`geometry.check` runs its B-rep pass through the shape cache, as a background job, and reports
  face ids (T-031, ADR-0021 decisions 5 and 8.3).** The tessellation findings stay immediate; the
  B-rep pass is one job per batch of parts, started off the calling thread, so a check over many
  parts returns at once and its result says `brep: {checked: false, reason: "running"}` until the
  job has reported (pass `wait: true` to have the command wait, as `geometry.import` does). Each
  part loads through the shape provider, so a **derived part of an operation is now checked** —
  the gap T-024 left, where such a part silently came back `checked: false` — and a fresh cache
  costs no source read. Progress arrives as `geometry.check_progress {node_id, index, count}`; on
  completion `meta.check.brep` holds the findings, the `basis` they belong to and `at`, the part's
  status follows as before, and `node.changed` is emitted; a part the job could not check emits
  `geometry.check_failed`. `brep` gains `free_edge_faces`, `small_face_ids` and `small_edge_faces`
  (the part's own face numbering, each capped at 1,000 ids with `truncated: true`), so a UI can
  highlight what a mesher would choke on. `force: true` checks again even when the stored findings
  are already for the part's current version, and `geometry.cancel_check(part?)` stops a running
  check. Free edges are counted across the part's faces — `ShapeAnalysis_FreeBounds` reports 0 for
  an unsewn compound of loose faces (T-027's measurement) — while the operations' own
  `check_shape` summary keeps the old count. Contract: `docs/engineering/geometry-schema.md`
  ("Checks").
- **`geometry.export_step` writes the node names, through the shape cache (T-030, ADR-0021
  decision 8.3).** Every exported part is loaded by the shape provider, so one call mixes parts and
  groups of any number of source files with the derived parts of operations — an operation's output
  part can be exported at last, and a part of one BREP file imported in another unit no longer
  blocks the export. The file names each solid as its **node** names it, so renaming a part changes
  the exported product name; each shape is scaled from the cache's millimetres to metres; and a
  fresh cache means the source file is not read at all (the worker reports the job's
  `source_reads`/`cache_hits`). A mesh-only part is still refused with `geometry.mesh_only`, and a
  part with neither a cached B-rep nor a readable source is `geometry.unreadable`, naming the part.
  The command's result is unchanged (`{file, solids, names, units: "m"}`). Contract:
  `docs/engineering/geometry-schema.md`.
- **Unit tests for the front end (T-040, ADR-0022 decision 14).** `npm test` in `web/` runs
  Vitest over the pure helpers: the pick rules, which moved out of `store.ts` into
  `web/src/state/pick.ts` (the `Picked` type, `NO_PICK`, the body and face toggles and the active
  member after a change) and keep their names, so every import of `../state/store` is unchanged; the
  tree row helpers of `nodeRules.ts`; the stage map of `stageMap.ts`. Node environment, no DOM and no
  React; the files end in `.test.ts` and `tsconfig.json` excludes them from the build. 52 tests.
- **Import geometry in the UI (T-018, ADR-0021 decision 1.1).** The project menu, the Geometry
  stage of the ribbon, the command palette and the action descriptions say "Import geometry…" and
  run `geometry.import` (`geometry.import_step` stays as its alias). The file picker's filter
  comes from `geometry.formats`, asked once without a project, and falls back to the six formats
  (STEP, IGES, BREP, STL, OBJ, 3MF) when the server has no such command. A file whose format
  declares no units (BREP, STL, OBJ, 3MF) asks for them in a dialog before the import, `mm` to
  start with. The action id `project.importStep` and its `Ctrl I` chord do not change, so saved
  workspaces keep working.
- **Named selections are tags (T-015, ADR-0021 decisions 2.1 and 2.2).** The node type `tag`, the
  path `/geometry/tags`, the 13 `tag.*` commands, the parameter `tag`, the event `tag.changed` and
  the error codes `tag.invalid` and `tag.stale` replace their `selection` spellings; the CLI verb
  is `stokes tag` (`stokes selection` stays as a hidden alias); labels read "Tag" and "tags", and
  `geometry.export_stl` takes `tags` (`selections` still accepted). Old journals and projects keep
  working through the alias tables in `stokes/api/legacy.py`. The `tag` node also gains `opacity`
  (default 1.0).
- `tag.members` is validated when it is written (T-013): `parameter.set` (and `node.add` with a
  `members` value) must now parse the value to the members structure the `tag.*` commands produce,
  a list of `{part, faces, basis}` objects or the JSON text of that list which the commands store,
  and refuse anything else with a `validation` error that names the problem (the model hook:
  `ParamSpec.validate`, run on write; undo restores a value as it was, unchecked). The old form,
  members as the JSON text of the list, still loads, and the tag commands keep their own check
  when they read, for values written before this one began.
- The server compresses responses with gzip, at level 6, for clients that are not on loopback only
  (a remote browser needs it; over loopback the compression costs more than it saves).
  `--compress-loopback` turns it on for loopback clients too, for a browser behind an SSH tunnel.
  Mesh payloads are float arrays and compress about nine to one.
- The IP gate (`tools/check_ip.py`) also fails on a user's home folder path, in its Windows, Linux
  and macOS spellings, whatever the private blocklist holds. A placeholder such as a folder name in
  angle brackets passes.

- The Explore design table takes its SI-to-display factors from `units.convert` instead of a
  hand-written table in `web/src/panels/explore/format.ts`. Each pair is fetched once and cached
  (`conversions.ts`), so the server's unit registry is the only source of truth; a pair that has not
  arrived yet keeps its SI value and label. The numbers on screen do not change, and
  `tests/test_units_explore_pairs.py` guards that the command returns the factor and offset the
  removed table carried for every pair.
- The Modes island's two pick buttons and its "Mesh" button become two pull-up menus of the same
  shape (T-053): an icon, the current value and a chevron, then a menu that opens upward with a
  check on the current item. The pick menu lists Body, Face, Edge and Point; Edge and Point are
  disabled with "Coming soon" and stay out of the `pickMode` type, so `selection.mode` still toggles
  body and face. The display menu's button shows the current display mode's name with its own icon
  and the menu heading reads "Display", so the control no longer reads as the CFD mesh. No action or
  workspace id changes; `web/DESIGN.md` §Islands describes both.

- The Properties panel now draws all of its fields through one presentational `SchemaFields`
  component (`web/src/panels/SchemaFields.tsx`, T-041), driven by the node's JSON schema: the
  schema's `x-kind`/`enum`/`type` picks the field kind, the panel's `include` filter decides which
  properties are drawn, a `ref` select lists the nodes of `x-ref-type` (with a null option), and a
  three-number `array3` row converts each entry to the display unit and writes back in SI; the
  stateful `QuantityField` is gone and the panel's look is pixel-identical. The panel's edit
  contract is unchanged by the move: a refusal is dismissed by typing or Esc, a refused Enter can
  be repeated, enum and bool show the choice before the server answers, a value typed with its own
  units is normalised on the way back, a failed expression keeps its warning hint, and a required
  `ref` no longer offers "None".

### Fixed

- **The icon documentation no longer claims a shortcut that nothing creates.** `stokes.app.icon` said
  the desktop shortcut "carries the same value in its `System.AppUserModel.ID` property, so a pinned
  shortcut and the running window share a button". Nothing in the repository writes that property —
  no `WScript.Shell`, no `IShellLink`, no `.lnk` — and the shortcut on the development machine does
  not have it, so the claim was false as shipped and hid a real symptom: pin that shortcut and the
  pinned button does not join the running window and can show the interpreter's icon. The docstring
  now says what the code does (the process names itself `Stokes.Desktop` at start-up, which is what
  gives the running window its own button) and what a pinned one needs; `docs/HANDOVER.md` §7
  documents the icon, the identity, how to make a shortcut by hand and the Explorer icon-cache
  gotcha. No behaviour changed.

- **The app no longer promises features "in milestone M1".** Section view and Measure are offered in
  the Modes island, the ribbon and the command palette, and pressing either answered "… arrives with
  milestone M1" — a placeholder written before M1 was planned in detail. M1 has shipped without
  either of them and neither is scheduled, so the message sent you looking for a milestone already
  behind you; they now say they are not built yet. The Run button said the engine arrives in M2, but
  the engine (`foamRun`) is **M3** — `stokes/engines`, the roadmap and the residuals panel all said
  M3 already, so this made the app contradict itself. `stokes workspace`'s action list, its contract
  in `docs/engineering/workspace-schema.md`, and the `engine.info` docstrings were corrected with it.

- **The import line and the scale no longer print through each other (T-097).** Both live at the
  middle of the top edge, and an import printed "Reading thing.stl…" with the scale's own figure
  struck through it. The import line belongs against its 2 px track on the top edge, so the scale is
  the one that steps aside, and only while a file is being read. `tools/test_interactions.py` now
  measures both boxes with the import state forced on — the first attempt at that check passed
  vacuously, because the label is empty when nothing is importing and an empty box cannot overlap
  anything.

- **A journal replay re-runs an operation as often as the session that wrote the journal did
  (T-092).** A journal carries no timing, so a replay cannot tell from the file that a burst of
  changes arrived inside one debounce window. It settled after every record and forced the pending
  re-run each time, so a three-change burst ran the operation **four** times against **two** in the
  original — the same answer from twice the worker time. Worse, it could not simply wait for the
  debounce: walking the burst takes longer than the 300 ms window, so each timer fired during the
  *next* record and forced its own run anyway. `replay` now holds the debounce across a stretch of
  change-only records (`parameter.set` / `parameter.remove`) and settles once at the end, with the
  first change settled on its own as the recording session did. Anything that is not a change-only
  edit ends the stretch, so every record still sees the work it depends on. The M1 gate's
  byte-identical replay across all eleven files still passes.
- **A project save no longer fails when the file is briefly locked (T-094).** On Windows the final
  atomic rename fails with a `PermissionError` while anything holds `project.json` open, and an
  antivirus scanner, the search indexer or a backup agent does exactly that for a few milliseconds
  after a write. That surfaced as `model.persistence: cannot write …\project.json`, failing a save
  the user asked for. The rename now retries with a short backoff, preserving the point of the
  temp-file-and-rename pattern — a reader never sees a half-written project — instead of giving up
  on the first momentary lock. A lock that never clears is still reported, with the file named.
- **Slivers no longer deletes a body that has no slivers (T-093).** On a part whose faces all read as
  spots at the fixer's precision, `ShapeFix_FixSmallFace`, `ShapeFix_Wireframe.FixSmallEdges` and
  `ShapeFix_Shape` each reported success while the last one answered with a shape holding **0 faces,
  no shell and no volume** — and the operation returned that as a finished "slivered" part, after
  which the geometry worker died on the empty shape and the user saw a failed operation. A repair
  may drop slivers; it may not drop the model, so a guard over the whole fixer chain now keeps the
  input body and warns when the fixers would have removed every face. Found by the new
  `tests/test_operations_smoke.py`; two regression tests in `tests/test_operations_repair2.py`.
- **The M1 review fixes.** Remove faces now sends the faces the pick held, so the entry can run at
  all; a second Run can no longer create a duplicate operation in the window between the create
  reply and the run's first event, and a create reply that lands after the card was reopened
  attaches to the card that asked; the box works again as ADR-0021 3.4 defines it (a plain drag on
  empty space, Shift adds, Ctrl removes, Alt or the toggle draws the lasso) with a press on a patch
  still orbiting; the STEP writer puts the process-wide working unit back after it writes; and the
  JavaScript licence audit fails on an installed tree with no packages instead of passing vacuously.
- **An operation that reads a tag its own run also writes no longer ends `stale`.**
  `cap` fills a pipe tee's openings under a tag its run created, and `extract_fluid` reads that
  tag as its `caps`; the extraction carried the tag too and added a member for its own output,
  which the next signature hash saw as a change: the run ended `stale`, and the next edit started
  a needless re-run that failed with "not an input of this run". A referenced tag's members are now
  kept to the ones on the parts the run reads — the same set the worker accepts — so neither the
  run's own output nor a downstream operation's (the `orient` after the extraction writes the tag
  too) reaches the plan. A member the user adds on a part the run reads still counts, so editing
  that tag still makes the operation `stale`.
- **Assign applies to exactly what is picked, as one undo step (T-061).** Where nothing is picked,
  the assign is one `boundary.assign` onto the boundary the selected patch already has (the demo's
  own boundaries keep their names and are re-kinded in place), or onto the part whole when the patch
  is that part's only patch. It no longer makes `/regions/fluid/boundaries/<patch>` through separate
  `node.add` commands first, which left a plain-group boundary behind after one Undo. A pick that
  the server cannot take — the sample part has no node in the project — is refused with a reason and
  never widened to the whole patch under it. `web/src/panels/assignTarget.ts` holds the decision
  and `web/src/panels/assignTarget.test.ts` covers it.
- Undoing the first write of a parameter a node never held now takes the parameter off again. A project
  saved before `part.opacity` has parts without it, and the first `geometry.style` opacity on such a
  part could not be undone: undo wrote `None`, the model refused it, and the step was lost from the
  undo stack.
- **STEP imports no longer die with an access violation (`0xC0000005`).** The reader read a
  label's name with `FindAttribute` into an out-parameter made in Python, and on OCP 8.0.1 that
  call faults the process, with no Python exception, on any label that has no name attribute. The
  solid sub-labels of a part whose solids are coloured one by one have none, and the reader asked
  each of them for a name. `ReadFile` and `Transfer` were always fine. The reader now asks
  `IsAttribute` first, for names and for colours, and takes a part's sub-shape labels with one
  `GetSubShapes` call per part, matched to the solids with `IsSame`. **Per-solid colours are
  kept.** A solid's own name is used where its sub-label has one; OCCT's writer leaves solid names
  empty, so files it writes bring back the part's name.
- Importing the 4,500-solid benchmark fell from 298 s to about 190 s (168 s on an earlier, quieter
  run; the figure moves by tens of seconds with the load on the laptop). The `FindSubShape` lookup
  that ran once per solid was the largest cost of the walk, and one `GetSubShapes` call per part,
  about 25 µs each, replaces it.

## Unreleased (continued)

- First shell: `python -m stokes.app` opens the Qt Widgets window with the stage bar, rail, tree, schema-driven inspector, VTK viewport with a sample part, assistant and context placeholders, output dock; dark and light themes follow the OS.

- Front end rebuilt as a web application (ADR-0013): React + three.js in a frameless QtWebEngine window, served by the new FastAPI WebSocket JSON-RPC server (`stokes.server`); the Qt Widgets shell was removed. Added a JavaScript licence audit gate.

- Front-end polish pass. Viewport: PBR materials under an environment light, contact shadow, fading grid, hover lift and accent outline, view cube, animated fit, view modes, hidden and isolated patches. Tree: keyboard navigation, inline rename, row menus, Undo toast on delete. Properties: schema-driven fields with unit chips, expression errors and a patch card (Assign boundary, Hide, Isolate). Output drawer: console command line with history and autocomplete, event log, residuals (uPlot). Command palette with recents and parameter forms. Chrome: project menu, context toolbar, resizable and collapsible panels, tooltips, first-run hint, full shortcut set.
- Cupertino style family, in light and dark: macOS-inspired vibrancy, hairlines, system blue and traffic-light window controls. Themes are now Style (Stokes, Cupertino) × Appearance (dark, light); `auto` and `cupertino-auto` follow the OS. The Stokes dark and light looks are unchanged. The top bar compacts by measurement, so the project name stays legible whatever the engine or licence label.
- API: `license.info` and `engine.info`; `history.state` adds stable `undo_kind` and `redo_kind`; node summaries carry `structural`; the skeleton groups can no longer be removed or renamed.
- Desktop host: native folder dialogs for Open and Save as; window-state changes reach the page; the window fits the primary screen's work area and reports its size on `--screenshot`.
- Review fixes (panels and viewport): the stage chips and the tree navigate each other (a chip opens its groups and folds the rest; selecting a tree node moves the chip; viewport picks never change the stage); the context toolbar sits above the selected patch; Residuals with decade-only grid, line-swatch legend and theme-token series colours; status badges as dot plus text; no native selects or checkboxes; tabular numerals; AA contrast for secondary text; the palette highlights whole runs; the gizmo matches the floor axes.
- STEP import (ADR-0014): `geometry.import_step` / `list` / `info` / `cancel_import` / `prepare` and `stokes geometry import` create `part` nodes meshed in a worker process (one part per solid; a multi-solid STEP imports as a group of parts), with progress events, mesh transport v2 with face ids at `/api/geometry/{node_id}`, live event delivery from background threads, and a per-project mesh cache.
- Workspace v1 (ADR-0015): `stokes.workspace` with the versioned workspace document, five presets (Stokes, Classic, Ribbon, Workflow, Minimal), user and project merge, and the `workspace.*` commands with `workspace.changed` events; contracts in `docs/engineering/workspace-schema.md` and `theme-tokens.md`.
- Import STEP… in the project menu (`Ctrl I`) with the host's native file picker; the import worker is pre-started when the dialog opens.
- Imported parts in the viewport (ADR-0014): every `part` node is drawn from its mesh by node id (mesh transport versions 1 and 2), one mesh per solid, a coarse mesh replaced in place by the fine one; the sample part shows only while the project has no part; a part's `color` and `visible` apply without a new mesh; hovering tints the face under the pointer from the face-id buffer and a click selects the solid; a progress line on the viewport's top edge ("Reading part.step…", "Meshing 3 of 12 (coarse)…") and toasts report imports, cancels and failures; the Properties panel shows a part's source, solid, units, triangles, faces and size as text.
- `stokes.explore`: samplers, surrogates, sensitivity, Pareto utilities and optimisation drivers for design exploration (ADR-0016); scipy joins the core dependencies and the optional `explore` extra adds pymoo, SALib and scikit-learn.
- Explore v1 (ADR-0016): the `/studies` group with `study`, `variable`, `response`, `objective` and `constraint` node types; the `function` engine that evaluates design points from parameter expressions without a solver; 13 `study.*` commands and `stokes study` subcommands; design tables as `points.jsonl` and CSV beside the project; the demo project gains a velocity sweep.
- Explore, the sixth stage, in the front end: its chip opens `/studies` and folds the other groups, selecting a study node moves the chip to it, and the tree gives studies, variables, responses, objectives and constraints their own icons. The Explore panels come later.
- Workspace v1 in the front end (ADR-0015): panels, islands and top-bar items placed from the workspace document (slot layout with tabs, splits and float cards), Customise mode (`Ctrl Shift C`), layout presets with Undo, export and import, a theme editor with live preview and custom token sets, the stage ribbon, and shortcuts from the workspace keymap.
- Explore stage UI (ADR-0016): the Design table (selection, generate, update, add point, clear, CSV export, virtualised rows), the Plots panel (response against input, scatter matrix, parallel coordinates, Pareto), the Study card in Properties with forms for variables, responses, objectives and constraints, and five `study.*` actions in the palette; the Design table and Plots are built-in workspace panels placed by every preset.
- Front-end integration: the command palette lists window actions with their chords, Customise, Reset and "Move <panel> to <place>"; project chords are rebindable through the workspace keymap and tree actions follow rebinding; the view cube follows its island corner or hides, `viewport.grid` toggles the ground, custom tokens reach the 3D view; `linkStage` and `defaultExpanded` are honoured; workspace Export… and Import… use the native dialogs through a picked-path bridge; `python -m stokes.app` starts in the workspace's theme.
- Materials slice 1 (ADR-0018): `material` and `property` node types with a Fluent-parity method catalogue (45 methods; non-Newtonian laws in slice 5), evaluation over T and p grids, consistency checks, nine `material.*` commands with undo and journals, and a referenced built-in catalogue of 20 records: 11 fluids fitted from CoolProp 8.0.0 within 1 % and 9 solids with two public citations each; seven new dimensions.
- Desktop launch: an application icon (`stokes/app/assets/stokes.ico`); started without a console (a shortcut to `pythonw -m stokes.app`), the app writes its output and logs to `~/.stokes/logs/app.log` instead of failing.
- One icon everywhere: the Qt application and window take their icon from `stokes/app/assets/stokes.ico`, and on Windows the process names itself `Stokes.Desktop` (`stokes.app.icon`), so the taskbar and Alt-Tab show the Stokes mark, not the icon of the interpreter or of another Python program, and a shortcut with the same `System.AppUserModel.ID` shares the button; a missing icon file or a refused call is a logged warning, never a failed start. The page has a favicon (`web/public/favicon.png`, a copy of `stokes/app/assets/stokes.png`), and the top-bar logo mark is that artwork in every theme, in place of the drawn waves on a themed tile (an owner-approved exception to the frozen look, `web/DESIGN.md`).
- Session extension hooks (`project_opened`, `project_saved`, `project_closed`): Save as carries study design tables, workspace overrides and mesh caches without a prior command; `geometry.import_progress` sends a "read" event with count 0 the moment an import starts; a dimension change resets a node's dynamic quantities for study variables and constraints as for parameters, and undo restores them; the first WebSocket client is registered before the geometry store activates, so no start-up event is lost.
- `THIRD-PARTY-NOTICES.md`: every bundled Python and JavaScript component with its licence, the LGPL notices for Qt, OCCT and moocore, the dual-licence elections and the attributions FreeType and the IJG require.
- Decisions: ADR-0014 STEP import, ADR-0015 customisable workspace, ADR-0016 design exploration (parametric studies, DOE, surrogates, sensitivity, optimisation with Pareto fronts), ADR-0017 shape optimisation (CAD-parametric and adjoint, premium), ADR-0018 materials (method catalogue, library fits from CoolProp, Cantera and REFPROP, compile mapping; contract in `docs/engineering/materials-schema.md`, sources in `docs/research/materials/`).
