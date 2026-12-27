"""The condition kinds an engine can write: ``boundary.kinds`` says which, the engine catalogue is
the one source, and every kind an engine declares really compiles (so a declaration cannot get
ahead of the writer)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from stokes.api import Session
from stokes.compile.of14.boundaries import ALLOWED_PATCH_TYPES
from stokes.compile.snapshot import KINDS as WRITER_KINDS
from stokes.engines.catalogue import ENGINES, UNSUPPORTED_KIND_REASON, engine, kinds_for
from stokes.errors import StokesError
from stokes.physics.conditions.catalogue import KIND_IDS
from tests.selection_support import new_session


def kinds_of(rows: list[dict]) -> dict[str, dict]:  # type: ignore[type-arg]
    return {row["id"]: row for row in rows}


def test_every_engine_kind_is_one_the_writer_knows() -> None:
    for spec in ENGINES:
        assert set(spec.kinds) <= set(WRITER_KINDS) | set(KIND_IDS), spec.id
        # a declared kind must have a patch-type rule, or the writer would refuse it at solve time
        assert set(spec.kinds) <= set(ALLOWED_PATCH_TYPES), spec.id


def test_the_catalogue_kinds_an_engine_lacks_are_the_ones_that_fail_at_solve_time() -> None:
    spec = engine("of14.incompressibleFluid")
    assert spec.supports("velocity_inlet") and spec.supports("pressure_outlet")
    assert spec.supports("wall") and spec.supports("symmetry")
    assert spec.supports("mass_flow_inlet")
    assert spec.supports("cyclic") and not spec.supports("interface")
    assert not engine("coupled.simple").supports("cyclic")
    assert not engine("gpu.simple").supports("cyclic")
    assert spec.supports("pressure_inlet") and spec.supports("mass_flow_outlet")
    # The volumetric-flow inlet was written but listed as "not in this solver yet" (2026-12-15).
    # ... by every engine that has an inlet at all: gpuFluidFoam solves a closed volume and
    # gpuVoFFoam walls and openings (ADR-0062 M4).
    without_inlets = {"gpu.fluid", "gpu.vof"}
    assert all(s.supports("volume_flow_inlet") for s in ENGINES if s.id not in without_inlets)
    assert not any(engine(name).supports("velocity_inlet") for name in without_inlets)
    coupled = engine("coupled.simple")
    assert not coupled.supports("pressure_inlet") and not coupled.supports("mass_flow_outlet")


def test_an_unknown_engine_falls_back_to_the_writer_list() -> None:
    assert kinds_for("") == WRITER_KINDS
    assert kinds_for("nope") == WRITER_KINDS
    assert kinds_for("of14.kOmegaSST") == engine("of14.incompressibleFluid").kinds


def test_kinds_with_an_engine_mark_what_it_cannot_write(tmp_path: Path) -> None:
    session = Session(journal_path=tmp_path / "journal.jsonl")
    rows = kinds_of(session.execute("boundary.kinds", engine="of14.incompressibleFluid"))
    assert list(rows) == list(KIND_IDS)  # unsupported kinds stay listed, to be shown disabled
    assert rows["velocity_inlet"]["supported"] is True
    assert rows["velocity_inlet"]["unsupported_reason"] is None
    assert rows["cyclic"]["supported"] is True
    assert rows["interface"]["supported"] is False
    assert rows["interface"]["unsupported_reason"] == UNSUPPORTED_KIND_REASON
    assert rows["pressure_inlet"]["supported"] is True
    assert rows["mass_flow_inlet"]["supported"] is True
    assert json.loads(json.dumps(list(rows.values())))  # still plain JSON


def test_kinds_without_an_engine_or_project_filters_nothing(tmp_path: Path) -> None:
    session = Session(journal_path=tmp_path / "journal.jsonl")
    assert all(row["supported"] for row in session.execute("boundary.kinds"))


def test_kinds_default_to_the_open_projects_engine(tmp_path: Path) -> None:
    session = new_session(tmp_path)
    rows = kinds_of(session.execute("boundary.kinds"))
    assert rows["interface"]["supported"] is False
    assert rows["wall"]["supported"] is True


def test_an_unknown_engine_is_refused(tmp_path: Path) -> None:
    session = Session(journal_path=tmp_path / "journal.jsonl")
    with pytest.raises(StokesError) as caught:
        session.execute("boundary.kinds", engine="nope")
    assert getattr(caught.value, "code", "") == "solve.invalid"
