"""The mesher catalogue: what Stokes can drive, and what it cannot yet (ADR-0024, T-143).

One entry per mesher, with ``built`` saying whether the driver exists. **A mesher that is not built
is listed rather than hidden**, and it carries the reason: a user who cannot find cfMesh in the list
will assume Stokes forgot it, while a user who reads "cfMesh waits for its OpenFOAM 14 build gate"
knows the answer and knows where it stands.

Standard library only, so importing this costs nothing at the ``import stokes.api`` budget.
"""

from __future__ import annotations

from dataclasses import dataclass

from stokes.mesh.errors import MeshInvalid


@dataclass(frozen=True)
class MesherSpec:
    """One mesher.

    ``domains`` is what it can mesh: ``("part", "box")`` for blockMesh, which builds a block
    either from
    a part's bounding box or from a box the user gives. A mesher with no entries cannot be
    chosen at all
    yet — it exists in the list to say so.
    """

    id: str
    label: str
    built: bool
    domains: tuple[str, ...]
    why: str
    #: The cell families the validated recipe produces (ADR-0032), from the closed set
    #: `structured-hexahedral`, `hex-dominant`, `tetrahedral`, `polyhedral`, `hexcore`,
    #: `poly-hexcore` - the Fluent Meshing vocabulary a user looks for. Empty for a mesher that is
    #: not built.
    output_structures: tuple[str, ...] = ()
    #: How `cores` is spent: `mpi` (ranks), `threads` (OpenMP) or `serial` (ignored).
    parallel: str = "serial"
    #: Whether this mesher grows boundary layers on walls. **False is said, never hidden**: a
    #: layer count set with blockMesh used to be dropped with no word, and the tetrahedral type
    #: refused only once Generate was pressed. A client shows `layers_why` when it is False.
    layers: bool = False
    #: Why a mesher cannot grow layers, in the user's words, naming the ones that can.
    layers_why: str = ""

    def to_json(self) -> dict[str, object]:
        """As a client reads it: id, label, built, domains, why, output_structures, parallel."""
        return {
            "id": self.id,
            "label": self.label,
            "built": self.built,
            "domains": list(self.domains),
            "why": self.why,
            "output_structures": list(self.output_structures),
            "parallel": self.parallel,
            "needs": list(mesher_needs(self.id)),
            "layers": self.layers,
            "layers_why": self.layers_why,
        }


#: Every mesher Stokes knows about, in the order the UI shows them.
MESHERS: tuple[MesherSpec, ...] = (
    # **`why` is not only for the unbuilt ones.** blockMesh is the one mesher that works, and
    # its limitation is the thing a user most needs told: it meshes the part's BOUNDING BOX in
    # one block, so a round body comes out a box and anything inside it cannot become a patch.
    # Measured on the demo pipe: 14,112 cells, every quality check perfect, `walls` absent and
    # 4,704 faces `unassigned` - and the panel said nothing about why. An empty `why` here is
    # why the owner asked "why does it turn into a duct?".
    MesherSpec(
        "blockmesh",
        "blockMesh",
        True,
        ("part", "box"),
        "meshes the bounding box in one block: a round part comes out a box, and faces inside it "
        "cannot become patches. Use snappyHexMesh for the shape itself.",
        ("structured-hexahedral",),
        "serial",
        layers=False,
        layers_why="blockMesh has no boundary-layer step: it fills a box with one block of cells. "
        "Choose snappyHexMesh, hex-dominant, poly-hexcore or polyhedral for layers.",
    ),
    # **Built, and the DEFAULT** (the owner, via claude-win2's 1045 message: "make snappyHexMesh
    # work and make it default so that any CAD that user loads is meshable, blockMesh is user
    # selectable"). `domains` is `("part", "enclosure")` - a body's own volume for internal flow, or
    # a wind-tunnel box around it for external - where blockMesh offers `("part", "box")`, its
    # bounding-box shortcut.
    MesherSpec(
        "snappy",
        "snappyHexMesh",
        True,
        ("part", "enclosure"),
        "follows the shape: the boundary patches are the part's own surfaces, so a round part "
        "stays round.",
        ("hex-dominant",),
        "mpi",
        layers=True,
    ),
    # **The cfMesh family and the poly-hexcore dual** (ADR-0032). Each meshes the inside of the
    # part's closed surface (`part` domain only, for now) and keeps the tag names as patches.
    # Measured on the Flanged pipe at the default sizes: cartesian 30 k cells in 8 s, tet 706 k
    # in 32 s, poly 191 k in 43 s, poly-hexcore 45 k in 9 s; every one passed checkMesh once the
    # patch types were written.
    MesherSpec(
        "cfmesh",
        "Hex-dominant (cfMesh cartesianMesh)",
        True,
        ("part",),
        "a Cartesian hex core trimmed to the shape, with polyhedra at the wall: few cells, "
        "excellent quality. Meshes a part's own volume.",
        ("hex-dominant",),
        "threads",
        layers=True,
    ),
    MesherSpec(
        "cfmesh_tet",
        "Tetrahedral (cfMesh tetMesh)",
        True,
        ("part",),
        "tetrahedra everywhere: follows any shape, but needs about ten times the cells of a "
        "hex-dominant mesh for the same size. Meshes a part's own volume.",
        ("tetrahedral",),
        "threads",
        # With StokesMesh (ADR-0070); a host without it is refused before the job starts.
        layers=True,
    ),
    MesherSpec(
        "cfmesh_poly",
        "Polyhedral (cfMesh pMesh)",
        True,
        ("part",),
        "polyhedral cells: fewer cells than tetrahedra for the same size, and well-behaved "
        "gradients. Meshes a part's own volume.",
        ("polyhedral",),
        "threads",
        layers=True,
    ),
    MesherSpec(
        "polyhex",
        "Poly-hexcore (cartesianMesh + polyDualMesh)",
        True,
        ("part",),
        "hexahedra in the core and polyhedra in the transitions and at the wall: the dual of a "
        "Cartesian mesh, layers included. Meshes a part's own volume.",
        ("poly-hexcore",),
        "threads",
        layers=True,
    ),
    # **One outline carried through** (ADR-0070): StokesMesh finds the direction, meshes the outline
    # in the plane and repeats it. Measured on a tilted pipe: hexahedra only, exact wall layers.
    MesherSpec(
        "swept",
        "Swept (StokesMesh)",
        True,
        ("part",),
        "hexahedra carried through a body whose outline is the same from one flat end to the "
        "other: ducts, pipes, plates. Few cells along the flow. Meshes a part's own volume.",
        ("structured-hexahedral",),
        "threads",
        layers=True,
    ),
    # **One grid, no cells cut** (ADR-0070): StokesMesh lays it on the planes of a square-edged body
    # or on an outline that has four corners, is round, or is a ring.
    MesherSpec(
        "structured",
        "Structured blocks (StokesMesh)",
        True,
        ("part",),
        "one regular grid of hexahedra, thin at the walls: for a body with square faces (ducts, "
        "enclosures, heat sinks), whose shape it keeps exactly, or a round, four-sided or "
        "ring-shaped outline carried through. A porous block inside gets regular cells of its own.",
        ("structured-hexahedral",),
        "serial",
        layers=True,
    ),
    # **Gmsh, as a separate program** (ADR-0043): a `.geo` script over the per-tag surfaces, then
    # `gmshToFoam`. Tetrahedra, with prism layers grown along the wall normals when layers are
    # asked for. Measured on the 20x10x10 mm duct and a 10 mm pipe; the layer limit at sharp
    # inside corners is in the driver's docstring.
    MesherSpec(
        "gmsh",
        "Tetrahedral + prism layers (Gmsh)",
        True,
        ("part",),
        "tetrahedra that follow any shape, with prism layers on the walls: every wall grows the "
        "same layers, and under layers each opening must be flat. Meshes a part's own volume.",
        ("tetrahedral",),
        "serial",
        layers=True,
    ),
    # **The surface mesh first** (ADR-0072): StokesMesh makes even triangles, keeps them as the
    # outside and fills the rest, with Gmsh's parallel mesher for the tetrahedra. Measured on a pipe
    # with 8 layers, four cores: 0.99 M cells in 16 s, 2.3 M tetrahedra in 20 s.
    MesherSpec(
        "filled",
        "Surface mesh, then fill (StokesMesh)",
        True,
        ("part",),
        "even triangles on the part first, which you can look at, then polyhedra, tetrahedra or "
        "cubes filled in from exactly those, with layers that slide along openings. Follows curved "
        "walls closely. Meshes a part's own volume.",
        ("poly-hexcore", "polyhedral", "hexcore", "tetrahedral", "hex-dominant"),
        "threads",
        layers=True,
    ),
    MesherSpec(
        "file",
        "Imported mesh",
        True,
        ("part",),
        "the cells of a Fluent, Nastran or CGNS file exactly as they are, with its own domains "
        "and boundaries. Sizes and layers are the file's.",
        ("as imported",),
        "serial",
        layers=False,
        layers_why="An imported mesh keeps the layers it was made with. Choose another mesher to "
        "grow new ones.",
    ),
)


def mesher(mesher_id: str) -> MesherSpec:
    """The spec for ``mesher_id``, or `MeshInvalid` naming the ones that exist."""
    for spec in MESHERS:
        if spec.id == mesher_id:
            return spec
    known = ", ".join(spec.id for spec in MESHERS)
    raise MeshInvalid(f"no mesher {mesher_id!r}; known: {known}")


def mesher_needs(mesher_id: str) -> tuple[str, ...]:
    """The programs a mesher runs beyond the ones every supported install has, in run order.

    Taken from the cfMesh and Gmsh drivers' own tables, so the names a host is asked about are the
    names the job will launch. blockMesh and snappyHexMesh ship with every install Stokes drives,
    so they need nothing extra. An unknown id gives nothing rather than an error: this is a
    question about a host, and `mesher()` is where a wrong id is refused.
    """
    if mesher_id == "gmsh":
        from stokes.mesh.drivers.gmsh import PROGRAMS

        return PROGRAMS
    if mesher_id == "filled":
        from stokes.mesh.drivers.filled import PROGRAMS as BOTH

        return BOTH
    from stokes.mesh.drivers.cfmesh import VOLUME_STEPS

    return VOLUME_STEPS.get(mesher_id, ())


def grows_layers(mesher_id: str) -> bool:
    """Whether ``mesher_id`` grows boundary layers; an unknown id does not."""
    return any(spec.id == mesher_id and spec.layers for spec in MESHERS)


def meshers_json() -> list[dict[str, object]]:
    """The catalogue as a client reads it."""
    return [spec.to_json() for spec in MESHERS]
