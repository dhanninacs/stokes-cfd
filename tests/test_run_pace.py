"""`stokes.run.pace`: the rate and the time left, against runs whose end is known by hand."""

from __future__ import annotations

from typing import Any

import pytest

from stokes.run.pace import pace, to_target


def run(
    n: int, *, decay: float = 0.0, per: float = 0.1, start: float = 1.0
) -> list[dict[str, Any]]:
    """`n` blocks `per` seconds apart whose one residual falls `decay` decades an iteration."""
    return [
        {
            "iteration": i,
            "time": i * 0.01,
            "execution_s": i * per,
            "residuals": {"p": start * 10 ** (-decay * i)},
        }
        for i in range(1, n + 1)
    ]


def test_the_rate_and_the_time_to_the_limit() -> None:
    """10 iterations a second with 440 to go is 44 s."""
    found = pace(run(60), limit=500)
    assert found is not None
    assert found["rate"] == pytest.approx(10.0)
    assert found["basis"] == "limit" and found["iterations_left"] == 440
    assert found["remaining"] == pytest.approx(44.0)


def test_a_clean_fall_gives_the_iterations_to_the_target() -> None:
    """A hundredth of a decade an iteration: 1e-3 is reached at iteration 300, 200 away."""
    blocks = run(100, decay=0.01)
    assert to_target(blocks, 1e-3) == pytest.approx(200.0)
    found = pace(blocks, limit=5000, target=1e-3)
    assert found is not None and found["basis"] == "residual"
    assert found["remaining"] == pytest.approx(20.0)


def test_the_limit_wins_when_it_comes_first() -> None:
    found = pace(run(100, decay=0.01), limit=150, target=1e-3)
    assert found is not None and found["basis"] == "limit" and found["iterations_left"] == 50


def test_no_estimate_from_the_residuals_unless_it_means_something() -> None:
    assert to_target(run(20, decay=0.01), 1e-3) is None, "too few blocks"
    assert to_target(run(100), 1e-3) is None, "a flat residual never gets there"
    assert to_target(run(100, decay=-0.01, start=1e-2), 1e-3) is None, "a rising one"
    assert to_target(run(100, decay=0.0001), 1e-6) is None, "further than the line reaches"
    noisy = run(100, decay=0.001)
    for i, block in enumerate(noisy):
        block["residuals"]["p"] *= 10 if i % 2 else 1
    assert to_target(noisy, 1e-4) is None, "no line through the noise"


def test_one_stalled_field_is_enough_to_say_nothing() -> None:
    blocks = run(100, decay=0.01)
    for block in blocks:
        block["residuals"]["Ux"] = 0.05
    assert to_target(blocks, 1e-3) is None
    for block in blocks:
        block["residuals"]["Ux"] = 1e-5  # under the target already: it does not hold the run up
    assert to_target(blocks, 1e-3) == pytest.approx(200.0)


def test_a_transient_run_counts_to_its_end_time() -> None:
    """0.01 s of physics every 0.1 s: from t = 0.6 to 1.0 is 4 s."""
    found = pace(run(60), limit=5, end_time=1.0, transient=True)
    assert found is not None and found["basis"] == "time"
    assert found["remaining"] == pytest.approx(4.0)


def test_nothing_is_said_before_there_is_a_rate() -> None:
    assert pace([], limit=500) is None
    assert pace(run(3), limit=500) is None
    assert pace(run(60, per=0.0), limit=500) is None
    old_agent = [{"iteration": i, "residuals": {}} for i in range(60)]
    assert pace(old_agent, limit=500) is None


def test_a_rate_without_an_end_has_no_remaining_time() -> None:
    found = pace(run(60))
    assert found is not None and found["remaining"] is None and found["basis"] is None
