"""Reading a CGNS file (`stokes.mesh.cgns_file`), from its nodes to a case."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import h5py
import numpy as np
import pytest

from stokes.api import Session
from stokes.geometry.readers import read_mesh
from stokes.mesh import cgns_file, cgns_tree, volume_file
from stokes.mesh.cgns_tree import CgnsFileError
from stokes.mesh.drivers import driver_for
from stokes.mesh.fluent_file import Bodies, FluentMesh
from stokes.mesh.model import SETTINGS_PATH
from stokes.mesh.snapshot import snapshot_for
from stokes_agent import fluent_mesh
from tests.cgns_block import (
    Box,
    base,
    condition,
    coordinates,
    elements,
    node,
    write_block,
    zone,
)
from tests.test_nastran_file import volumes

SIZE = (0.04, 0.01, 0.01)
SHAPE = (4, 2, 3)
NAMED = {"inlet": ("velocity-inlet", 6), "outlet": ("pressure-outlet", 6), "walls": ("wall", 40)}


def named(mesh: FluentMesh) -> dict[str, tuple[str, int]]:
    return {z.name: (z.type, z.members.size) for z in mesh.faces if z.name != "interior"}


def good(mesh: FluentMesh, cells: int, whole: float = float(np.prod(SIZE))) -> None:
    """Every normal leaves its owner, and the cells fill the box between them."""
    found = volumes(mesh)
    assert mesh.cells == cells and (found > 0).all()
    assert found.sum() == pytest.approx(whole)
    inner = mesh.neighbour >= 0
    assert (mesh.owner[inner] < mesh.neighbour[inner]).all()


def made(path: Path, build: Callable[[Any], None]) -> Path:  # Any: h5py's groups
    with h5py.File(path, "w") as file:
        build(base(file))
    return path


def test_plain_elements_with_their_names_and_types(tmp_path: Path) -> None:
    write_block(tmp_path / "b.cgns", SHAPE, SIZE)
    mesh, notes = cgns_file.read(tmp_path / "b.cgns")
    good(mesh, 24)
    assert notes == () and named(mesh) == NAMED
    assert [(d.name, d.type) for d in mesh.domains] == [("water", "fluid")]


def polyhedra(top: Any, *, cells: bool, old: bool, turned: bool) -> None:
    box = Box(SHAPE, SIZE)
    faces, both = box.faces()
    order = np.argsort(both[1] == 0, kind="stable")
    faces, both = faces[order], both[:, order]
    here = zone(top, "water", box)
    count, total = len(faces), len(box.cells)
    flat, starts = faces.ravel(), np.arange(0, 4 * count + 1, 4)
    if old:
        flat, starts = np.insert(faces, 0, 4, axis=1).ravel(), None
    held = elements(here, "faces", 22, 1, flat, starts, last=count)
    if cells:
        refs = [
            (1 - 2 * int(side) if not turned else 2 * int(side) - 1) * (face + 1)
            for cell in range(1, total + 1)
            for side, face in zip(*np.nonzero(both == cell), strict=True)
        ]
        flat, starts = np.array(refs), np.arange(0, 6 * total + 1, 6)
        if old:
            flat, starts = np.insert(flat.reshape(-1, 6), 0, 6, axis=1).ravel(), None
        elements(here, "cells", 23, count + 1, flat, starts, last=count + total)
    else:
        parents = np.where(both > 0, both + count, 0)
        node(held, "ParentElements", "DataArray_t", parents.astype("i4"))
    middle = box.points[faces - 1].mean(axis=1)
    out = np.flatnonzero(both[1] == 0)
    for name, rows in (
        ("inlet", out[middle[out, 0] < 1e-9]),
        ("outlet", out[middle[out, 0] > SIZE[0] - 1e-9]),
    ):
        condition(here, name, "Null", "PointList", rows[None] + 1, "FaceCenter")
    rest = out[(middle[out, 0] > 1e-9) & (middle[out, 0] < SIZE[0] - 1e-9)]
    condition(here, "walls", "BCWallViscous", "ElementList", rest[None] + 1)


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("cells", [False, True])
def test_polyhedra_however_their_faces_are_signed(
    tmp_path: Path, cells: bool, old: bool, turned: bool
) -> None:
    source = made(
        tmp_path / "p.cgns", lambda top: polyhedra(top, cells=cells, old=old, turned=turned)
    )
    mesh, _ = cgns_file.read(source)
    good(mesh, 24)
    assert named(mesh) == NAMED


def test_mixed_elements_and_boundaries_given_by_their_points(tmp_path: Path) -> None:
    """A cell of eight corners beside two of six, in one list without starts as older files are."""
    box = Box((2, 1, 1), (2.0, 1.0, 1.0))
    one, two = box.cells
    wedges = [[two[k] for k in pick] for pick in ((0, 1, 2, 4, 5, 6), (0, 2, 3, 4, 6, 7))]
    flat = np.concatenate([[17, *one], *([14, *w] for w in wedges)])

    def build(top: Any) -> None:
        here = zone(top, "air", box)
        here[" data"][1] = 3
        elements(here, "all", 20, 1, flat, last=3)
        ends = np.flatnonzero(box.points[:, 0] == 0) + 1
        condition(here, "way_in", "BCInflowSubsonic", "PointList", ends[None])
        condition(here, "far", "BCOutflow", "PointList", box.side("x1").reshape(1, -1))

    mesh, _ = cgns_file.read(made(tmp_path / "m.cgns", build))
    good(mesh, 3, 2.0)
    assert named(mesh) == {
        "way_in": ("velocity-inlet", 1),
        "far": ("pressure-outlet", 1),
        "unnamed": ("named", 10),
    }


def test_a_family_names_a_boundary_and_says_its_type(tmp_path: Path) -> None:
    """Gmsh keeps the name a person gave under a family of its own, and lists volumes too."""
    box = Box(SHAPE, SIZE)

    def build(top: Any) -> None:
        under = node(top, "S_1", "Family_t")
        node(under, "sheet_a", "FamilyName_t", "sheet_a")
        says = node(top, "hot", "Family_t")
        node(says, "FamilyBC", "FamilyBC_t", "BCSymmetryPlane")
        here = zone(top, "part_0", box)
        elements(here, "cells", 17, 1, box.cells)
        elements(here, "a", 7, 25, box.side("x0"))
        elements(here, "b", 7, 31, box.side("x1"))
        for name, kind, span, family in (
            ("one", "FamilySpecified", (25, 30), "S_1"),
            ("two", "FamilySpecified", (31, 36), "hot"),
            ("three", "FamilySpecified", (1, 12), "solid_block"),
        ):
            rows = np.array(span)[:, None]
            condition(here, name, kind, "PointRange", rows, "CellCenter", family)

    ready = volume_file.read_bodies(made(tmp_path / "f.cgns", build))
    assert {(b.name, b.kind, b.cells.size) for b in ready.bodies} == {
        ("part_0", "fluid", 12),
        ("solid_block", "solid", 12),
    }
    found = {f.name: f.type for b in ready.bodies for f in b.faces}
    assert found["sheet_a"] == "named" and found["hot"] == "symmetry"


@pytest.mark.parametrize("said", ["", "air"])
def test_the_bodies_within_one_zone(tmp_path: Path, said: str) -> None:
    """Sets of cells by name are bodies; a set of faces kept the same way is not one."""

    def regions(here: Any) -> None:
        for name, cells, dims in (
            ("air", (1, 12), 3),
            ("fin_solid", (13, 24), 3),
            ("x", (1, 4), 2),
        ):
            held = node(here, name, "ZoneSubRegion_t", np.array([dims], "i4"))
            node(held, "GridLocation", "GridLocation_t", "CellCenter")
            node(held, "PointList", "IndexArray_t", np.arange(cells[0], cells[1] + 1)[None])
            if name == said:
                node(held, "Kind", "Descriptor_t", "solid" if name == "air" else "fluid")

    ready = volume_file.read_bodies(_spoilt(tmp_path, regions))
    assert [(b.name, b.kind, b.cells.size) for b in ready.bodies] == [
        ("air", "solid" if said else "fluid", 12),
        ("fin_solid", "solid", 12),
    ]


def blocks(top: Any, turn: list[int], *, periodic: bool = False, place: float = 0.02) -> None:
    """Two regular blocks end to end, the second with its directions in the order ``turn`` says."""
    near, far = (Box((2, 2, 3), (0.02, 0.01, 0.01), x0) for x0 in (0.0, place))
    axes = np.abs(turn) - 1
    sizes = [near.n + 1, np.empty(3, int)]
    sizes[1][axes] = near.n + 1
    grid = far.points.reshape(4, 3, 3, 3)  # k, j, i, xyz
    for axis, way in enumerate(turn):
        if way < 0:
            grid = np.flip(grid, 2 - axis)
    back = np.argsort(axes)  # direction of the first block that each of the second's runs along
    grid = grid.transpose(*[2 - back[2 - n] for n in range(3)], 3)
    both = (near.points.reshape(4, 3, 3, 3), grid)
    for index, (points, size) in enumerate(zip(both, sizes, strict=True)):
        made_ = node(top, f"block_{index}", "Zone_t", np.stack([size, size - 1, 0 * size]))
        node(made_, "ZoneType", "ZoneType_t", "Structured")
        coordinates(made_, points.reshape(-1, 3), tuple(size[::-1]))
    begin, end = np.array([3, 1, 1]), np.array([3, 3, 4])
    donor = np.empty((2, 3), int)
    for axis, way in enumerate(turn):
        full = sizes[1][axes[axis]]
        # The second block's first plane is the first one's last
        ends = (1, 1) if axis == 0 else (begin[axis], end[axis])
        donor[:, axes[axis]] = ends if way > 0 else [full + 1 - e for e in ends]
    joints = node(top["block_0"], "ZoneGridConnectivity", "ZoneGridConnectivity_t")
    joint = node(joints, "joint", "GridConnectivity1to1_t", "block 1")
    node(joint, "PointRange", "IndexRange_t", np.stack([begin, end]))
    node(joint, "PointRangeDonor", "IndexRange_t", donor)
    node(joint, "Transform", "int[IndexDimension]", np.array(turn, "i4"))
    if periodic:
        under = node(joint, "GridConnectivityProperty", "GridConnectivityProperty_t")
        node(under, "Periodic", "Periodic_t")
    condition(top["block_0"], "inlet", "BCInflow", "PointRange", [[1, 1, 1], [1, 3, 4]])
    condition(
        top["block_0"], "walls", "BCWall", "PointRange", [[1, 1, 1], [2, 1, 3]], "JFaceCenter"
    )


@pytest.mark.parametrize(
    "turn", [[1, 2, 3], [-1, -2, 3], [2, 3, 1], [3, -2, 1], [-3, 1, -2], [-2, 1, 3]]
)
def test_regular_blocks_meet_however_they_are_turned(tmp_path: Path, turn: list[int]) -> None:
    mesh, _ = cgns_file.read(made(tmp_path / "s.cgns", lambda top: blocks(top, turn)))
    good(mesh, 24)
    assert len(mesh.points) == 5 * 3 * 4
    found = named(mesh)
    assert found["inlet"] == ("velocity-inlet", 6) and found["walls"] == ("wall", 6)
    assert found["block_0_to_block_1"] == ("interior", 6)
    ready = volume_file.fluent_file.bodies(mesh)
    assert [b.cells.size for b in ready.bodies] == [24], "one flow"


def test_a_periodic_pair_is_not_a_joint(tmp_path: Path) -> None:
    source = made(
        tmp_path / "s.cgns", lambda top: blocks(top, [1, 2, 3], periodic=True, place=0.05)
    )
    mesh, notes = cgns_file.read(source)
    assert len(mesh.points) == 72 and len(notes) == 1 and "periodic pair" in notes[0]


def two_zones(top: Any, key: str, kind: str = "Abutting1to1") -> None:
    near, far = Box((2, 2, 3), (0.02, 0.01, 0.01)), Box((2, 2, 3), (0.02, 0.01, 0.01), 0.02)
    for name, box, side in (("near", near, "x1"), ("far", far, "x0")):
        here = zone(top, name, box)
        elements(here, "cells", 17, 1, box.cells)
        elements(here, "side", 7, 13, box.side(side))
    joints = node(top["near"], "ZoneGridConnectivity", "ZoneGridConnectivity_t")
    joint = node(joints, "joint", "GridConnectivity_t", "far")
    node(joint, "GridConnectivityType", "GridConnectivityType_t", kind)
    here, there = np.arange(13, 19), np.arange(13, 19)
    if key == "points":
        here, there = np.unique(near.side("x1")), np.unique(far.side("x0"))
    else:
        node(joint, "GridLocation", "GridLocation_t", "FaceCenter")
    node(joint, "PointList", "IndexArray_t", here[None])
    node(joint, "PointListDonor", "IndexArray_t", there[None])


@pytest.mark.parametrize("key", ["points", "faces"])
def test_zones_of_elements_joined_point_to_point(tmp_path: Path, key: str) -> None:
    mesh, _ = cgns_file.read(made(tmp_path / "j.cgns", lambda top: two_zones(top, key)))
    good(mesh, 24)
    assert len(mesh.points) == 60 and named(mesh)["far_to_near"] == ("interior", 6)


@pytest.mark.parametrize(("declared", "scale"), [("Millimeter", "mm"), ("", None)])
def test_the_files_own_unit(tmp_path: Path, declared: str, scale: str | None) -> None:
    source = tmp_path / "b.cgns"
    write_block(source, SHAPE, (40.0, 10.0, 10.0))
    if declared:
        words = ["Kilogram", declared, "Second", "Kelvin", "Degree"]
        with h5py.File(source, "a") as file:
            held = node(file["Base"], "DataClass", "DataClass_t", "Dimensional")
            assert held is not None
            text = "".join(w.ljust(32) for w in words)
            node(file["Base"], "DimensionalUnits", "DimensionalUnits_t", text)
    assert volume_file.declared_units(source) == scale


def test_a_file_without_a_unit_is_metres_and_says_so(tmp_path: Path) -> None:
    write_block(tmp_path / "b.cgns", SHAPE, SIZE)
    model = read_mesh(tmp_path / "b.cgns")
    assert model.units == "m" and "metres" in model.warnings[0]
    assert read_mesh(tmp_path / "b.cgns", units="mm").units == "mm"


def test_it_runs_on_its_own_cells(tmp_path: Path) -> None:
    pytest.importorskip("OCP")
    write_block(tmp_path / "duct.cgns", (4, 2, 4), SIZE)
    session = Session()
    session.execute("project.new", name="t", path=str(tmp_path / "t.stokes"))
    part = session.execute("geometry.import", path=str(tmp_path / "duct.cgns"), wait=True)
    made_ = session.execute("mesh.use_zones", node=part["id"])
    assert [(r["name"], r["kind"]) for r in made_["regions"]] == [("water", "fluid")]
    assert made_["cells"] == 32 and made_["undecided"] == []
    snap = snapshot_for(session, session.require_project().get(SETTINGS_PATH))
    for path, text in driver_for("file").write(snap).items():
        (tmp_path / "case" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "case" / path).write_text(text)
    mesh = fluent_mesh.read(tmp_path / "case")
    assert mesh.cells == 32
    assert np.ptp(mesh.points, axis=0) == pytest.approx(SIZE), "metres unless told"


# ------------------------------------------------------------------------------- what is refused


def _spoilt(tmp_path: Path, spoil: Callable[[Any], None]) -> Path:  # Any: the zone
    source = tmp_path / "b.cgns"
    write_block(source, SHAPE, SIZE)
    with h5py.File(source, "a") as file:
        spoil(file["Base/water"])
    return source


def _replaced(here: Any, at: str, value: Any, **kept: Any) -> None:
    del here[at][" data"]
    here[at].create_dataset(" data", data=value, **kept)


def _outside(here: Any, tmp_path: Path) -> None:
    held = here["GridCoordinates/CoordinateX"]
    del held[" data"]
    held.create_dataset(" data", (60,), "f8", external=[(str(tmp_path / "secret"), 0, 480)])


@pytest.mark.parametrize(
    ("spoil", "why"),
    [
        (lambda z, _: z.__setitem__("more", h5py.ExternalLink("other.cgns", "/Base")), "link"),
        (lambda z, _: z.__setitem__("more", h5py.SoftLink("/Base")), "link"),
        (lambda z, _: z["cells"].attrs.modify("type", np.bytes_("LK")), "another file"),
        (_outside, "another file"),
        (lambda z, _: _replaced(z, "GridCoordinates/CoordinateX", np.zeros(60), chunks=(60,),
                                scaleoffset=3), "packed in a way"),
        (lambda z, _: _replaced(z, "cells/ElementConnectivity", np.full(192, 99)), "point that is"),
        (lambda z, _: _replaced(z, "cells/ElementConnectivity", np.ones(191, int)), "cannot read"),
        (lambda z, _: _replaced(z, "cells", np.array([5, 0])), "cannot read"),
        (lambda z, _: _replaced(z, "cells/ElementRange", np.array([0, 2**60])), "no usable range"),
        (lambda z, _: _replaced(z, "ZoneBC/inlet/PointRange", [[1], [2**60]]), "larger than the"),
        (lambda z, _: z["GridCoordinates"].pop("CoordinateZ"), "x, y and z"),
        (lambda z, _: _replaced(z, "GridCoordinates/CoordinateX", np.zeros(90)), "ghost"),
        (lambda z, _: z.pop("cells"), "surface mesh"),
        (lambda z, _: z[" data"].__setitem__((1, 0), 25), "says it has 25"),
    ],
)  # fmt: skip
def test_what_cannot_be_read_says_why(
    tmp_path: Path, spoil: Callable[[Any, Path], None], why: str
) -> None:
    (tmp_path / "secret").write_bytes(b"\0" * 480)
    with pytest.raises(CgnsFileError, match=why):
        cgns_file.read(_spoilt(tmp_path, lambda z: spoil(z, tmp_path)))


def test_other_files_are_named_for_what_they_are(tmp_path: Path) -> None:
    source = tmp_path / "a.cgns"
    for held, why in (
        (b"xxxxADF Database Version A02011>", "adf2hdf"),
        (b"solid a\n", "not a CGNS file"),
        (b"\x89HDF\r\n\x1a\n" + b"\0" * 400, "damaged"),
    ):
        source.write_bytes(held)
        with pytest.raises(CgnsFileError, match=why):
            cgns_file.read(source)
    with h5py.File(source, "w") as file:
        base(file, (2, 2))
    with pytest.raises(CgnsFileError, match="two-dimensional"):
        cgns_file.read(source)


def test_zones_that_overlap_are_refused(tmp_path: Path) -> None:
    source = made(tmp_path / "o.cgns", lambda top: two_zones(top, "points", "Overset"))
    with pytest.raises(CgnsFileError, match="overlap"):
        cgns_file.read(source)


def test_a_small_file_that_claims_a_great_deal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_block(tmp_path / "b.cgns", SHAPE, SIZE)
    monkeypatch.setattr(cgns_tree, "MAX_VALUES_BYTES", 2000)
    with pytest.raises(CgnsFileError, match="more than Stokes reads"):
        cgns_file.read(tmp_path / "b.cgns")


def test_a_sheet_between_two_cells_of_one_flow_is_a_wall(tmp_path: Path) -> None:
    def sheet(here: Any) -> None:
        box = Box(SHAPE, SIZE)
        rows = box.cells[box.at[:, 0] == 1][:, [1, 2, 6, 5]]
        elements(here, "plate_faces", 7, 100, rows)
        condition(here, "plate", "BCWall", "PointRange", [[100], [105]], "FaceCenter")

    ready: Bodies = volume_file.read_bodies(_spoilt(tmp_path, sheet))
    assert {f.name: f.faces.size for f in ready.bodies[0].faces}["plate"] == 12
