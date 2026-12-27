"""A square box round a body (`stokes.mesh.outer_box`): found where it is whole, and passed on to a
host whose StokesMesh can put cubes right up to it."""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pytest

from stokes.mesh.drivers import filled
from stokes.mesh.outer_box import sides_of_box
from stokes_agent.flags import ARGV_PATTERNS
from tests.test_mesh_filled import on, snap

LOW, HIGH = (-4.0, -3.0, -2.0), (8.0, 3.0, 2.5)


def _side(axis: int, up: bool, low: Any = LOW, high: Any = HIGH) -> Any:  # Any: a (2, 3, 3) array
    u, v = (axis + 1) % 3, (axis + 2) % 3
    ring = []
    for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
        p = np.zeros(3)
        p[axis], p[u], p[v] = (low, high)[up][axis], (low, high)[a][u], (low, high)[b][v]
        ring.append(p)
    return np.array([[ring[0], ring[1], ring[2]], [ring[0], ring[2], ring[3]]])


def _box(low: Any = LOW, high: Any = HIGH) -> list[Any]:
    return [_side(a, up, low, high) for a in range(3) for up in (False, True)]


BODY = np.concatenate(_box((-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)))


def test_a_whole_box_round_a_body_is_found() -> None:
    sides = _box()
    named = {f"s{i}": s for i, s in enumerate(sides)}
    assert sides_of_box({**named, "body": BODY}) == tuple(named)
    # One boundary may be several sides
    few = {"inlet": sides[0], "outlet": sides[1], "far": np.concatenate(sides[2:])}
    assert sides_of_box({"body": BODY, **few}) == ("inlet", "outlet", "far")


def test_anything_less_is_none() -> None:
    sides = _box()
    named = {f"s{i}": s for i, s in enumerate(sides)}
    assert sides_of_box(named) == ()  # nothing in it
    assert sides_of_box({"all": np.concatenate(sides), "body": BODY[:0]}) == ()
    # A side with a hole where a body stands on it
    assert sides_of_box({**named, "s4": sides[4][:1], "body": BODY}) == ()
    # Two boundaries in one side; a boundary that is a side and more; a turned box
    assert sides_of_box({**named, "s4": sides[4][:1], "jet": sides[4][1:], "body": BODY}) == ()
    assert sides_of_box({**named, "s0": np.concatenate([sides[0], BODY])}) == ()
    turn = np.array([[0.8, -0.6, 0.0], [0.6, 0.8, 0.0], [0.0, 0.0, 1.0]])
    assert sides_of_box({n: s @ turn for n, s in {**named, "body": BODY}.items()}) == ()


def _fill_argv(record: Any) -> list[str]:
    steps = {s["name"]: s["argv"] for s in filled.steps(record)}
    for argv in steps.values():
        if argv[0] == "stokesmesh":
            said = " ".join(argv[1:])
            assert any(re.fullmatch(p, said) for p in ARGV_PATTERNS["stokesmesh"]), said
    return [*steps["fillVolume"], "|", *steps["remeshSurface"]]


def test_the_box_is_passed_on_with_the_largest_triangles() -> None:
    plain = snap()
    names = tuple(str(s.name) for s in plain.surfaces if s.patch_type != "wall")
    argv = _fill_argv(snap(outer_box=names))
    assert argv[argv.index("--square") + 1] == ",".join(names)
    assert "--square" not in _fill_argv(plain)
    # Layers on the body no longer ask for fine triangles on the box
    layered = {"layer_counts": {str(s.name): 3 for s in plain.surfaces if s.patch_type == "wall"}}
    assert not set(names) & set(_fill_argv(snap(outer_box=names, **layered))[-20:])


@pytest.mark.parametrize(
    "other",
    [
        {"controls": on(outer_box="surface")},
        {"controls": on(volume_fill="polyhedra")},
        {"controls": on(surface_step="clean")},
    ],
)
def test_the_box_keeps_its_surface_when_it_is_needed(other: dict[str, Any]) -> None:
    names = tuple(str(s.name) for s in snap().surfaces if s.patch_type != "wall")
    assert "--square" not in _fill_argv(snap(outer_box=names, **other))


def test_layers_on_the_box_need_its_surface() -> None:
    sides = tuple(str(s.name) for s in snap().surfaces)
    counts = {str(s.name): 3 for s in snap().surfaces if s.patch_type == "wall"}
    assert "--square" not in _fill_argv(snap(outer_box=sides, layer_counts=counts))
