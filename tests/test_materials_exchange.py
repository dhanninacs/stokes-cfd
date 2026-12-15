"""Materials between projects: duplicate, export, import and the personal library. The record is
untrusted input, so most of this is what it refuses."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Journal, Session, replay
from stokes.errors import StokesError, UnknownNode, ValidationError
from stokes.physics.materials import exchange
from stokes.physics.materials.exchange import RecordInvalid
from stokes.physics.materials.providers import user_library
from tests.selection_support import new_session


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    made = new_session(tmp_path)
    made.execute("material.add_from_library", fluid="water_liquid", name="water")
    return made


def _density(session: Session, material: str, kelvin: float = 320.0) -> Any:
    found = session.execute("material.evaluate", material=material, T=[kelvin])
    return {k: v["method"] for k, v in found["properties"].items()}


def _record(session: Session) -> dict[str, Any]:
    found: dict[str, Any] = session.execute("material.export", material="water")["record"]
    return json.loads(json.dumps(found))


# ---------------------------------------------------------------- duplicate


def test_a_duplicate_has_the_same_properties_and_provenance(session: Session) -> None:
    copy = session.execute("material.duplicate", material="water")
    assert copy["name"] == "water_copy"
    assert _density(session, "water_copy") == _density(session, "water")
    prop = session.execute("node.get", node="/physics/materials/water_copy/viscosity")
    assert prop["meta"]["library"]["provider"] == "builtin" and prop["status"] == "ok"
    assert session.execute("material.duplicate", material="water")["name"] == "water_copy_2"
    session.execute("history.undo")
    with pytest.raises(UnknownNode):
        session.execute("material.check", material="water_copy_2")


def test_a_duplicate_keeps_an_expression(session: Session) -> None:
    session.execute("material.create", name="oil")
    session.execute(
        "material.set_method",
        material="oil",
        property="density",
        method="constant",
        params={"value": "2 * 450 [kg/m**3]"},
    )
    session.execute("material.duplicate", material="oil", name="oil_b")
    value = session.execute("node.get", node="/physics/materials/oil_b/density")["params"]["value"]
    assert value["value"] == pytest.approx(900.0) and "2 *" in value["expr"]


# ---------------------------------------------------------------- export and import


def test_a_material_survives_the_file(session: Session, tmp_path: Path) -> None:
    target = tmp_path / "water.json"
    wrote = session.execute("material.export", material="water", path=str(target))
    assert wrote["file"] == str(target) and wrote["file_name"] == "water.material.json"
    other = new_session(tmp_path, "other")
    made = other.execute("material.import", path=str(target))
    assert made["name"] == "water" and made["params"]["source"] == "user"
    assert _density(other, "water") == _density(session, "water")
    assert other.execute("material.import", record=wrote["record"])["name"] == "water_2"


def test_the_journal_replays_an_import_without_the_file(session: Session, tmp_path: Path) -> None:
    target = tmp_path / "water.json"
    session.execute("material.export", material="water", path=str(target))
    other = new_session(tmp_path, "other")
    other.execute("material.import", path=str(target), name="mine")
    target.unlink()
    again = Session()
    again.execute("project.new", name="again")
    replay(again, Journal.read(tmp_path / "other.jsonl")[1:])
    assert _density(again, "mine") == _density(session, "water")


def test_export_stays_out_of_the_project_and_wants_json(session: Session, tmp_path: Path) -> None:
    folder = Path(str(session.project_path))
    for path in (folder / "water.json", tmp_path / "water.txt", tmp_path / "no" / "w.json"):
        with pytest.raises(ValidationError):
            session.execute("material.export", material="water", path=str(path))
    with pytest.raises(ValidationError):
        session.execute("material.import")
    with pytest.raises(ValidationError):
        session.execute("material.import", path=str(tmp_path / "missing.json"))


def _change(record: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    *parents, last = path.split(".")
    held = record
    for key in parents:
        held = held[key]
    if value is KeyError:
        del held[last]
    else:
        held[last] = value
    return record


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("format", "something"),
        ("version", 2),
        ("kind", "mixture"),
        ("phase", "plasma"),
        ("state", None),
        ("state.T_min", 5000.0),
        ("state.T_ref", -1.0),
        ("state.p_ref", "1 [bar]"),
        ("name", 3),
        ("description", "x" * 5000),
        ("properties.viscosity", KeyError),
        ("properties.colour", {"method": "constant"}),
        ("properties.density", {"method": "constant", "value": "1000; import os"}),
        ("properties.density", {"method": "constant", "value": True}),
        ("properties.density", {"method": "constant", "value": -1.0}),
        ("properties.density", {"method": "constant", "value": 10**400}),
        ("properties.density", {"method": "constant", "value": 1.0, "exec": 1}),
        ("properties.density", {"method": "sutherland"}),
        ("properties.density", {"method": "polynomial", "coefficients": [1.0] * 2000}),
        ("properties.density", {"method": "polynomial", "coefficients": [1.0, "2"]}),
        ("properties.density", {"method": "polynomial", "coefficients": {"0": 1}}),
        ("properties.density", []),
        (
            "properties.density",
            {
                "method": "piecewise_linear",
                "table_temperatures": [300.0, 290.0],
                "table_values": [1.0, 2.0],
            },
        ),
    ],
)
def test_a_bad_record_is_refused_and_changes_nothing(
    session: Session, path: str, value: Any
) -> None:
    record = _change(_record(session), path, value)
    with pytest.raises(StokesError):
        session.execute("material.import", record=record, name="bad")
    assert [m["name"] for m in session.execute("material.list")] == ["water"]


def test_a_file_that_is_not_a_record(tmp_path: Path, session: Session) -> None:
    for content in (b"\xff\xfe", b"{", b'{"a": NaN}', b"[1]", b"[" * 100_000, b" " * 2_000_000):
        path = tmp_path / "bad.json"
        path.write_bytes(content)
        with pytest.raises(RecordInvalid):
            session.execute("material.import", path=str(path))


def test_a_number_that_is_not_finite_is_refused(session: Session) -> None:
    record = _record(session)
    record["properties"]["density"] = {"method": "constant", "value": math.inf}
    with pytest.raises(RecordInvalid, match="not finite"):
        exchange.parse(record)


# ---------------------------------------------------------------- the personal library


def test_a_saved_material_is_found_and_added_in_another_project(
    session: Session, tmp_path: Path
) -> None:
    saved = session.execute("material.save_to_library", material="water", name="plant_water")
    assert Path(saved["file"]).parent == tmp_path / "home" / "materials"
    other = new_session(tmp_path, "other")
    found = other.execute("material.library_search", query="plant", providers=["user_library"])
    assert [r["fluid"] for r in found["records"]] == ["plant_water"]
    info = other.execute(
        "material.library_info", provider="user_library", fluid="plant_water", T_ref=320.0
    )
    added = other.execute("material.add_from_library", provider="user_library", fluid="plant_water")
    assert added["name"] == "plant_water"
    values = _density(other, "plant_water")
    assert info["values_at_ref"]["density"] == pytest.approx(values["density"][0])
    assert values == _density(session, "water")
    with pytest.raises(ValidationError, match="as it is"):
        other.execute(
            "material.add_from_library", provider="user_library", fluid="plant_water", T_ref=300
        )


def test_saving_over_a_material_is_asked_for(session: Session) -> None:
    session.execute("material.save_to_library", material="water")
    with pytest.raises(StokesError) as taken:
        session.execute("material.save_to_library", material="water")
    assert taken.value.code == "materials.name_taken"
    session.execute("material.save_to_library", material="water", overwrite=True)
    session.execute("material.remove_from_library", name="water")
    assert not session.execute("material.library_search", providers=["user_library"])["records"]
    with pytest.raises(StokesError):
        session.execute("material.remove_from_library", name="water")


@pytest.mark.parametrize("name", ["../escape", "a/b", "con", "COM1", "", "a" * 200, "a.b"])
def test_a_library_name_is_a_plain_name(session: Session, name: str) -> None:
    with pytest.raises(StokesError):
        user_library.path_of(name)
    with pytest.raises(StokesError):
        session.execute("material.remove_from_library", name=name)


def test_a_broken_file_in_the_library_does_not_hide_the_others(session: Session) -> None:
    session.execute("material.save_to_library", material="water")
    (user_library.folder() / "broken.json").write_text("{", encoding="utf-8")
    found = session.execute("material.library_search", providers=["user_library"])
    assert [r["fluid"] for r in found["records"]] == ["water"]
    with pytest.raises(RecordInvalid):
        session.execute("material.library_info", provider="user_library", fluid="broken")


# ---------------------------------------------------------------- the editor's queries


def test_the_preview_is_at_the_temperature_asked(session: Session) -> None:
    info = session.execute("material.library_info", fluid="water_liquid", T_ref=350.0)
    assert info["values_at_ref"]["viscosity"] == pytest.approx(3.685e-4, rel=2e-2)  # NIST 350 K


def test_a_table_can_be_given_in_its_own_units(session: Session) -> None:
    session.execute(
        "material.set_method",
        material="water",
        property="viscosity",
        method="piecewise_linear",
        params={"table_temperatures": [10, 90], "table_values": [1.3, 0.31]},
        units={"table_temperatures": "degC", "table_values": "mPa*s"},
    )
    found = session.execute("material.evaluate", material="water", T=["50 [degC]"])
    entry = found["properties"]["viscosity"]
    assert entry["method"][0] == pytest.approx(0.805e-3)
    assert entry["display"].startswith("0.000805") or entry["display"].startswith("0.805")
    with pytest.raises(StokesError):
        session.execute(
            "material.set_method",
            material="water",
            property="density",
            method="polynomial",
            params={"coefficients": [1000.0]},
            units={"coefficients": "degC"},
        )


def test_a_pressure_sweep_follows_the_gas_law(session: Session) -> None:
    session.execute("material.create", name="air", template="gas")
    found = session.execute(
        "material.evaluate",
        material="air",
        properties=["density"],
        sweep="pressure",
        sweep_min="1 [bar]",
        sweep_max="2 [bar]",
        count=3,
    )
    assert found["x"] == pytest.approx([1e5, 1.5e5, 2e5]) and found["x_unit"] == "Pa"
    low, _, high = found["properties"]["density"]["method"]
    assert high / low == pytest.approx(2.0)
    for bad in (
        {"sweep": "humidity"},
        {"sweep": "pressure", "source": "library"},
        {"sweep": "pressure", "sweep_min": 2e5, "sweep_max": 1e5},
        {"sweep": "strain_rate", "count": 1},
    ):
        with pytest.raises(ValidationError):
            session.execute("material.evaluate", material="air", **bad)


def test_findings_come_with_a_fix_that_works(session: Session) -> None:
    session.execute("material.set_state", material="water", T_max=800.0)
    findings = session.execute("material.check", material="water")["findings"]
    fix = next(f["fix"] for f in findings if f["code"] == "materials.extrapolation")
    assert fix["label"] == "Narrow the range" and fix["command"] == "material.set_state"
    session.execute(fix["command"], **fix["params"])
    codes = [f["code"] for f in session.execute("material.check", material="water")["findings"]]
    assert "materials.extrapolation" not in codes
    assert "materials.constant_in_run" in codes  # water's viscosity curve is not what a run solves
