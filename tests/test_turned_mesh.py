"""A sliding mesh's results on the surfaces that are drawn (ADR-0057 addendum)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.geometry.errors import MeshFormatError
from stokes.run.fields import turn_of, turned
from stokes_agent.turned import lay_on_drawn, spun, turn_at

MOTION = """
mover
{
    type            solidBody;
    cellZone        in_rotor;
    solidBodyMotionFunction
    {
        type            rotatingMotion;
        origin          (0 0 0.1);
        axis            (0 0 2);
        omega           5.0 [rad/s];
    }
}
"""


def test_the_turn_is_read_from_the_case(tmp_path: Path) -> None:
    assert turn_at(tmp_path, 1.0) is None
    (tmp_path / "constant").mkdir()
    (tmp_path / "constant/dynamicMeshDict").write_text(MOTION)
    turn = turn_at(tmp_path, 0.1)
    assert turn == {"origin": [0, 0, 0.1], "axis": [0, 0, 1], "angle": 0.5, "patches": []}


def _turn(angle: float) -> dict[str, Any]:
    return {"origin": [1.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0], "angle": angle, "patches": []}


def test_a_blade_turns_a_casing_stands_and_an_end_wall_is_read_where_it_is() -> None:
    pytest.importorskip("vtkmodules")
    turn = _turn(math.pi / 6)
    blade = np.array([[1.0, 0.0, 0.0], [1.5, 0.0, 0.0], [1.5, 0.0, 1.0]])
    casing = blade + np.array([2.0, 0.0, 0.0])
    # An end wall: a disc on the axis whose inner half turned, with the points of the edge twice
    r, a = np.meshgrid(np.linspace(0.05, 1.0, 20), np.linspace(0, 2 * np.pi, 72, endpoint=False))
    disc = np.stack([1 + (r * np.cos(a)).ravel(), (r * np.sin(a)).ravel(), 0 * r.ravel()], axis=1)
    inner = r.ravel() <= 0.5
    now = np.concatenate([spun(disc[inner], turn), disc[~inner], disc[inner][-5:]])
    height = now[:, 0] - 1.0  # a field fixed in space
    patches = [
        {"name": "blade", "points": spun(blade, turn), "fields": {"p": np.arange(3.0)}},
        {"name": "casing", "points": casing, "fields": {"p": np.arange(3.0)}},
        {"name": "end", "points": now, "fields": {"p": height, "U": np.tile(height, (3, 1)).T}},
    ]
    lay_on_drawn(patches, {"blade": blade, "casing": casing, "end": disc}, turn)
    assert turn["patches"] == ["blade"]
    assert np.array_equal(patches[0]["points"], blade) and np.array_equal(
        patches[0]["fields"]["p"], np.arange(3.0)
    )
    end = patches[2]
    assert len(end["points"]) == len(disc) and end["fields"]["U"].shape == (len(disc), 3)
    assert np.abs(end["fields"]["p"] - (disc[:, 0] - 1.0)).max() < 0.05


def test_a_turned_patch_is_put_where_it_is() -> None:
    header = {"turn": {**_turn(math.pi / 2), "patches": ["blade"]}}
    points = np.array([[2.0, 0.0, 5.0]], dtype="float32")
    assert np.allclose(turned(points, "blade", header), [[1.0, 1.0, 5.0]], atol=1e-6)
    assert turned(points, "casing", header) is points
    assert turned(points, "blade", {}) is points
    assert turn_of({}) is None
    with pytest.raises(MeshFormatError, match="seven numbers"):
        turn_of({"turn": {"origin": [0, 0], "axis": [0, 0, 1], "angle": 1.0}})
