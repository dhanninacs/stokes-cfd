"""A part turned to the grid with what is placed about it (`stokes.mesh.turned`): pure."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pytest

from stokes.geometry.export import Solid, ascii_stl_text
from stokes.mesh import turned as module
from stokes.mesh.controls import ALIGNED_FILE, with_finish
from stokes.mesh.drivers import cfmesh
from stokes.mesh.edge_sizes import SIZES_FILE, sizes_text
from stokes.mesh.errors import MeshInvalid

SIDES = (0.02, 0.01, 0.04)


def _turn(axis: tuple[float, float, float], degrees: float) -> Any:
    k = np.asarray(axis) / np.linalg.norm(axis)
    cross = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    angle = np.radians(degrees)
    return np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross


LEAN = _turn((1.0, 2.0, 0.5), 28.0)


def _box(turn: Any) -> dict[str, Any]:
    """The triangles of a box, its floor (y = 0) apart from its walls."""
    corner = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)]) * SIDES
    quads = {
        "floor": [(0, 4, 5, 1)],
        "walls": [(2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5), (0, 2, 6, 4), (1, 5, 7, 3)],
    }
    out = {}
    for name, faces in quads.items():
        triangles = [t for a, b, c, d in faces for t in ((a, b, c), (a, c, d))]
        out[name] = (corner @ turn.T)[np.array(triangles)]
    return out


def _snap(turn: Any, **more: Any) -> Any:
    from tests.test_mesh_controls import snap

    text = "".join(ascii_stl_text(Solid(n, c.astype("float32"))) for n, c in _box(turn).items())
    record = snap(controls={"mark_edges": True, "align_with": "floor"})
    return dataclasses.replace(record, stl_files={cfmesh.SURFACE_FILE: text}, **more)


@pytest.mark.parametrize("turn", [LEAN, _turn((0, 0, 1), 200.0), np.eye(3)])
def test_the_turn_lays_the_boundary_and_its_sides_along_the_axes(turn: Any) -> None:
    frame = module.frame_of(_box(turn)["floor"], "floor")
    assert frame @ frame.T == pytest.approx(np.eye(3), abs=1e-9)
    assert np.linalg.det(frame) == pytest.approx(1.0)
    for corners in _box(turn).values():
        sides = (corners[:, 1] - corners[:, 0]) @ frame.T
        straight = np.sort(np.abs(sides), axis=1)
        assert straight[:, 0] == pytest.approx(0.0, abs=1e-8), "no side is at a slant to all axes"
    if np.allclose(turn, np.eye(3)):
        assert frame == pytest.approx(np.eye(3)), "nothing is turned that need not be"


def test_a_curved_boundary_is_refused() -> None:
    with pytest.raises(MeshInvalid, match="'walls' is not flat"):
        module.frame_of(_box(LEAN)["walls"], "walls")


def test_volumes_and_sizes_are_turned_with_the_part() -> None:
    middle = LEAN @ (0.5 * np.array(SIDES))
    low, high = middle - 0.002, middle + np.array([0.002, 0.003, 0.004])
    regions: tuple[dict[str, Any], ...] = (
        {"name": "refine_1", "shape": "box", "size": 5e-4, "min": low, "max": high},
        {"name": "refine_2", "shape": "sphere", "size": 5e-4, "centre": middle, "radius": 0.002},
        {
            "name": "refine_3",
            "shape": "slab",
            "size": 5e-4,
            "centre": middle,
            "axis": "x",
            "distance": 1e-3,
        },
    )
    record = _snap(LEAN, refinement_regions=regions)
    record.controls["sizes_from"] = "exact"
    point = LEAN @ np.array([0.0, 0.0, 0.04])
    record.stl_files[SIZES_FILE] = sizes_text([np.array([[*point, 1e-3]])])
    done = module.turned(record, cfmesh.SURFACE_FILE, cfmesh.GEOMETRY_FOLDER)

    frame = np.array(done.stl_files[module.TURN_FILE].split(), dtype=float).reshape(3, 3)
    box, sphere, slab = done.refinement_regions
    assert box["shape"] == "taper", "a box at a slant is one with a direction"
    ends = np.array([box["point1"], box["point2"]])
    assert ends.mean(axis=0) == pytest.approx(frame @ (0.5 * (low + high)))
    assert np.linalg.norm(ends[1] - ends[0]) == pytest.approx(0.006)
    assert box["size1"] == pytest.approx((0.004, 0.005))
    assert np.array(box["side"]) @ (ends[1] - ends[0]) == pytest.approx(0.0, abs=1e-12)
    assert sphere["centre"] == pytest.approx(frame @ middle)
    assert slab["normal"] == pytest.approx(frame[:, 0])
    row = done.stl_files[SIZES_FILE].split("(")[2].split(")")[0].split()
    assert [float(x) for x in row[:3]] == pytest.approx(frame @ point, abs=1e-9)
    assert float(row[3]) == pytest.approx(1e-3, rel=2e-3)

    before = dict(module.solids_of(done.stl_files[cfmesh.SURFACE_FILE]))
    after = dict(module.solids_of(done.stl_files[ALIGNED_FILE]))
    for name, corners in before.items():
        assert after[name] == pytest.approx(corners @ frame.T, abs=1e-8)


def test_the_case_is_staged_turned_and_the_program_only_turns_it_back() -> None:
    from stokes_agent.lint import lint_text

    region = {"name": "refine_1", "shape": "sphere", "size": 5e-4, "centre": (0, 0, 0)}
    record = _snap(LEAN, refinement_regions=({**region, "radius": 0.002},))
    files = cfmesh.write(record)
    assert {ALIGNED_FILE, module.TURN_FILE, cfmesh.SURFACE_FILE} <= set(files)
    assert not lint_text(module.TURN_FILE, files[module.TURN_FILE])
    names = [step["name"] for step in with_finish(cfmesh.steps(record), record)]
    assert names == ["checkTools", "markEdges", "cartesianMesh", "alignBack", "checkMesh"]
    plain = _snap(LEAN)
    assert ALIGNED_FILE not in cfmesh.write(plain), "the program turns a surface that is alone"
    assert "alignSurface" in [step["name"] for step in cfmesh.steps(plain)]
