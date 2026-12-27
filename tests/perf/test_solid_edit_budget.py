"""ADR-0065: a change of size on a solid is answered while the hand is still on the mouse.

The work of a fillet is under a tenth of a second; starting a process and loading OCCT for each one
made it a second and a half. The budgets leave room for a busy computer: measured 0.12 s for the
fillet and 0.47 s for the four features on the owner's laptop.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session

FILLET_S = 0.6
MODEL_S = 2.0

pytestmark = pytest.mark.perf


def test_an_edited_solid_is_rebuilt_at_once(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    built = session.execute(
        "cad.build",
        parameters={"D": "50 [mm]", "t": "10 [mm]"},
        features=[
            {"name": "disc", "type": "cylinder", "params": {"radius": "D", "depth": "t"}},
            {
                "name": "hub",
                "type": "cylinder",
                "params": {"combine": "join", "radius": "D * 0.4", "depth": "3 * t"},
            },
            {
                "name": "drill",
                "type": "hole",
                "params": {"where": {"at": "z_max"}, "diameter": "D / 2"},
            },
            {
                "name": "rim",
                "type": "fillet",
                "params": {"where": {"at": "z_max", "curve": "circle"}, "size": "t / 5"},
            },
        ],
    )
    assert built["ok"], built
    fillets = []
    for size in ("1.5 [mm]", "2.5 [mm]", "3 [mm]"):
        began = time.perf_counter()
        assert session.execute("cad.update", features={"rim": {"size": size}})["ok"]
        fillets.append(time.perf_counter() - began)
    assert min(fillets) < FILLET_S, fillets
    began = time.perf_counter()
    assert session.execute("cad.update", parameters={"D": "60 [mm]"})["ok"]
    assert time.perf_counter() - began < MODEL_S
