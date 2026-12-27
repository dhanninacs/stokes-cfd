"""A region's mesh taken from a finished job (`reuse_mesh`, ADR-0070): what the agent accepts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes_agent.jobs import JobBadParams, JobStore, Step


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """An agent with one finished job that holds the mesh of `water`."""
    made = JobStore(tmp_path)
    source = made.job_dir("j_0123456789ab")
    mesh = source / "constant" / "water" / "polyMesh"
    mesh.mkdir(parents=True)
    (mesh / "points").write_text("0\n(\n)\n")
    states = {"j_0123456789ab": {"state": "done"}, "j_ba9876543210": {"state": "running"}}
    monkeypatch.setattr(made, "_load", lambda job: states[job])
    return made


def _step(**action: Any) -> Step:
    return Step(name="reuse", argv=(), timeout_s=60, action={"op": "reuse_mesh", **action})


def test_a_finished_mesh_is_copied(store: Any, tmp_path: Path) -> None:
    step = _step(job="j_0123456789ab", region="water")
    store._check_reuse(step)
    folder = tmp_path / "new"
    folder.mkdir()
    assert store._run_reuse(folder, step, step.action) == ("done", None)
    assert (folder / "constant/water/polyMesh/points").is_file()
    assert "j_0123456789ab" in (folder / "log.reuse").read_text()


@pytest.mark.parametrize(
    "action",
    [
        {"job": "../j_0123456789ab", "region": "water"},
        {"job": "j_0123456789ab", "region": "../water"},
        {"job": "j_0123456789ab", "region": "metal"},
        {"job": "j_ba9876543210", "region": "water"},
        {"job": "j_0123456789ab"},
        {"job": "j_0123456789ab", "region": "water", "to": ".."},
    ],
)
def test_nothing_else_can_be_named(store: Any, action: dict[str, Any]) -> None:
    with pytest.raises(JobBadParams):
        store._check_reuse(_step(**action))
