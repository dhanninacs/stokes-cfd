"""The agent's half of a start from a thicker fluid (`stokes_agent.start_up`), on small files."""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes_agent.foamascii import FoamReadError
from stokes_agent.start_up import FILES, begin, end

FIELD = """FoamFile
{{
    format          ascii;
    class           volScalarField;
    object          T;
}}
dimensions      [0 0 0 1 0 0 0];
internalField   {value};
boundaryField
{{
}}
"""


@pytest.fixture
def case(tmp_path: Path) -> Path:
    for folder in ("0", "system", "constant/polyMesh"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "constant/polyMesh/owner").write_text("owner", encoding="utf-8")
    (tmp_path / "0/T").write_text(FIELD.format(value="uniform 300"), encoding="utf-8")
    for rel in FILES:
        (tmp_path / rel).write_text("own", encoding="utf-8")
        (tmp_path / (rel + ".startUp")).write_text("thick", encoding="utf-8")
    return tmp_path


def _wrote(case: Path, time: str, value: str) -> None:
    (case / time).mkdir()
    (case / time / "T").write_text(FIELD.format(value=value), encoding="utf-8")


def test_the_real_run_starts_at_zero_from_what_the_thicker_fluid_reached(case: Path) -> None:
    begin(case)
    assert [(case / rel).read_text(encoding="utf-8") for rel in FILES] == ["thick", "thick"]
    _wrote(case, "9", "uniform 1")
    _wrote(case, "50", "nonuniform List<scalar> 2(301 299)")
    assert "time 50" in end(case)
    assert [(case / rel).read_text(encoding="utf-8") for rel in FILES] == ["own", "own"]
    assert "nonuniform List<scalar> 2(301 299)" in (case / "0/T").read_text(encoding="utf-8")
    assert not (case / "9").exists() and not (case / "50").exists()


def test_a_start_up_that_wrote_nothing_or_blew_up_is_said(case: Path) -> None:
    begin(case)
    with pytest.raises(FoamReadError, match="wrote no fields"):
        end(case)
    _wrote(case, "50", "nonuniform List<scalar> 2(nan nan)")
    with pytest.raises(FoamReadError, match="not numbers"):
        end(case)


def test_a_case_without_the_thicker_fluid_is_left_alone(case: Path) -> None:
    (case / (FILES[1] + ".startUp")).unlink()
    with pytest.raises(FoamReadError, match="not a file of the case"):
        begin(case)
    assert (case / FILES[0]).read_text(encoding="utf-8") == "own"
