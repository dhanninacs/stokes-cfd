"""The Fluent mesh Stokes writes itself (`stokes_agent.fluent_mesh`): read back by VTK, which shares
no code with it, and by a small parser of the published format."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes_agent import fluent_mesh
from stokes_agent.export import ExportCancelled
from stokes_agent.fluent_mesh import FluentMeshError

HEAD = "FoamFile\n{{\n    format      {form};\n    class       {kind};\n}}\n// a comment (1 2)\n\n"


def _bar(case: Path, cells: int, *, ends: str = "patch", zones: dict[str, list[int]]) -> None:
    """A row of unit cubes along x as OpenFOAM writes it, with its ends as patches."""
    points = [(i, j, k) for i in range(cells + 1) for j in (0, 1) for k in (0, 1)]

    def at(i: int, j: int, k: int) -> int:
        return 4 * i + 2 * j + k

    def across(i: int) -> list[int]:  # turned towards +x
        return [at(i, 0, 0), at(i, 1, 0), at(i, 1, 1), at(i, 0, 1)]

    faces = [across(i) for i in range(1, cells)]
    owner = list(range(cells - 1))
    neighbour = [i + 1 for i in owner]
    faces += [across(0)[::-1], across(cells)]
    owner += [0, cells - 1]
    for i in range(cells):
        a, b = i, i + 1
        faces += [
            [at(a, 0, 0), at(b, 0, 0), at(b, 0, 1), at(a, 0, 1)],
            [at(a, 1, 0), at(a, 1, 1), at(b, 1, 1), at(b, 1, 0)],
            [at(a, 0, 0), at(a, 1, 0), at(b, 1, 0), at(b, 0, 0)],
            [at(a, 0, 1), at(b, 0, 1), at(b, 1, 1), at(a, 1, 1)],
        ]
        owner += [i] * 4
    mesh = case / "constant" / "polyMesh"
    mesh.mkdir(parents=True)

    def save(name: str, kind: str, rows: list[str]) -> None:
        text = (
            HEAD.format(form="ascii", kind=kind) + f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n"
        )
        (mesh / name).write_text(text)

    save("points", "vectorField", [f"({x} {y} {z})" for x, y, z in points])
    save("faces", "faceList", [f"4({' '.join(map(str, f))})" for f in faces])
    save("owner", "labelList", [str(x) for x in owner])
    save("neighbour", "labelList", [str(x) for x in neighbour])
    start, rows = cells - 1, []
    for name, size, other in (("Inlet A", 1, "out"), ("out", 1, "in"), ("sides", 4 * cells, "")):
        kind = ends if other else "wall"
        partner = f" neighbourPatch {'out' if name != 'out' else 'in'};" if ends == "cyclic" else ""
        word = "in" if name == "Inlet A" else name
        rows.append(f"{word} {{ type {kind};{partner} nFaces {size}; startFace {start}; }}")
        start += size
    save("boundary", "polyBoundaryMesh", rows)
    if zones:
        held = [
            f"{name} {{ type cellZone; cellLabels List<label> "
            f"{len(c)} ({' '.join(map(str, c))}); }}"
            for name, c in zones.items()
        ]
        save("cellZones", "regIOobject", held)


def _sections(path: Path) -> dict[str, Any]:  # Any: parsed text
    text = path.read_text()
    names = {
        int(number): (kind, name)
        for number, kind, name in re.findall(r"\(45 \((\d+) (\S+) (\S+)\)\(\)\)", text)
    }
    cells = {
        names[int(z, 16)][1]: (int(a, 16), int(b, 16), int(t, 16))
        for z, a, b, t in re.findall(r"\(12 \(([1-9a-f]\w*) (\w+) (\w+) 1 (\w+)\)", text)
    }
    faces = {}
    for z, a, b, kind, shape, body in re.findall(
        r"\(13 \(([1-9a-f]\w*) (\w+) (\w+) (\w+) (\w+)\)\(\n(.*?)\n\)\)", text, re.DOTALL
    ):
        rows = [[int(x, 16) for x in row.split()] for row in body.splitlines()]
        assert len(rows) == int(b, 16) - int(a, 16) + 1
        faces[names[int(z, 16)][1]] = (int(kind, 16), int(shape, 16), rows)
    return {"names": names, "cells": cells, "faces": faces, "text": text}


def test_domains_keep_their_names_and_share_one_wall(tmp_path: Path) -> None:
    """Three bodies in a row: a flow, a porous block in it and a solid. Cells of one domain that
    are apart in the mesh stand together in the file."""
    _bar(tmp_path, 6, zones={"Water_Jacket": [0, 1, 3], "core_1": [2], "steel": [4, 5]})
    target = tmp_path / "mesh.msh"
    made = fluent_mesh.write(
        fluent_mesh.read(tmp_path),
        target,
        types={"in": "velocity-inlet", "out": "pressure-outlet"},
        solids={"steel"},
    )
    assert made.domains == {"Water_Jacket": "water_jacket", "steel": "steel", "core_1": "core_1"}
    held = _sections(target)
    kinds = {name: kind for kind, name in held["names"].values()}
    assert kinds["water_jacket"] == kinds["core_1"] == "fluid" and kinds["steel"] == "solid"
    assert held["cells"] == {"water_jacket": (1, 3, 4), "steel": (4, 5, 4), "core_1": (6, 6, 4)}
    faces = held["faces"]
    kind, _shape, rows = faces["water_jacket-to-steel"]
    assert kind == 3 and len(rows) == 1 and sorted(rows[0][-2:]) == [3, 4], "one wall, both sides"
    assert faces["water_jacket-to-core_1"][0] == 2, "two flows: no wall between them"
    assert len(faces["water_jacket-to-core_1"][2]) == 2
    assert faces["in"][0] == 10 and faces["out"][0] == 5 and faces["sides"][0] == 3
    assert sum(len(f[2]) for f in faces.values()) == 5 + 2 + 24


def test_vtk_reads_the_same_volume_from_it(tmp_path: Path) -> None:
    """A volume above zero in VTK means the faces turn the way Fluent files have them."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkFiltersVerdict import vtkCellSizeFilter
    from vtkmodules.vtkIOGeometry import vtkFLUENTReader

    _bar(tmp_path, 5, zones={"water": [0, 1, 2], "steel": [3, 4]})
    target = tmp_path / "mesh.msh"
    fluent_mesh.write(fluent_mesh.read(tmp_path), target, types={}, solids={"steel"})
    reader = vtkFLUENTReader()
    reader.SetFileName(str(target))
    reader.Update()
    out = reader.GetOutput()
    volumes = []
    for index in range(2):
        size = vtkCellSizeFilter()
        size.SetInputData(out.GetBlock(index))
        size.Update()
        cells = size.GetOutput().GetCellData()
        volumes.append(vtk_to_numpy(cells.GetArray("Volume")).round(12).tolist())
    assert volumes == [[1.0] * 3, [1.0] * 2]


def test_outer_faces_may_have_a_neighbour_of_minus_one(tmp_path: Path) -> None:
    """The cfMesh programs write `neighbour` with an entry for every face."""
    _bar(tmp_path, 3, zones={})
    path = tmp_path / "constant" / "polyMesh" / "neighbour"
    short = fluent_mesh.read(tmp_path)
    text = path.read_text()
    path.write_text(text.replace("2\n(\n1\n2\n)", "16\n(\n1\n2\n" + "-1\n" * 14 + ")"))
    assert path.read_text() != text
    long = fluent_mesh.read(tmp_path)
    assert long.neighbour.tolist() == short.neighbour.tolist() == [1, 2]


def test_a_mesh_of_one_body_has_the_name_given(tmp_path: Path) -> None:
    _bar(tmp_path, 2, zones={})
    made = fluent_mesh.write(
        fluent_mesh.read(tmp_path), tmp_path / "m.msh", types={}, solids=set(), rest="oil"
    )
    assert made.domains == {"oil": "oil"} and made.zones["interior-oil"] == "interior"


def test_periodic_sides_are_paired_and_a_sheet_is_not(tmp_path: Path) -> None:
    _bar(tmp_path / "a", 3, ends="cyclic", zones={})
    target = tmp_path / "a.msh"
    made = fluent_mesh.write(fluent_mesh.read(tmp_path / "a"), target, types={}, solids=set())
    assert made.zones["in"] == "periodic" and made.zones["out"] == "shadow"
    assert re.search(r"\(18 \(1 1 4 5\)\(\n3 4\n\)\)", target.read_text())

    mesh = fluent_mesh.read(tmp_path / "a")
    mesh.points = mesh.points * np.array([1e-9, 1.0, 1.0])  # both sides now lie at the same place
    made = fluent_mesh.write(mesh, tmp_path / "b.msh", types={}, solids=set())
    assert made.zones["in"] == made.zones["out"] == "interface"


def test_sides_whose_faces_do_not_match_are_an_interface(tmp_path: Path) -> None:
    _bar(tmp_path, 4, zones={"in": [0, 1], "metal": [2, 3]})
    boundary = tmp_path / "constant" / "polyMesh" / "boundary"
    boundary.write_text(boundary.read_text().replace("out {", "in_to_metal {"))
    made = fluent_mesh.write(
        fluent_mesh.read(tmp_path), tmp_path / "m.msh", types={}, solids={"metal"}
    )
    assert made.zones["in_to_metal"] == "interface"


def test_every_shape_of_cell_is_told_by_its_faces() -> None:
    def shape(*sides: int) -> int:
        offsets = np.concatenate([[0], np.cumsum(sides)])
        mesh = fluent_mesh.FoamMesh(
            points=np.zeros((9, 3)),
            nodes=np.zeros(sum(sides), dtype=np.int64),
            offsets=offsets,
            owner=np.zeros(len(sides), dtype=np.int64),
            neighbour=np.zeros(0, dtype=np.int64),
            patches=[],
            cells=1,
        )
        return int(fluent_mesh.cell_shapes(mesh)[0])

    assert shape(3, 3, 3, 3) == 2 and shape(4, 4, 4, 4, 4, 4) == 4
    assert shape(3, 3, 3, 3, 4) == 5 and shape(3, 3, 4, 4, 4) == 6
    assert shape(4, 4, 4, 4, 4, 4, 4, 4, 4) == 7 and shape(5, 5, 4, 4, 4, 4, 4) == 7


@pytest.mark.parametrize(
    ("name", "old", "new", "said"),
    [
        ("points", "ascii", "binary", "binary"),
        ("faces", "4(", "9(", "not one"),
        ("owner", "\n0\n", "\n-3\n", "not in the mesh"),
        ("owner", "\n0\n", "\nx\n", "not a number"),
        ("neighbour", "(\n1", "(\n1 1", "as many"),
        ("boundary", "startFace 3", "startFace 2", "follow"),
        ("faces", "4(4 6 7 5)", "4(4 6 7 99)", "not in the mesh"),
    ],
)
def test_a_mesh_that_is_not_sound_is_refused(
    name: str, old: str, new: str, said: str, tmp_path: Path
) -> None:
    _bar(tmp_path, 3, zones={})
    path = tmp_path / "constant" / "polyMesh" / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    with pytest.raises(FluentMeshError, match=said):
        fluent_mesh.read(tmp_path)


def test_a_cancel_stops_it(tmp_path: Path) -> None:
    _bar(tmp_path, 3, zones={})
    with pytest.raises(ExportCancelled):
        fluent_mesh.write(
            fluent_mesh.read(tmp_path),
            tmp_path / "m.msh",
            types={},
            solids=set(),
            stop=lambda: True,
        )


def test_names_follow_fluents_rules() -> None:
    taken: set[str] = set()
    names = ["Inlet A", "inlet a", "2nd", "ä", "a" * 90, "Wall_1.b"]
    given = [fluent_mesh.zone_name(name, taken) for name in names]
    assert given[:4] == ["inlet-a", "inlet-a-2", "z-2nd", "zone"] and given[5] == "wall_1.b"
    assert len(given[4]) == 60 and all(re.fullmatch(r"[a-z_][a-z0-9_.+\-]*", n) for n in given)
