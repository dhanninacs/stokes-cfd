"""The time a job's steps may take grows with the mesh (`stokes.compile.time_limits`)."""

from __future__ import annotations

from typing import Any

from stokes.compile.time_limits import LONGEST_S, for_cells


def _step(name: str, seconds: int) -> dict[str, Any]:
    return {"name": name, "argv": [name], "timeout_s": seconds}


def test_the_usual_meshes_keep_their_limits() -> None:
    steps = [_step("cartesianMesh", 3600), _step("checkMesh", 600)]
    assert for_cells(steps, 0) == for_cells(steps, 5_000_000) == steps


def test_a_mesh_of_fifty_million_cells_has_ten_times_as_long() -> None:
    steps = [_step("cartesianMesh", 3600), _step("checkMesh", 600), _step("fill", 86_400)]
    assert [s["timeout_s"] for s in for_cells(steps, 50_000_000)] == [36_000, 6_000, LONGEST_S]


def test_a_solve_is_not_ended_by_the_clock() -> None:
    before = [_step("decomposePar", 600), _step("solve", 7200)]
    after = for_cells(before, 1000)
    assert [s["timeout_s"] for s in after] == [600, LONGEST_S]
    assert before[1]["timeout_s"] == 7200, "the writer's own list is left alone"


def test_the_agent_takes_the_longest_limit() -> None:
    import inspect

    from stokes_agent import jobs

    assert f"<= {LONGEST_S}" in inspect.getsource(jobs), "the agent's own bound has moved"
