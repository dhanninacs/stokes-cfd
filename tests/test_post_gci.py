"""The Grid Convergence Index against manufactured series and the published worked example."""

from __future__ import annotations

import math

import pytest

from stokes.errors import ValidationError
from stokes.post.gci import convergence


def _series(limit: float, c: float, order: float, cells: tuple[float, ...]) -> list[float]:
    """f(h) = limit + c h**order on meshes of these counts in a unit cube: exactly that order."""
    return [limit + c * n ** (-order / 3.0) for n in cells]


def test_a_manufactured_second_order_series_recovers_two() -> None:
    cells = (8000.0, 27000.0, 91125.0)  # h = 1/20, 1/30, 1/45: ratio 1.5
    found = convergence(cells, _series(10.0, 40.0, 2.0, cells))
    assert found.verdict == "converging"
    assert found.ratio_fine == pytest.approx(1.5)
    assert found.order == pytest.approx(2.0, abs=1e-9)
    assert found.extrapolated == pytest.approx(10.0, rel=1e-12)
    # By hand: f1 = 10 + 40/2025, f2 = 10 + 40/900, r^p - 1 = 1.25, so GCI = |f2 - f1| / f1.
    f1, f2 = 10 + 40 / 2025, 10 + 40 / 900
    assert found.gci == pytest.approx((f2 - f1) / f1, rel=1e-9)
    assert found.reason == ""


@pytest.mark.parametrize("order", [0.6, 1.0, 1.5, 2.0, 2.7, 3.4])
@pytest.mark.parametrize(("coarse", "fine"), [(1.35, 2.5), (2.5, 1.35), (1.5, 1.5), (1.4, 1.9)])
@pytest.mark.parametrize(("limit", "c"), [(1.0, 50.0), (100.0, -1.0), (10.0, -20.0)])
def test_any_order_is_recovered_with_unequal_ratios(
    order: float, limit: float, c: float, coarse: float, fine: float
) -> None:
    cells = (1000.0, 1000.0 * coarse**3, 1000.0 * (coarse * fine) ** 3)
    found = convergence(cells, _series(limit, c, order, cells))
    assert found.order == pytest.approx(order, abs=1e-4)
    if order <= 2.0:
        assert found.extrapolated == pytest.approx(limit, rel=1e-5, abs=1e-5)


def test_the_published_example() -> None:
    """Celik et al. 2008, Table 1, first column: the reattachment length on 18000, 8000 and 4500
    cells of a 2D mesh, r21 = 1.5 and r32 = 1.333, gives p = 1.53 and GCI = 2.2 %."""
    found = convergence((18000, 8000, 4500), (6.063, 5.972, 5.863), dimensions=2)
    assert found.ratio_fine == pytest.approx(1.5)
    assert found.ratio_coarse == pytest.approx(1.333, abs=1e-3)
    assert found.order == pytest.approx(1.53, abs=0.01)
    assert found.extrapolated == pytest.approx(6.1685, abs=2e-4)
    assert found.change == pytest.approx(0.015, abs=1e-4)
    assert found.gci == pytest.approx(0.022, abs=3e-4)


def test_an_order_above_two_does_not_shrink_the_error() -> None:
    """Third order by construction; the index is the one second order would give, by hand."""
    cells = (1000.0, 8000.0, 64000.0)  # ratio 2
    found = convergence(cells, (10.64, 10.08, 10.01))
    assert found.order == pytest.approx(3.0)
    assert found.gci == pytest.approx(1.25 * (0.07 / 10.01) / 3.0)


def test_the_order_of_the_meshes_does_not_matter() -> None:
    cells = (8000.0, 27000.0, 91125.0)
    values = _series(1.0, 2.0, 2.0, cells)
    assert convergence(cells, values) == convergence(cells[::-1], values[::-1])


def test_oscillatory_and_divergent_give_no_number() -> None:
    cells = (1000, 8000, 64000)
    up_down = convergence(cells, (1.0, 1.2, 1.1))
    assert (up_down.verdict, up_down.gci, up_down.order) == ("oscillatory", None, None)
    assert "refine further" in up_down.reason
    growing = convergence(cells, (1.0, 1.1, 1.3))
    assert (growing.verdict, growing.gci) == ("divergent", None)
    equal_steps = convergence(cells, (1.0, 1.1, 1.2))
    assert equal_steps.verdict == "divergent", "order zero is not converging"


def test_an_unchanged_value_and_one_that_stopped_changing() -> None:
    cells = (1000, 8000, 64000)
    assert convergence(cells, (2.0, 2.0, 2.0)).gci == 0.0
    stopped = convergence(cells, (2.1, 2.0, 2.0))
    assert stopped.verdict == "converging" and stopped.gci == 0.0
    assert "far from the second order" in stopped.reason
    zero = convergence(cells, (0.5, 0.1, 0.0))
    assert zero.change is None and zero.gci is None and zero.order is not None


def test_meshes_too_alike_or_too_few_are_refused() -> None:
    assert convergence((1000, 1010, 8000), (1.0, 1.1, 1.2)).verdict == "too_similar"
    for cells, values in (
        ((1, 2), (1.0, 2.0)),
        ((0, 2, 3), (1.0, 2.0, 3.0)),
        ((1, 2, 3), (1.0, math.nan, 3.0)),
    ):
        with pytest.raises(ValidationError):
            convergence(cells, values)
