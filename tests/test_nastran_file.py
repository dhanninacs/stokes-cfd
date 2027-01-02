"""Reading a Nastran bulk data file (`stokes.mesh.nastran_file`), from the lines to a case."""

from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
import pytest

from stokes.api import Session
from stokes.mesh import fluent_file, nastran_file
from stokes.mesh.drivers import driver_for
from stokes.mesh.element_mesh import FaceSet, Volume, assemble
from stokes.mesh.fluent_file import FluentMesh, VolumeFileError
from stokes.mesh.model import SETTINGS_PATH
from stokes.mesh.nastran_file import NastranFileError
from stokes.mesh.snapshot import snapshot_for
from stokes.mesh.volume_file import read_bodies
from stokes_agent import fluent_mesh
from tests.nastran_block import write_block

SIZE = (0.04, 0.01, 0.01)
CUBE = np.array([[i, j, k] for k in (0, 1) for j, i in ((0, 0), (0, 1), (1, 1), (1, 0))], float)


def volumes(mesh: FluentMesh) -> np.ndarray:
    """Each cell's volume from its faces; right only when every normal leaves its owner."""
    out = np.zeros(mesh.cells)
    for face, (begin, end) in enumerate(itertools.pairwise(mesh.offsets)):
        ring = mesh.points[mesh.nodes[begin:end]]
        part = sum(
            float(np.dot(ring[0], np.cross(ring[n], ring[n + 1]))) for n in range(1, len(ring) - 1)
        )
        out[mesh.owner[face]] += part / 6
        if mesh.neighbour[face] >= 0:
            out[mesh.neighbour[face]] -= part / 6
    return out


@pytest.mark.parametrize("style", ["small", "large", "free"])
@pytest.mark.parametrize("prisms", [False, True])
def test_the_same_cells_volume_and_names_come_back(
    tmp_path: Path, style: str, prisms: bool
) -> None:
    write_block(tmp_path / "b.nas", (4, 2, 3), SIZE, style=style, prisms=prisms)
    mesh, notes = nastran_file.read(tmp_path / "b.nas")
    cells = 48 if prisms else 24
    assert (mesh.cells, notes) == (cells, ())
    assert volumes(mesh) == pytest.approx(np.full(cells, np.prod(SIZE) / cells), rel=1e-3)
    assert (mesh.owner[mesh.neighbour >= 0] < mesh.neighbour[mesh.neighbour >= 0]).all()
    found = {z.name: (z.type, z.members.size) for z in mesh.faces}
    assert found.pop("interior")[0] == "interior"
    assert found == {
        "inlet": ("velocity-inlet", 6),
        "outlet": ("pressure-outlet", 6),
        "walls": ("wall", 24 + (32 if prisms else 16)),
    }


@pytest.mark.parametrize("tool", ["ansa", "hypermesh", "femap", "patran"])
def test_names_are_read_from_each_programs_comments(tmp_path: Path, tool: str) -> None:
    write_block(tmp_path / "b.bdf", (2, 1, 2), SIZE, tool=tool, solid_from=1)
    ready = read_bodies(tmp_path / "b.bdf")
    assert [(b.name, b.kind, b.cells.size) for b in ready.bodies] == [
        ("water", "fluid", 2),
        ("steel", "solid", 2),
    ]
    assert {f.name for f in ready.bodies[0].faces if f.other < 0} == {"inlet", "outlet", "walls"}
    assert sum(f.faces.size for f in ready.bodies[0].faces if f.other == 1) == 2


def test_without_names_the_numbers_serve(tmp_path: Path) -> None:
    write_block(tmp_path / "b.nas", (2, 1, 1), SIZE, tool="")
    body = read_bodies(tmp_path / "b.nas").bodies[0]
    assert body.name == "body_1"
    assert {(f.name, f.type) for f in body.faces} == {(f"boundary_{n}", "named") for n in (3, 4, 5)}


def test_it_runs_on_its_own_cells(tmp_path: Path) -> None:
    pytest.importorskip("OCP")
    write_block(tmp_path / "duct.nas", (4, 2, 4), (40.0, 10.0, 10.0), solid_from=2)
    session = Session()
    session.execute("project.new", name="t", path=str(tmp_path / "t.stokes"))
    group = session.execute("geometry.import", path=str(tmp_path / "duct.nas"), wait=True)
    made = session.execute("mesh.use_zones", node=group["id"])
    assert [(r["name"], r["kind"]) for r in made["regions"]] == [
        ("water", "fluid"),
        ("steel", "solid"),
    ]
    assert made["cells"] == 32 and made["undecided"] == []
    snap = snapshot_for(session, session.require_project().get(SETTINGS_PATH))
    for path, text in driver_for("file").write(snap).items():
        (tmp_path / "case" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "case" / path).write_text(text)
    mesh = fluent_mesh.read(tmp_path / "case")
    assert mesh.cells == 32
    assert np.ptp(mesh.points, axis=0) == pytest.approx(SIZE), "millimetres unless told"


def test_odd_numbers_second_order_and_stray_shells(tmp_path: Path) -> None:
    """A tetrahedron of ten points with exponents that have no E, beside a shell on nothing."""
    deck = """$ bulk data only, and tabs
GRID*                  1                               0              0.
*                     0.
GRID\t2\t\t1.+1\t0.0\t0.0
GRID           3              0.    1.D1      0.
GRID,4,,0.,0.,.1+2
GRID           5              5.      0.      0.
GRID           6              9.      9.      9.
CTETRA         1       7       1       2       3       4       5       5+
+              5       5       5       5
CTRIA3         2       8       1       2       3
CTRIA3         3       9       1       2       6
"""
    (tmp_path / "t.nas").write_text(deck)
    mesh, notes = nastran_file.read(tmp_path / "t.nas")
    assert volumes(mesh) == pytest.approx([1000 / 6])
    assert len(mesh.points) == 4
    assert {z.name: z.members.size for z in mesh.faces} == {"boundary_8": 1, "unnamed": 3}
    assert len(notes) == 2 and notes[0].startswith("1 shell")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (("GRID           2        ", "GRID           2       5"), "coordinate system"),
        (("CTETRA         1       7       1", "CTETRA         1       7       9"), "not in the"),
        (("CTETRA         1       7       1", "CTETRA         1       7       2"), "twice"),
        (("GRID           2", "GRID           1"), "same number"),
        (("      1.", "     one"), "not written in numbers"),
        (("CTETRA ", "CTRIA3 "), "surface mesh"),
        (("GRID           1", "INCLUDE 'a'\nGRID           1"), "includes another"),
        (("GRID           1", "\0"), "no lines of text"),
        (("GRID           4              0.      0.      1.", ""), "not in the file"),
        (("GRID           4              0.      0.      1.",
          "GRID           4              0.      1.      0."), "no volume"),
    ],
)  # fmt: skip
def test_what_cannot_be_read_says_why(tmp_path: Path, change: tuple[str, str], why: str) -> None:
    deck = """GRID           1              0.      0.      0.
GRID           2              1.      0.      0.
GRID           3              0.      1.      0.
GRID           4              0.      0.      1.
CTETRA         1       7       1       2       3       4
"""
    source = tmp_path / "t.nas"
    source.write_text(deck)
    assert nastran_file.read(source)[0].cells == 1
    assert change[0] in deck
    source.write_text(deck.replace(change[0], change[1], 1))
    with pytest.raises(VolumeFileError, match=why):
        nastran_file.read(source)


def test_a_large_field_that_is_too_long_is_refused(tmp_path: Path) -> None:
    (tmp_path / "t.nas").write_text("GRID,1,,0.12345678901234567,0.,0.\n")
    with pytest.raises(NastranFileError, match="longer than 16"):
        nastran_file.read(tmp_path / "t.nas")


@pytest.mark.parametrize("inwards", [False, True])
@pytest.mark.parametrize("corners", [4, 5, 6, 8])
def test_every_shape_however_it_is_turned(corners: int, inwards: bool) -> None:
    """Each shape inside the unit cube, and mirrored, which turns its order round."""
    pick = {4: [0, 1, 3, 4], 5: [0, 1, 2, 3, 4], 6: [0, 1, 3, 4, 5, 7], 8: list(range(8))}[corners]
    size = {4: 1 / 6, 5: 1 / 3, 6: 1 / 2, 8: 1.0}[corners]
    points = CUBE * (1, 1, -1) if inwards else CUBE
    cells = [(np.array([pick]), np.array([0]))]
    mesh, lost = assemble(points, cells, [Volume("a", "fluid")], [])
    assert volumes(mesh) == pytest.approx([size])
    assert lost == 0 and len(mesh.points) == corners


def test_a_face_between_three_cells_is_refused() -> None:
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 2], [0, 0, 3]], float)
    cells = [(np.array([[0, 1, 2, 3], [0, 1, 2, 4], [0, 1, 2, 5]]), np.zeros(3, int))]
    with pytest.raises(VolumeFileError, match="more than two"):
        assemble(points, cells, [Volume("a", "fluid")], [])


def test_a_sheet_inside_a_flow_is_a_wall_on_both_sides() -> None:
    points = np.concatenate([CUBE, CUBE[4:] + np.array([0, 0, 1])])
    cells = [(np.array([list(range(8)), list(range(4, 12))]), np.zeros(2, int))]
    sheet = FaceSet("baffle", np.array([[4, 5, 6, 7]]))
    mesh, _ = assemble(points, cells, [Volume("a", "fluid")], [sheet])
    body = fluent_file.bodies(mesh).bodies[0]
    assert {f.name: f.faces.size for f in body.faces} == {"baffle": 2, "unnamed": 10}
