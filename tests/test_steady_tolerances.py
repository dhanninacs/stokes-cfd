"""A steady run's linear solvers stop well below the residual target, or the run never ends."""

from __future__ import annotations

import pytest

from stokes.compile.of14.tolerance import LEAST, linear_tolerance


@pytest.mark.parametrize(
    ("target", "usual", "share", "expected"),
    [
        (1e-3, 1e-7, 0.01, 1e-7),  # an ordinary target leaves the usual tolerance alone
        (1e-6, 1e-7, 0.01, 1e-8),
        (1e-6, 1e-5, 0.1, 1e-7),
        (1e-9, 1e-7, 0.01, LEAST),  # never below what round-off allows
    ],
)
def test_the_tolerance_follows_the_target(
    target: float, usual: float, share: float, expected: float
) -> None:
    assert linear_tolerance(target, usual, share) == pytest.approx(expected)
