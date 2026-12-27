# ADR-0072 · A surface mesh first, then the volume

**Status:** proposed · 2026-12-27 · (builds on ADR-0032, ADR-0043 and ADR-0070)

## Context

Every mesher Stokes drives except Gmsh starts from a grid and fits it to the part. The usual way in other CFD packages is the
other one: mesh the surface, look at it and mend it, then fill the volume from it with tetrahedra, polyhedra, or a core of
cubes with either round it. It follows curved walls closely and shows a problem before the long step. Gmsh gave us that for
tetrahedra only, on one core, with the same layers on every wall and flat openings.

The owner asked for all four fills, on several cores or a GPU.

## Decision

1. **One mesher, `filled`, with a `volume_fill`**: `poly_hexcore` (the default), `polyhedra`, `hexcore`, `tetrahedra`.
2. **The work is done by StokesMesh** (`stokesmesh fill`, GPL, a separate program): the surface mesh, the layers, the cubes,
   the polyhedra and the repairs, in Rust on all cores. **Gmsh's parallel mesher HXT** fills the space between closed
   surfaces with tetrahedra, as a program StokesMesh starts. Stokes keeps to files and argument lists.
3. **The surface mesh is a step of its own**, with its figures in the log, a warning about thin triangles, and
   `stop_after: surface` to look at it: it is written as a mesh of one cell, which the viewer shows like any other.
4. **A boundary's size is the length of its triangles, the base size the largest cube.** No new sizes to learn.
5. **Polyhedra by default.** See the table.
6. **What it cannot do is refused by name**: refined volumes, different layer counts, cell sizes by gap.
7. **A host whose StokesMesh is too old is told before anything starts.** The agent asks the program for its commands.

## What was measured

Friction in a 10 mm pipe with slow oil, against the exact answer (a 60 mm pipe less a 30 mm one, so the inlet drops out):

| Cells | Error at two or three sizes |
|---|---|
| `filled`, polyhedra | +0.1 % at 7,481 cells, +0.1 % at 41,643 |
| `filled`, tetrahedra | +10.3 % at 18,783, about 10 % at 0.8 mm, +11.1 % at 133,016 |
| `filled`, hexcore | +9.6 % at 129,081 |
| `gmsh`, tetrahedra | +4.5 % at 68,214 |
| `cfmesh_tet` | +1.3 % at 44,792 |

The error of irregular tetrahedra does not shrink with the cells. Gmsh's slower ways of improving them took it from 8.7 to
6.5 %, `Gauss pointLinear` gradients to 5.8 %, least squares made it 14 %. cfMesh's tetrahedra come from a regular lattice.
So it is the solver's gradients on such cells, not the shape of the mesh.

Time, eight layers, four slow cores: 0.99 M cells of `hexcore` in 16 s, 2.32 M tetrahedra in 20 s.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Write our own tetrahedral mesher | Keeping a given surface exactly is years of other people's work; HXT did 3.8 M cells in 16 s here. |
| A GPU | The steps left outside HXT take a few seconds for a million cells; there is little to gain. |
| Four meshers in the list | They differ in one word and share every setting. |
| Polyhedra only outside the cubes | Cells that wrap round a corner of the cubes are hollow there. Taking the dual of cubes and tetrahedra together has none. |

## Consequences

- Needs a StokesMesh newer than any FoamWin release so far, and Gmsh, which FoamWin has.
- **Tetrahedra should get gradients that suit them, or a warning when a run uses them.** Not done here; it concerns the
  existing Gmsh type as well.
- Checked on native Windows with a development build: meshed and solved with all four fills. Not checked: several thousand
  boundaries, more than 4 cores, more than 2.3 M cells, turbulent flow.
- Lattices with walls a few cells thick keep a few bad cells.

## Addendum: hexahedra from the walls (2026-12-27)

A fifth fill, `hexahedra`: the surface mesh is lined up with the part's edges so that its triangles pair up as squares
(`surface-remesh --quads`), and each square carries a stack of hexahedra. Cubes fill the inside, tetrahedra the gap. It has one
size on every boundary, because the squares lie on one grid, and one body, because the body behind a wall cannot have the same
squares; both are refused by name.

**It does not cure what tetrahedra do to the friction.** The pipe above reads 10.9 % high at 45,000 cells and 10.4 % at 96,000,
as with `hexcore`. Making the tetrahedra more even was tried in the mesher and changed next to nothing (average
non-orthogonality 20.6 to 19.6 degrees). Polyhedra stay the default. What it is for: cells that stand square on curved walls.

## Addendum: several bodies (2026-12-27)

A flow and its solids are filled together with `shared_faces`, as with the cfMesh types (`stokesmesh fill-bodies`). The
bodies' surfaces are joined with one sheet of triangles where two touch, made even as one, and each body is filled from its
own part of it. Both sides of a wall then have the same faces, with all four fills and with layers on either side.

- **`separate_bodies` is refused**: the faces always match here, so a second switch would say nothing.
- **The bodies have one fill, one base size and one layer count.** A boundary is named with its body for the tool.
- **The check takes a shared wall as a wall** (`stokesmesh check --regions-apart`). A thin layer in the flow meets a large
  cell in the solid at a steep angle. The solver couples the two through a boundary condition and never uses that angle, but
  it put the mesh over 70 degrees, and `fluid.py` then fell back to first-order energy convection. With `mesh_check: openfoam`
  that still happens.

Oil in a square duct through steel, hot on one side; about 32 W on fine meshes (ADR-0070's case), and hexahedra of cfMesh give
30.0 W with two layers and 31.7 to 31.9 W at half the cell size with six:

| Mesh, 2 mm cells | OpenFOAM's solver | Coupled solver |
|---|---|---|
| `poly_hexcore`, 2 layers | 28.7 W | 28.9 W |
| `poly_hexcore`, 5 layers from 0.1 mm | 31.5 W | 31.5 W |
| the same with first-order convection | 34.2 W | |
| `polyhedra`, 5 layers | 31.5 W | 31.7 W |
| `tetrahedra`, 5 layers | 33.0 W | |

**Not done:** a fill, a size or a layer count of its own for each body. **Not tested in Stokes:** more than three bodies, and
solids that touch each other; the tool by itself has meshed both.

## Addendum: gradients for tetrahedra (2026-12-27)

The tetrahedra's error above is the solver's, not the mesh's. `Gauss linear` takes a face's value where the line between two
cell centres crosses it; on tetrahedra that is off the face's middle in the same way at every cell size, and the gradient does
not converge (Syrakos et al., Physics of Fluids 29, 127103, 2017). Cases with a tenth of the cells tetrahedra or more now take
other gradients (`gradient_schemes`). Wall friction of the laminar pipe, against Poiseuille's:

| Mesh | Incompressible, before | now | `fluid` (energy on), before | now |
|---|---|---|---|---|
| `filled`, `hexcore` | +10.4 % | +3.0 % | +10.3 % | +6.0 % |
| `filled`, `tetrahedra` | +9 to +11 % | +3.5 % | | |
| cfMesh, tetrahedral | +1.3 % | +0.5 % | | |
| Gmsh | +4.5 % | +0.3 % | +12.6 % | +9.2 % |

- Incompressible: `Gauss pointLinear`, and `leastSquares` for the velocity. Least squares for the pressure makes it worse (16 %).
- `fluid` makes the pressure force from the faces' own differences, where `pointLinear` makes it worse (12 %): `Gauss linear`,
  and `leastSquares` for the velocity.
- A mesh over 70 degrees keeps the limited gradient it is known to be stable with. The coupled, GPU and adjoint solvers keep
  theirs: not measured.
- `solve.precheck` says what is left (`solve.tetrahedra`). Polyhedra stay the default: within 0.1 %.
- Not measured: turbulent flow.

## Addendum: a square outer box (2026-12-27)

For the flow round a body in a large box, cubes go right up to the box (`stokesmesh fill --square`) and only the space near the
body is filled with other cells. **It happens by itself** (`outer_box: cubes`) when the outside of the volume is a whole box square
to the axes that nothing touches (`stokes/mesh/outer_box.py`), no side of it has layers, and the host's StokesMesh has the
option, which its own help says (`mesh_fill_square` in the host record). Otherwise, and with `outer_box: surface`, the box is meshed
from its surface as before.

| Through Stokes: a 10 mm ball in 60 x 60 x 120 mm, 0.5 mm on the ball, 4 mm cubes, 4 layers | Before | Now |
|---|---|---|
| `poly_hexcore` | 531,408 cells | 26,289 |
| `hexcore` | 1,691,851 cells | 47,440 |

Most of that is a rule of ours that is not needed here: openings are given triangles as fine as the walls with layers, which is for
layers that end on them. In the tool alone, 3.9 million cells take 24 s (`hexcore`) and 36 s (`poly_hexcore`) on four cores, against
137 s for `cartesianMesh`, which keeps the squarer cells beside the body.

- **Not in the basis:** it follows from the geometry, which is, and an older host makes the same volume without it.
- **Not for** a body that stands on a side of the box, such as a car on the ground (StokesMesh issue 52), several bodies, or a
  surface that is wrapped or cleaned first.
