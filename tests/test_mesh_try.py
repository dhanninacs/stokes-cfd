"""Steering the mesh: the settings explained, variants side by side, a cell count to aim for.

The meshing itself is stood in for; `tests/engine/test_mesh_try_engine.py` has the real one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api.mesh_trials import MeshTrials
from stokes.errors import StokesError
from stokes.mesh import settings_guide as guide
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.trials import checked_goals, missed, ranked, verdict
from stokes.model import registry

GOOD = {"max_non_ortho": 40.0, "avg_non_ortho": 6.0, "max_skewness": 1.2}
POOR = {"max_non_ortho": 69.0, "avg_non_ortho": 19.0, "max_skewness": 3.4}


@pytest.fixture
def duct(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.syspath_prepend(str(Path(__file__).parent.parent))
    from tools.e2e_support import duct_project

    session = Session()
    duct_project(session, tmp_path / "duct.stokes")
    session.execute("mesh.configure", values={"base_size": "4 [mm]"})
    session.execute("project.save")
    return session


@pytest.fixture
def meshed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, float]]:
    """A stand-in for a variant's mesh; the list of (variant, base size) it was given."""
    ran: list[tuple[str, float]] = []

    def mesh(self: Any, record: Any, level: Any, session: Session) -> None:
        size = session.require_project().get("/mesh/settings").params["base_size"].value
        ran.append((level["name"], size))
        if level["name"] == "breaks":
            raise MeshInvalid("the surface has a hole")
        cells = round(1000 * (0.004 / size) ** 3)
        quality = {**(POOR if level["name"] == "rough" else GOOD), "cells": cells}
        self._step(record, level, "check", cells=cells, mesh_ok=True)
        level.update(quality=quality, next=[])

    monkeypatch.setattr(MeshTrials, "_mesh", mesh)
    return ran


# ------------------------------------------------------------------------------- the settings


def test_every_setting_has_one_section() -> None:
    names = [p.name for p in registry.get("mesh_settings").params if not p.hidden]
    placed = [name for section in guide.SECTIONS.values() for name in section]
    assert sorted(placed) == sorted(names)
    known = set(names)
    assert set(guide.NEEDS) <= known
    assert {name for wish in guide.WISHES.values() for name in wish} <= known


def test_a_mesher_is_shown_what_it_reads() -> None:
    def named(mesher: str) -> set[str]:
        return {row["name"] for row in guide.explain({}, mesher)}

    assert "gap_cells" in named("cfmesh") and "gap_cells" not in named("snappy")
    assert "speed" in named("snappy") and "speed" not in named("cfmesh")
    assert {"sweep_layers", "layers"} <= named("swept") - named("blockmesh")
    assert {"volume_fill", "shared_faces", "core_rows"} <= named("filled")
    assert "layer_fit" not in named("filled") and "stop_after" in named("filled")
    assert "along_size" in named("structured") and "along_size" not in named("cfmesh")
    every = guide.explain({}, "blockmesh", everything=True)
    shown = [p for p in registry.get("mesh_settings").params if not p.hidden]
    assert len(every) == len(shown)
    assert not next(r for r in every if r["name"] == "layers")["read"]


@pytest.mark.parametrize(
    ("wish", "first"),
    [
        ("cells in narrow gaps", "gap_cells"),
        ("y+ is too high", "first_layer_height"),
        ("the surface leaks", "surface_step"),
        ("fewer cells", "base_size"),
        ("layers are missing in corners", "layer_fit"),
        ("sharp edges get lost", "mark_edges"),
    ],
)
def test_a_wish_in_words_finds_its_setting(wish: str, first: str) -> None:
    assert guide.explain({}, "cfmesh", wish)[0]["name"] == first


def test_the_command_shows_what_is_set(duct: Session) -> None:
    duct.execute("mesh.configure", mesher="cfmesh", values={"gap_cells": 4})
    rows = {r["name"]: r for r in duct.execute("mesh.settings")["settings"]}
    assert rows["gap_cells"]["changed"] and rows["gap_cells"]["value"] == 4
    assert rows["base_size"]["dimension"] == "length"
    assert rows["wrap_gap"]["needs"] == {"surface_step": "wrap"}
    assert "zebra" not in str(rows) and duct.execute("mesh.settings", about="zebra")["message"]
    with pytest.raises(MeshInvalid, match="there is no mesher"):
        duct.execute("mesh.settings", mesher="tetris")


# ------------------------------------------------------------------------------- the comparison


def test_the_order_is_sound_then_goals_then_better_then_smaller() -> None:
    def row(name: str, quality: dict[str, float], **more: Any) -> dict[str, Any]:
        own = {"state": "done", "mesh_ok": True, "cells": 1000, "next": [], **more}
        return {"name": name, "quality": {**quality, "cells": own["cells"]}, **own}

    goals = {"max_cells": 5000.0, "max_skewness": 2.0}
    rows = [
        row("failed", GOOD, state="failed", mesh_ok=False),
        row("unsound", GOOD, mesh_ok=False),
        row("rough", POOR),
        row("large", GOOD, cells=9000),
        row("lost", GOOD, next=[{"problem": "the mesh fills 60 % of the part"}]),
        row("bigger", GOOD, cells=2000),
        row("best", GOOD),
    ]
    order = ranked(rows, goals)
    names = [r["name"] for r in order]
    assert names[:2] == ["best", "bigger"] and names[-2:] == ["unsound", "failed"]
    assert order[-1]["rank"] is None and order[0]["missed"] == []
    assert missed({**POOR, "cells": 9000}, goals) == [
        "cells 9,000, over 5,000",
        "worst skewness 3.4, over 2",
    ]
    assert missed({}, {"min_cells": 5.0}) == ["cells not measured"]
    assert verdict(order, goals) == "best meets every goal with 1,000 cells."
    assert "comes closest" in verdict(ranked(rows[2:3], goals), goals)
    assert verdict(ranked(rows[:1], goals), goals) == "None of them could be meshed."


def test_goals_are_checked() -> None:
    assert checked_goals(None) == {} and checked_goals({"max_cells": 5}) == {"max_cells": 5.0}
    for wrong in ([], {"cells": 5}, {"max_cells": 0}, {"max_cells": True}, {"max_cells": "5"}):
        with pytest.raises(MeshInvalid):
            checked_goals(wrong)


# ------------------------------------------------------------------------------- the trials


def test_variants_are_meshed_on_copies_and_one_is_taken(duct: Session, meshed: list[Any]) -> None:
    heard: list[str] = []
    duct.events.subscribe("*", lambda name, data: heard.append(name))
    before = duct.require_project().to_json()
    made = duct.execute(
        "mesh.try",
        variants=[
            {"name": "finer", "scale": 0.5, "values": {"max_cells": 900000}},
            {"name": "breaks", "values": {"base_size": "3 [mm]"}},
            {"name": "rough", "values": {"base_size": "2 [mm]"}},
        ],
        goals={"min_cells": 5000, "max_skewness": 3},
        wait=True,
    )
    assert duct.require_project().to_json() == before
    assert [name for name, _ in meshed] == ["as_set", "finer", "breaks", "rough"]
    assert dict(meshed)["finer"] == pytest.approx(0.002)
    assert made["state"] == "done" and made["best"] == "finer"
    assert made["verdict"] == "finer meets every goal with 8,000 cells."
    rows = {row["name"]: row for row in made["variants"]}
    assert rows["breaks"]["state"] == "failed" and "hole" in rows["breaks"]["error"]
    assert rows["as_set"]["missed"] == ["cells 1,000, under 5,000"]
    assert "mesh_trial.progress" in heard and "mesh_trial.finished" in heard
    assert "mesh_study.finished" not in heard
    assert duct.execute("mesh.study_list")["studies"] == [], "a trial is no mesh study"
    assert duct.execute("mesh.trials")["best"] == "finer"

    used = duct.execute("mesh.try_use", variant="finer")
    settings = duct.require_project().get("/mesh/settings").params
    assert settings["base_size"].value == pytest.approx(0.002) and settings["max_cells"] == 900000
    assert used["next"] == "mesh.generate"
    duct.execute("history.undo")
    assert duct.require_project().get("/mesh/settings").params["base_size"].value == 0.004
    with pytest.raises(MeshInvalid, match="it has as_set, finer"):
        duct.execute("mesh.try_use", variant="coarser")


def test_a_trial_is_removed_with_its_copies(duct: Session, meshed: list[Any]) -> None:
    """What was taken from it stays in the project."""
    made = duct.execute("mesh.try", variants=[{"name": "finer", "scale": 0.5}], wait=True)
    duct.execute("mesh.try_use", variant="finer")
    folder = MeshTrials.of(duct).folder(made["id"])
    assert folder.is_dir()
    assert duct.execute("mesh.try_remove", trial=made["id"]) == {
        "removed": made["id"],
        "jobs_left": [],
    }
    assert not folder.exists()
    settings = duct.require_project().get("/mesh/settings").params
    assert settings["base_size"].value == pytest.approx(0.002)
    with pytest.raises(StokesError):
        duct.execute("mesh.trials")


def test_a_variant_may_make_other_calls_but_only_a_few(duct: Session, meshed: list[Any]) -> None:
    walls = next(n for n in duct.require_project().nodes() if n.type == "boundary")
    finer = {"command": "parameter.set", "params": {"node": walls.id, "name": "mesh_size"}}
    finer["params"]["value"] = "1 [mm]"
    duct.execute(
        "mesh.try", variants=[{"name": "wall", "also": [finer]}], with_current=False, wait=True
    )
    assert [name for name, _ in meshed] == ["wall"]
    duct.execute("mesh.try_use", variant="wall")
    assert duct.require_project().get(walls.id).params["mesh_size"].value == pytest.approx(0.001)
    with pytest.raises(MeshInvalid, match="also takes calls of"):
        duct.execute("mesh.try", variants=[{"name": "no", "also": [{"command": "project.close"}]}])


@pytest.mark.parametrize(
    ("variants", "why"),
    [
        ([], "one entry or more"),
        ([{"name": "a"}], "changes nothing"),
        ([{"name": "a b", "scale": 2}], "cannot be a variant's name"),
        ([{"name": "as_set", "scale": 2}], "cannot be a variant's name"),
        ([{"name": "a", "scale": 2}, {"name": "a", "scale": 3}], "each once"),
        ([{"name": "a", "scale": 0}], "0.05 to 20"),
        ([{"name": "a", "layers": 3}], "Settings go into values"),
        ([{"name": "a", "cells": 3}], "100 to a billion"),
        ([{"name": f"v{i}", "scale": 2} for i in range(12)], "at most 12"),
    ],
)
def test_what_is_wrong_is_said_before_anything_is_meshed(
    duct: Session, meshed: list[Any], variants: list[Any], why: str
) -> None:
    with pytest.raises(MeshInvalid, match=why):
        duct.execute("mesh.try", variants=variants, wait=True)
    assert meshed == []


def test_a_refused_setting_names_the_variant(duct: Session, meshed: list[Any]) -> None:
    with pytest.raises(StokesError, match="odd: ") as told:
        duct.execute("mesh.try", variants=[{"name": "odd", "values": {"base_size": 0}}], wait=True)
    assert told.value.code == "mesh.try_invalid" and meshed == []
    assert not list(Path(str(duct.project_path)).glob("mesh-trials/*")), "nothing is left behind"


# ------------------------------------------------------------------------------- a cell count


def test_sizes_are_scaled_for_a_cell_count(duct: Session) -> None:
    made = duct.execute("mesh.fit_cells", cells=100000)
    assert made["from"] == "the estimate" and made["from_cells"] > 0
    assert made["scale"] == pytest.approx((made["from_cells"] / 100000) ** (1 / 3), rel=0.001)
    size = duct.require_project().get("/mesh/settings").params["base_size"].value
    assert size == pytest.approx(0.004 * made["scale"], rel=0.001)
    duct.execute("history.undo")
    assert duct.require_project().get("/mesh/settings").params["base_size"].value == 0.004
    with pytest.raises(MeshInvalid, match="100 to a billion"):
        duct.execute("mesh.fit_cells", cells=5)
