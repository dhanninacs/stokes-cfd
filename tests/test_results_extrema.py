"""`results.extrema`: where a field is lowest and highest, on surfaces known by hand.

The surfaces are unit plates carrying fields of position, so the place of each end is arithmetic.
The loader is the one seam replaced, as in `test_results_commands.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.api.commands import results as results_commands
from stokes.api.commands import results_extrema as command
from stokes.api.journal import Journal
from stokes.errors import StokesError
from stokes.post.extrema import extrema
from stokes.post.integrals import ReportInvalid, Surface
from tests.test_post_integrals import plate

PLANE = "0,0,0.5,0,0,1"


def _loaded(ref: str, plane: str | None) -> Any:
    surface = plate(10)
    lift = 0.5 if plane else 0.0
    positions = surface.positions + np.array([0.0, 0.0, lift])
    x, y = positions[:, 0], positions[:, 1]
    # A paraboloid with its one highest point at (0.3, 0.7), twice as high on the cut.
    peak = (2.0 if plane else 1.0) - (x - 0.3) ** 2 - (y - 0.7) ** 2
    return results_commands._Loaded(
        Surface(ref, positions, surface.triangles),
        {"T": peak, "U_mag": np.zeros_like(x), "U": np.zeros((x.size, 3))},
        {"T": "K", "U_mag": "m/s", "U": "m/s"},
        "slice" if ref == "slice" else "patch",
        node_id="" if ref == "slice" else f"n_{ref}",
        run="r_test",
    )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, session: Session) -> Session:
    def load(_ctx: Any, _run: Any, ref: str, plane: Any) -> Any:
        if ref not in {"wall", "slice"}:
            raise StokesError(f"no surface {ref}", code="results.no_surface")
        return _loaded(ref, plane)

    monkeypatch.setattr(command, "_load", load)
    monkeypatch.setattr(command, "_density", lambda _c, given: given)
    monkeypatch.setattr(results_commands, "_run_fields", lambda _c, _r: ("r_test", b"", {}))
    return session


def test_the_place_the_value_and_the_units_of_each_end(fake: Session) -> None:
    out = fake.execute("results.extrema", field="T", surfaces=["wall"])
    assert (out["run"], out["units"], out["position_units"]) == ("r_test", "K", "m")
    assert out["max"]["value"] == pytest.approx(1.0)
    assert out["max"]["position"] == pytest.approx([0.3, 0.7, 0.0])
    assert (out["max"]["surface"], out["max"]["surface_id"], out["max"]["points"]) == (
        "wall",
        "n_wall",
        1,
    )
    # The corner furthest from the peak: 1 - 0.7^2 - 0.7^2.
    assert out["min"]["value"] == pytest.approx(0.02)
    assert out["min"]["position"] == pytest.approx([1.0, 0.0, 0.0])


def test_a_cut_joins_the_boundaries_and_takes_the_maximum(fake: Session) -> None:
    out = fake.execute("results.extrema", field="T", surfaces=["wall"], planes=[PLANE])
    assert out["surfaces"] == 2
    assert out["max"]["surface_id"] == "slice"
    assert out["max"]["position"] == pytest.approx([0.3, 0.7, 0.5])
    assert out["min"]["surface"] == "wall"


def test_a_flat_field_counts_the_points_that_share_the_value(fake: Session) -> None:
    out = fake.execute("results.extrema", field="U_mag", surfaces=["wall"], planes=[PLANE])
    points = plate(10).positions.shape[0]
    assert out["min"]["points"] == out["max"]["points"] == 2 * points


def test_an_expression_is_read_like_a_field(fake: Session) -> None:
    out = fake.execute("results.extrema", field="x + y", surfaces=["wall"])
    assert out["max"]["position"] == pytest.approx([1.0, 1.0, 0.0])
    assert out["units"] == "m"


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"field": "U", "surfaces": ["wall"]}, "results.vector_field"),
        ({"field": "T", "surfaces": ["roof"]}, "results.no_surface"),
        ({"field": "T", "surfaces": []}, "results.no_surface"),
        ({"field": "T", "planes": [3]}, "validation"),
    ],
)
def test_refusals_carry_codes(fake: Session, params: dict[str, Any], code: str) -> None:
    with pytest.raises(StokesError) as caught:
        fake.execute("results.extrema", **params)
    assert caught.value.code == code


def test_a_model_with_no_boundary_says_what_to_name(fake: Session) -> None:
    with pytest.raises(StokesError, match="name a surface or a plane"):
        fake.execute("results.extrema", field="T")


def test_it_journals_nothing(fake: Session, tmp_path: Path) -> None:
    journal = tmp_path / "journal.jsonl"
    session = Session(journal_path=journal)
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    before = len(list(Journal.read(journal)))
    session.execute("results.extrema", field="T", surfaces=["wall"])
    assert before > 0 and len(list(Journal.read(journal))) == before


def test_values_that_are_not_finite_and_points_no_triangle_uses_are_left_out() -> None:
    surface = plate(2)
    values = np.arange(surface.positions.shape[0], dtype=np.float64)
    values[-1] = np.nan
    stray = Surface("s", np.vstack([surface.positions, [[9.0, 9.0, 9.0]]]), surface.triangles)
    low, high = extrema([(stray, np.append(values, 1e9))])
    assert (low.value, high.value) == (0.0, values[-2])
    with pytest.raises(ReportInvalid, match="no finite value"):
        extrema([(surface, np.full(values.shape, np.nan))])
