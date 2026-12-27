"""Variants of a mesh, really meshed (`mesh.try`).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_try_engine.py
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def test_a_better_mesh_is_found_and_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plate with a slot at cells as wide as the slot: the finer variants beat it, the one that is
    refused by the mesher is noted, and the winner's settings give the winner's mesh again."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="slot")
    plate = {"width": "60 [mm]", "height": "30 [mm]", "depth": "10 [mm]"}
    slot = {"width": "40 [mm]", "height": "2 [mm]", "depth": "10 [mm]", "combine": "cut"}
    session.execute(
        "cad.build",
        features=[
            {"name": "plate", "type": "box", "params": plate},
            {"name": "slot", "type": "box", "params": slot},
        ],
    )
    parts = [n for n in session.require_project().nodes() if n.type == "part"]
    part = next(str(n.id) for n in parts if n.params["simulate"])
    values = {"domain_part": part, "base_size": "3 [mm]", "accept_unassigned": True}
    session.execute("mesh.configure", mesher="cfmesh", values=values)
    session.execute("project.save", path=str(tmp_path / "slot.stokes"))
    made = session.execute(
        "mesh.try",
        variants=[
            {"name": "gaps", "values": {"gap_cells": 4}},
            {"name": "budget", "cells": 20000},
            {"name": "swept", "mesher": "swept", "values": {"mark_edges": True}},
        ],
        goals={"min_cells": 5000, "max_skewness": 3},
        wait=True,
    )
    rows = {row["name"]: row for row in made["variants"]}
    print(made["verdict"], {name: row["cells"] for name, row in rows.items()})
    assert rows["swept"]["state"] == "failed" and "exact outline" in rows["swept"]["error"]
    assert rows["as_set"]["missed"] and made["best"] in ("gaps", "budget")
    best = rows[made["best"]]
    assert best["mesh_ok"] and best["cells"] >= 5000 and not best["missed"]
    session.execute("mesh.try_use", variant=made["best"])
    session.execute("mesh.generate", wait=True)
    assert session.execute("mesh.status")["cells"] == best["cells"]

    session.execute("mesh.fit_cells", cells=30000)
    session.execute("mesh.generate", wait=True)
    assert session.execute("mesh.fit_cells", cells=30000)["from"] == "the finished mesh"
    session.execute("mesh.generate", wait=True)
    assert session.execute("mesh.status")["cells"] == pytest.approx(30000, rel=0.15)
