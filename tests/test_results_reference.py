"""Measured data on a plot: `results.reference_*` through `Session.execute`, and its numerics.

The file is untrusted, so most of these are refusals: too big, not text, a cell that is not a finite
number, a unit that cannot lie on the plot's axis. The difference is checked against values worked
out by hand.
"""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path

import numpy as np
import pytest

from stokes.api import Session, replay
from stokes.api.journal import Journal
from stokes.errors import StokesError
from stokes.post import reference

CSV = "y [mm], U (m/s)\n# measured on Monday\n10, 2.0\n0, 0.0\n5, 1.5\n"


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def add(session: Session, **over: object) -> dict:
    values: dict = {"name": "PIV", "plot": "line", "field": "U_mag", "text": CSV}
    return session.execute("results.reference_add", **{**values, **over})


def refused(session: Session, **over: object) -> StokesError:
    with pytest.raises(StokesError) as caught:
        add(session, **over)
    return caught.value


# ------------------------------------------------------------------------------- the commands


def test_a_table_is_kept_in_SI_sorted_and_undoes_in_one_step(session: Session) -> None:
    made = add(session, source="D:\\lab\\piv.csv")
    assert made["x"] == pytest.approx([0.0, 0.005, 0.01]) and made["y"] == [0.0, 1.5, 2.0]
    assert (made["x_units"], made["y_units"], made["x_label"]) == ("mm", "m/s", "y")
    assert made["source"] == "piv.csv"
    node = session.require_project().get(made["id"])
    assert node.path.startswith("/reference_data/")
    session.execute("history.undo")
    assert session.execute("results.reference_list") == {"references": []}
    assert session.require_project().find("/reference_data") is None


def test_the_preview_names_the_columns_and_stores_nothing(session: Session) -> None:
    seen = session.execute("results.reference_preview", data=b64(CSV.encode("utf-16")))
    assert seen["columns"] == [{"name": "y", "units": "mm"}, {"name": "U", "units": "m/s"}]
    assert seen["rows"] == 3 and seen["first"][0] == ["10", "2.0"]
    assert session.execute("results.reference_list") == {"references": []}


def test_list_filters_and_says_what_fits_the_plot(session: Session) -> None:
    add(session)
    add(session, name="p", field="p", y_units="Pa")
    assert len(session.execute("results.reference_list")["references"]) == 2
    only = session.execute("results.reference_list", plot="line", field="p", units="m2/s2")
    # A pressure in Pa is not a pressure over density: it is listed, and not drawn.
    assert [(r["name"], r["fits"]) for r in only["references"]] == [("p", False)]
    assert session.execute("results.reference_list", units="m/s", field="U_mag")["references"][0][
        "fits"
    ]
    add(session, name="r", plot="xy", axis="radius")
    for axis, names in (("radius", ["r"]), ("x", [])):
        found = session.execute("results.reference_list", plot="xy", axis=axis)["references"]
        assert [r["name"] for r in found] == names
    with pytest.raises(StokesError):
        session.execute("results.reference_list", plot="pie")


def test_remove_by_name_and_the_unknown(session: Session) -> None:
    made = add(session)
    assert session.execute("results.reference_remove", reference="PIV")["id"] == made["id"]
    with pytest.raises(StokesError) as caught:
        session.execute("results.reference_remove", reference="PIV")
    assert caught.value.code == "results.reference_unknown"


def test_it_is_saved_and_replayed_and_no_file_holds_the_path(tmp_path: Path) -> None:
    journal = tmp_path / "journal.jsonl"
    first = Session(journal_path=journal)
    first.execute("project.new", name="demo", path=str(tmp_path / "demo"))
    made = add(first, source="/data/secret-folder/piv.csv")
    first.execute("project.save")
    files = [f for f in tmp_path.rglob("*") if f.is_file()]
    assert journal in files
    assert not any(b"secret-folder" in f.read_bytes() for f in files)

    reopened = Session()
    reopened.execute("project.open", path=str(tmp_path / "demo.stokes"))
    assert reopened.execute("results.reference_list")["references"] == [{**made, "fits": True}]

    second = Session()
    second.execute("project.new", name="demo", path=str(tmp_path / "again"))
    replay(second, [r for r in Journal.read(journal) if "reference" in r["command"]])
    assert second.execute("results.reference_list") == reopened.execute("results.reference_list")


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"text": "1,2\n3,nan\n", "x_units": "m", "y_units": "m/s"}, "results.reference_invalid"),
        ({"text": "1,2\n3,1e999\n", "x_units": "m", "y_units": "m/s"}, "results.reference_invalid"),
        ({"text": "1,2\n3,\n", "x_units": "m", "y_units": "m/s"}, "results.reference_invalid"),
        ({"text": "1;2\n1,5;3\n", "x_units": "m", "y_units": ""}, "results.reference_invalid"),
        ({"text": "1,2\n1,2,3\n", "x_units": "m", "y_units": ""}, "results.reference_invalid"),
        ({"text": "# nothing\n"}, "results.reference_invalid"),
        ({"text": "only\n1\n"}, "results.reference_invalid"),
        ({"x_column": 3}, "results.reference_invalid"),
        ({"x_column": "U", "x_units": "m"}, "results.reference_invalid"),
        ({"text": None}, "results.reference_invalid"),
        ({"text": None, "data": "%%%"}, "results.reference_invalid"),
        ({"text": None, "data": b64(b"\xff\xfe\xfa")}, "results.reference_encoding"),
        ({"text": None, "data": b64(b"PK\x03\x04,\x00")}, "results.reference_encoding"),
        (
            {"text": None, "data": b64("y,\xb5\n1,2\n".encode("latin-1"))},
            "results.reference_encoding",
        ),
        ({"text": "1,2\n"}, "results.reference_units"),
        ({"x_units": "s"}, "results.reference_units"),
        ({"y_units": "furlongz"}, "results.reference_units"),
        ({"y_units": "__import__('os')"}, "results.reference_units"),
        ({"plot": "wall_plus"}, "results.reference_units"),
        ({"plot": "pie"}, "results.reference_plot"),
        ({"plot": "xy"}, "results.reference_plot"),
        ({"plot": "xy", "axis": "w"}, "results.reference_plot"),
        ({"axis": "x"}, "results.reference_plot"),
        ({"name": " "}, "results.reference_name"),
        ({"name": "a\nb"}, "results.reference_name"),
    ],
)
def test_a_bad_table_is_refused_with_a_code(session: Session, over: dict, code: str) -> None:
    assert refused(session, **over).code == code
    assert session.execute("results.reference_list") == {"references": []}


def test_the_refusal_names_the_line(session: Session) -> None:
    caught = refused(session, text="y [mm],U [m/s]\n1,2\n\n3,fast\n")
    assert "line 4" in caught.message and "fast" in caught.message


def test_the_size_and_the_rows_are_capped(session: Session) -> None:
    big = "1,2\n" * (reference.MAX_FILE_BYTES // 4 + 1)
    assert "KB" in refused(session, text=big).message
    assert "KB" in refused(session, text=None, data=b64(big.encode())).message
    rows = "".join(f"{i},1\n" for i in range(5001))
    assert "5001 rows" in refused(session, text=rows, x_units="m", y_units="m/s").message
    # The largest set that is taken still fits the node and one journal line.
    made = add(session, text="".join(f"{i / 3!r},{i / 7!r}\n" for i in range(5000)),
               x_units="mm", y_units="m/s")  # fmt: skip
    assert len(made["x"]) == 5000 and len(json.dumps(made)) < 1024 * 1024


def test_a_taken_name_is_refused(session: Session) -> None:
    add(session)
    assert refused(session).code == "results.reference_name"


# ------------------------------------------------------------------------------ the difference


def test_the_difference_is_the_hand_value(session: Session) -> None:
    """Curve y = 100 x from 0 to 0.02: at 0, 5 and 10 mm it is 0, 0.5 and 1; measured 0, 1.5, 2."""
    add(session)
    got = session.execute(
        "results.reference_compare", reference="PIV", x=[0.0, 0.02], y=[0.0, 2.0], units="m/s"
    )
    assert (got["points"], got["outside"]) == (3, 0)
    assert got["max"] == pytest.approx(1.0) and got["mean"] == pytest.approx(-2 / 3)
    assert got["rms"] == pytest.approx(math.sqrt(2 / 3))
    assert got["scale"] == 2.0 and got["max_relative"] == pytest.approx(0.5)


def test_points_past_the_curve_are_counted_not_extrapolated(session: Session) -> None:
    add(session)
    ask = {"reference": "PIV", "units": "m/s"}
    got = session.execute("results.reference_compare", x=[0.004, 0.006], y=[1.5, 1.5], **ask)
    assert (got["points"], got["outside"]) == (1, 2) and got["max"] == pytest.approx(0.0)
    none = session.execute("results.reference_compare", x=[1.0, 2.0], y=[0.0, 0.0], **ask)
    assert none["points"] == 0 and none["max"] is None and none["rms"] is None


@pytest.mark.parametrize(
    ("x", "y", "units", "code"),
    [
        ([0, 1], [0, 1], "Pa", "results.reference_units"),
        ([0, 0, 1], [0, 1, 2], "m/s", "results.reference_curve"),
        ([0, 1, 2], [0, None, 2], "m/s", "results.reference_curve"),
        ([0, 1], [0], "m/s", "results.reference_curve"),
        ([0], [0], "m/s", "results.reference_curve"),
    ],
)
def test_a_curve_that_cannot_be_compared_is_refused(
    session: Session, x: list, y: list, units: str, code: str
) -> None:
    add(session)
    with pytest.raises(StokesError) as caught:
        session.execute("results.reference_compare", reference="PIV", x=x, y=y, units=units)
    assert caught.value.code == code


def test_a_temperature_keeps_its_offset() -> None:
    assert reference.to_si([0.0, 100.0], "degC") == pytest.approx([273.15, 373.15])
    xs, _ys = reference.curve([0, 1], [2, 3])
    assert xs.dtype == np.float64
