"""The cells numbered for the solver at the end of meshing, where that was measured to pay."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from stokes.mesh import numbering
from stokes.mesh.controls import CHECK_STEP
from stokes.mesh.numbering import NUMBER_STEP, with_numbering
from stokes.mesh.tasks import STEP_TO_TASKS
from stokes_agent import engine_env, jobs
from stokes_agent.flags import ALLOWED_FLAGS
from tests.test_mesh_check import steps_of
from tests.test_mesh_service import FakeRunner, make

STEPS = [{"name": "cartesianMesh"}, {"name": "improveMesh"}, {"name": "checkMesh"}]


def names(has_it: bool = True, mesher: str = "cfmesh", **given: Any) -> list[str]:
    snap = SimpleNamespace(mesher=mesher, **{"controls": {}, **given})
    return [step["name"] for step in with_numbering(STEPS, snap, has_it)]


def test_it_comes_after_what_changes_the_mesh_and_before_the_check() -> None:
    assert names() == ["cartesianMesh", "improveMesh", NUMBER_STEP, "checkMesh"]
    renamed = [STEPS[0], {"name": CHECK_STEP}, {"name": "adviseMesh"}]
    made = with_numbering(renamed, SimpleNamespace(mesher="cfmesh", controls={}), True)
    assert [step["name"] for step in made][1:3] == [NUMBER_STEP, CHECK_STEP]
    assert made[1]["argv"] == ["renumberMesh", "-noFields"]
    assert NUMBER_STEP in STEP_TO_TASKS


@pytest.mark.parametrize(
    "given",
    [
        {"has_it": False},
        *({"mesher": name} for name in ("snappy", "filled", "cfmesh_tet", "cfmesh_poly")),
        *({"mesher": name} for name in ("polyhex", "swept", "blockmesh")),
        {"apart": ("water", "metal")},
        {"shared_faces": True},
        {"controls": {"stop_after": "surface"}},
        {"controls": {"cell_finish": "hex_core"}},
        {"controls": {"edits": [{"kind": "split", "times": 1}]}},
        {"controls": {"edits": [{"kind": "place"}]}},
    ],
)
def test_a_mesh_that_was_not_measured_to_gain_is_left_alone(given: dict[str, Any]) -> None:
    assert names(**given) == [step["name"] for step in STEPS]


@pytest.mark.parametrize("has", [True, False, None])
def test_only_a_host_that_has_it_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has: bool | None
) -> None:
    """``None`` is an agent from before it, which would refuse the whole job."""
    session, fake = make(tmp_path)
    real = fake.call

    def call(method: str, timeout: float = 60.0, **params: Any) -> Any:
        reply = real(method, timeout, **params)
        if method == "host.probe" and has is not None:
            reply["installs"][0]["mesh_renumber"] = has
        return reply

    fake.call = call  # type: ignore[method-assign]
    assert isinstance(fake, FakeRunner)
    monkeypatch.setattr(numbering, "GAINS", "blockmesh")  # the mesher of the project here
    session.execute("mesh.generate")
    assert (NUMBER_STEP in [step["name"] for step in steps_of(fake)]) is (has is True)


def test_the_agent_runs_it_with_that_one_flag() -> None:
    assert "renumberMesh" in jobs.ALLOWED_UTILITIES & jobs.MESHERS
    assert "renumberMesh" in engine_env.UTILITIES
    assert set(ALLOWED_FLAGS["renumberMesh"]) == {"-noFields"}
