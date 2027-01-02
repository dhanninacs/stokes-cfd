"""Two bodies that reach into each other are found before each is meshed on its own, and two that
only touch are not, flat or round, whichever way their triangles are wound."""

from __future__ import annotations

from typing import Any

import numpy as np

from stokes.mesh.conjugate import classify, columns_of
from stokes.mesh.overlap import shared_space

CELL = 0.5


def block(low: tuple[float, ...], high: tuple[float, ...], flip: bool = False) -> tuple[Any, Any]:
    """A box as a closed surface of small triangles."""
    return solid(
        lambda u, v, w: np.stack(
            [low[i] + (high[i] - low[i]) * t for i, t in enumerate((u, v, w))]
        ),
        24,
        flip,
    )


def ring(inner: float, outer: float, around: int) -> tuple[Any, Any]:
    """A tube (or a rod, with no inner radius to speak of) about z, ``around`` facets round."""

    def at(u: Any, v: Any, w: Any) -> Any:
        r, a = inner + (outer - inner) * u, 2.0 * np.pi * v
        return np.stack([r * np.cos(a), r * np.sin(a), 10.0 * w])

    return solid(at, around, False)


def solid(at: Any, cells: int, flip: bool) -> tuple[Any, Any]:
    """The skin of a unit cube of ``cells`` squares a side, mapped by ``at``."""
    s = np.linspace(0.0, 1.0, cells + 1)
    a, b = (m.reshape(-1) for m in np.meshgrid(s, s, indexing="ij"))
    points, triangles = [], []
    for axis in range(3):
        for end in (0.0, 1.0):
            place = [a, b]
            place.insert(axis, np.full_like(a, end))
            start = len(points) * len(a)
            points.append(at(*place).T)
            i, j = (m.reshape(-1) for m in np.meshgrid(range(cells), range(cells), indexing="ij"))
            n = start + i * (cells + 1) + j
            one = np.stack([n, n + cells + 1, n + cells + 2], axis=1)
            two = np.stack([n, n + cells + 2, n + 1], axis=1)
            both = np.concatenate([one, two])
            outward = (end == 1.0) != (axis == 1)
            triangles.append(both if outward != flip else both[:, ::-1])
    return np.concatenate(points), np.concatenate(triangles)


def found(*bodies: tuple[Any, Any]) -> list[dict[int, float]]:
    rows = [np.arange(len(triangles)) for _points, triangles in bodies]
    columns = columns_of(list(bodies), CELL)
    verdicts = classify(list(bodies), rows, CELL, columns)
    return [
        shared_space(points[triangles], neighbour, index, columns, CELL)
        for index, ((points, triangles), (_facing, neighbour)) in enumerate(
            zip(bodies, verdicts, strict=True)
        )
    ]


AIR = ((0.0, 0.0, 0.0), (30.0, 10.0, 5.0))


def test_a_plate_that_rests_on_the_air_is_fine() -> None:
    for flip in (False, True):
        assert found(block(*AIR), block((0.0, 10.0, 0.0), (30.0, 14.0, 5.0), flip)) == [{}, {}]


def test_a_plate_that_reaches_into_the_air_is_found_from_both_sides() -> None:
    for flip in (False, True):
        one, two = found(block(*AIR), block((0.0, 7.0, 0.0), (30.0, 11.0, 5.0), flip))
        assert one[1] > 0.5 and two[0] > 0.5


def test_a_body_left_inside_another_is_found() -> None:
    _one, two = found(block(*AIR), block((10.0, 4.0, 2.0), (20.0, 6.0, 3.0)))
    assert two[0] > 0.9


def test_a_rod_in_its_sleeve_is_fine_however_coarsely_each_is_drawn() -> None:
    assert found(ring(0.01, 4.0, 48), ring(4.0, 6.0, 40)) == [{}, {}]
    assert found(ring(0.01, 5.0, 48), ring(4.0, 6.0, 40))[0][1] > 0.2
