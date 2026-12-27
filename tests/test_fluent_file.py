"""Reading a Fluent mesh file (`stokes.mesh.fluent_file`) and handing it to OpenFOAM."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest

from stokes.mesh import fluent_file
from stokes.mesh.fluent_file import FluentFileError, FluentMesh, Patch
from stokes_agent import fluent_mesh
from tests.test_fluent_mesh import _bar

ZONES = {"water": [0, 1], "steel": [2, 3]}


def _file(tmp_path: Path) -> Path:
    """Four cubes in a row as a Fluent file: two of water, two of steel."""
    _bar(tmp_path / "case", 4, zones=ZONES)
    target = tmp_path / "bar.msh"
    fluent_mesh.write(
        fluent_mesh.read(tmp_path / "case"),
        target,
        types={"in": "velocity-inlet", "out": "pressure-outlet"},
        solids={"steel"},
    )
    return target


def _zones(mesh: FluentMesh) -> list[tuple[str, np.ndarray]]:
    return [(zone.name, zone.members) for zone in mesh.domains]


def _patches(mesh: FluentMesh) -> list[Patch]:
    return [
        Patch(zone.name, "wall" if zone.type == "wall" else "patch", zone.members)
        for zone in mesh.faces
        if (mesh.neighbour[zone.members] < 0).all()
    ]


def _volumes(mesh: fluent_mesh.FoamMesh) -> np.ndarray:
    """Each cell's volume from its faces; negative where a face is turned the wrong way."""
    out = np.zeros(mesh.cells)
    for face in range(mesh.offsets.size - 1):
        p = mesh.points[mesh.nodes[mesh.offsets[face] : mesh.offsets[face + 1]]]
        sixth = sum(float(np.dot(p[0], np.cross(p[i], p[i + 1]))) for i in range(1, len(p) - 1)) / 6
        out[mesh.owner[face]] += sixth
        if face < mesh.neighbour.size:
            out[mesh.neighbour[face]] -= sixth
    return out


def test_names_and_types_come_from_the_file(tmp_path: Path) -> None:
    mesh = fluent_file.read(_file(tmp_path))
    assert mesh.cells == 4
    assert {(z.name, z.type, z.members.size) for z in mesh.domains} == {
        ("water", "fluid", 2),
        ("steel", "solid", 2),
    }
    kinds = {z.name: z.type for z in mesh.faces}
    assert kinds["in"] == "velocity-inlet"
    assert kinds["out"] == "pressure-outlet"
    assert kinds["water-to-steel"] == "wall"


def test_openfoam_gets_the_same_mesh(tmp_path: Path) -> None:
    mesh = fluent_file.read(_file(tmp_path))
    for path, data in fluent_file.foam_files(mesh, _patches(mesh), 0.5, _zones(mesh)).items():
        (tmp_path / "back" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "back" / path).write_text(data)
    back = fluent_mesh.read(tmp_path / "back")
    assert _volumes(back) == pytest.approx([0.125] * 4)
    assert (back.owner[: back.neighbour.size] < back.neighbour).all()
    assert {name: len(cells) for name, cells in back.zones.items()} == {"water": 2, "steel": 2}
    assert sum(patch.size for patch in back.patches) == 18


def test_binary_sections_read_like_text(tmp_path: Path) -> None:
    """One tetrahedron, its points and faces in binary, with bytes that look like brackets."""
    points = struct.pack("<12d", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)
    rows = [(1, 3, 2), (1, 2, 4), (2, 3, 4), (1, 4, 3)]
    # The thumb of the right hand points to c0, so on the outside the points run inwards
    faces = b"".join(struct.pack("<5i", *reversed(row), 1, 0) for row in rows)
    path = tmp_path / "tet.msh"
    path.write_bytes(
        b'(0 "binary (tet")\n(2 3)\n(10 (0 1 4 0))\n(3010 (1 1 4 1 3)\n('
        + points
        + b")\nEnd of Binary Section   3010)\n(12 (0 1 1 0))\n(12 (2 1 1 1 2))\n(13 (0 1 4 0))\n"
        + b"(2013 (3 1 4 3 3)("
        + faces
        + b")\nEnd of Binary Section   2013)\n(39 (3 wall skin 1)())\n"
    )
    mesh = fluent_file.read(path)
    files = fluent_file.foam_files(mesh, _patches(mesh))
    for name, data in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(data)
    assert _volumes(fluent_mesh.read(tmp_path)) == pytest.approx([1 / 6])
    assert [z.name for z in mesh.faces] == ["skin"]


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda t: t[: len(t) // 2], "not closed"),
        (lambda t: t.replace("(2 3)", "(2 2)"), "two-dimensional"),
        (lambda t: "hello", "not a Fluent mesh"),
        (lambda t: t + "(58 (1 1 1 1)(\n))\n", "hanging"),
    ],
)
def test_a_bad_file_is_refused_in_words(tmp_path: Path, change: object, says: str) -> None:
    source = _file(tmp_path)
    source.write_text(change(source.read_text()))  # type: ignore[operator]
    with pytest.raises(FluentFileError, match=says):
        fluent_file.read(source)


def test_a_face_outside_every_boundary_is_refused(tmp_path: Path) -> None:
    mesh = fluent_file.read(_file(tmp_path))
    with pytest.raises(FluentFileError, match="exactly one boundary"):
        fluent_file.foam_files(mesh, _patches(mesh)[:-1])
