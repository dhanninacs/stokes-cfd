"""The profile along a wall's normal (`stokes.post.wall_profile`) on shapes whose answer is known:
a channel with u = y on a cut made of two-triangle cells, and the command over synthetic surfaces.
The solved duct is in the addendum of ADR-0026 (measured, not repeated here: it needs OpenFOAM).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.api.commands import results as results_commands
from stokes.post.integrals import Surface
from stokes.post.wall_profile import (
    WallProfileInvalid,
    along_normal,
    clip,
    cut_through,
    wall_point,
    wall_units,
)
from stokes.run import snapshot


def grid(n: int, m: int, width: float, height: float, at: Any, name: str = "g") -> Surface:
    """An ``n`` x ``m`` grid of quads split in two; ``at(a, b)`` places a grid point in space."""
    points = np.array(
        [at(width * i / n, height * j / m) for i in range(n + 1) for j in range(m + 1)]
    )
    tris = []
    for i in range(n):
        for j in range(m):
            a, b = i * (m + 1) + j, (i + 1) * (m + 1) + j
            tris += [[a, b, b + 1], [a, b + 1, a + 1]]
    return Surface(name, points, np.asarray(tris))


def floor() -> Surface:
    """The wall y = 0 of a channel 2 x 1 x 1, its triangles facing down, out of the fluid."""
    return grid(4, 4, 2.0, 1.0, lambda a, b: [a, 0.0, b], "floor")


def section(z: float = 0.5, rows: int = 5) -> Surface:
    return grid(8, rows, 2.0, 1.0, lambda a, b: [a, b, z], "slice")


def test_the_point_is_put_on_the_wall_and_the_normal_points_into_the_fluid() -> None:
    wall = wall_point(floor(), [0.7, 0.004, 0.3])
    assert wall.point == pytest.approx([0.7, 0.0, 0.3])
    assert wall.inward == pytest.approx([0.0, 1.0, 0.0])
    assert wall.value(floor().positions[:, 0]) == pytest.approx(0.7)
    # Just past the edge: the nearest point of the edge, not the plane's continuation.
    assert wall_point(floor(), [2.01, 0.0, 0.3]).point == pytest.approx([2.0, 0.0, 0.3])
    with pytest.raises(WallProfileInvalid, match="not on floor"):
        wall_point(floor(), [0.7, 0.5, 0.3])


def test_the_cut_holds_the_normal_and_stays_inside_the_wall() -> None:
    for z in (0.0, 1.0):
        wall = wall_point(floor(), [0.7, 0.0, z])
        origin, normal = cut_through(floor(), wall)
        assert abs(np.dot(normal, wall.inward)) < 1e-12
        assert abs(normal[2]) == pytest.approx(1.0)  # it runs along the wall's longest side
        assert 0.0 < origin[2] < 1.0  # at an edge it steps inwards


def test_a_linear_profile_is_exact_with_a_sample_at_every_cell_face() -> None:
    cut = section()
    wall = wall_point(floor(), [0.7, 0.0, 0.5])
    columns = np.column_stack([3 * cut.positions[:, 1], cut.positions[:, 0]])
    distance, values = along_normal(cut, wall, [0.0, 0.0, 1.0], columns)
    assert distance[0] == 0.0 and distance[-1] == pytest.approx(1.0)
    assert np.all(np.diff(distance) > 0)
    for face in (0.2, 0.4, 0.6, 0.8):
        assert np.min(np.abs(distance - face)) < 1e-9
    assert values[:, 0] == pytest.approx(3 * distance)
    assert values[:, 1] == pytest.approx(np.full(distance.size, 0.7))
    short, kept = clip(distance, values, 0.5)
    assert short[-1] == 0.5 and kept[-1, 0] == pytest.approx(1.5)
    assert clip(distance, values, 9.0)[0] is distance


def test_a_line_through_cell_corners_is_not_doubled_and_stops_at_a_gap() -> None:
    cut = section()
    wall = wall_point(floor(), [0.5, 0.0, 0.5])  # on a column of corners
    distance, _values = along_normal(cut, wall, [0.0, 0.0, 1.0], cut.positions)
    assert distance == pytest.approx([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    # The same section with the cells of 0.4 < y < 0.6 taken out: a solid in the way.
    middle = cut.positions[cut.triangles][:, :, 1].mean(axis=1)
    holed = Surface("slice", cut.positions, cut.triangles[(middle < 0.4) | (middle > 0.6)])
    assert along_normal(holed, wall, [0.0, 0.0, 1.0], cut.positions)[0][-1] == pytest.approx(0.4)
    with pytest.raises(WallProfileInvalid):
        far = wall_point(floor(), [0.7, 0.0, 0.5])
        along_normal(
            Surface("slice", cut.positions, cut.triangles[:2]), far, [0.0, 0.0, 1.0], cut.positions
        )


def test_wall_units_by_hand() -> None:
    """tau/rho = 0.04 gives u_tau = 0.2; at nu = 1e-3, y = 0.01 is y+ = 2 and u = 0.4 is u+ = 2. The
    wall moves at 1 m/s and there is a speed off the wall: neither counts."""
    velocity = np.array([[1.0, 0.0, 0.0], [1.4, 0.3, 0.0]])
    friction, y_plus, u_plus = wall_units(
        np.array([0.0, 0.01]), velocity, np.array([0.0, 1.0, 0.0]), 0.04, 1e-3
    )
    assert friction == pytest.approx(0.2)
    assert y_plus == pytest.approx([0.0, 2.0]) and u_plus == pytest.approx([0.0, 2.0])
    with pytest.raises(WallProfileInvalid):
        wall_units(np.zeros(2), velocity, np.array([0.0, 1.0, 0.0]), 0.0, 1e-3)


@pytest.fixture
def channel(session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """`_load` answers the floor and the section: u = y, so tau/rho = nu."""
    asked: list[str] = []

    def load(_ctx: Any, _run: Any, ref: str, plane: str | None) -> Any:
        surface = section() if ref == "slice" else floor()
        if ref == "slice":
            asked.append(str(plane))
        y = surface.positions[:, 1]
        velocity = np.stack([y, 0 * y, 0 * y], axis=1)
        fields = {"U": velocity, "U_mag": y, "p": 1 + y}
        units = {"U": "m/s", "U_mag": "m/s", "p": "m2/s2", "wallShearStress_mag": "m2/s2"}
        if ref == "floor":
            fields["wallShearStress_mag"] = np.full(y.size, 1e-3)
        kind = "slice" if ref == "slice" else "patch"
        return results_commands._Loaded(surface, fields, units, kind, node_id="n_1", run="r_1")

    monkeypatch.setattr(results_commands, "_load", load)
    monkeypatch.setattr(results_commands, "_density", lambda _c, _g: 2.0)
    monkeypatch.setattr(snapshot, "_domain_part", lambda _p: "part")
    monkeypatch.setattr(snapshot, "_evaluate", lambda _s, _p, _d: (2.0, 2e-3))
    return session


def test_the_command_answers_the_profile_half_way_across(channel: Session) -> None:
    got = channel.execute("results.wall_profile", patch="floor", point=[0.7, 0, 0.5], field="U_mag")
    assert got["along"][0] == 0.0 and got["along"][-1] == pytest.approx(0.5)
    assert got["values"] == pytest.approx(got["along"]) and got["units"] == "m/s"
    assert got["across"] == pytest.approx(1.0) and got["end"] == pytest.approx([0.7, 0.5, 0.5])
    plus = got["plus"]
    # The sublayer's law: u = tau y / mu, so u+ = y+ all the way.
    assert plus["u_plus"] == pytest.approx(plus["y_plus"])
    assert plus["wall_shear_stress"] == pytest.approx(2e-3)
    assert plus["kinematic_viscosity"] == pytest.approx(1e-3)
    whole = channel.execute(
        "results.wall_profile", patch="floor", point=[0.7, 0, 0.5], field="p", length=5.0
    )
    assert whole["along"][-1] == pytest.approx(1.0) and whole["values"][-1] == pytest.approx(2.0)


@pytest.mark.parametrize(
    "bad",
    [
        {"point": [0, 0]},
        {"point": ["a", 0, 0]},
        {"point": [float("nan"), 0, 0]},
        {"length": 0.0},
        {"length": float("inf")},
        {"patch": "slice"},
    ],
)
def test_a_bad_ask_is_refused(channel: Session, bad: dict[str, Any]) -> None:
    ask = {"patch": "floor", "point": [0.7, 0, 0.5], "field": "U_mag", **bad}
    with pytest.raises(WallProfileInvalid):
        channel.execute("results.wall_profile", **ask)
