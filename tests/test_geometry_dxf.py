"""Outlines read from DXF drawings (ADR-0065), against areas worked out by hand."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.geometry.dxf import read_drawing
from stokes.implicit.profile2d import curves_of, loops_of


def _dxf(folder: Path, body: str, units: int | None = 4) -> Path:
    """A drawing of the entities in ``body``: `NAME code=value code=value ...` a line."""
    lines = []
    if units is not None:
        lines += ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", str(units), "0", "ENDSEC"]
    lines += ["0", "SECTION", "2", "ENTITIES"]
    for row in body.strip().splitlines():
        name, *pairs = row.split()
        lines += ["0", name]
        for pair in pairs:
            lines += pair.split("=")
    lines += ["0", "ENDSEC", "0", "EOF"]
    path = folder / "part.dxf"
    path.write_bytes("\r\n".join(lines).encode("ascii"))
    return path


def _area(drawing: Any) -> float:
    """Outer loops less the holes, m2."""
    total = 0.0
    for loop in loops_of(curves_of(drawing.entities, 1000.0)):
        for (x, y), (u, v) in zip(loop, [*loop[1:], loop[0]], strict=True):
            total += 0.5 * (x * v - u * y)
    return total * 1e-6


SLOT = """
LWPOLYLINE 8=cut 90=4 70=1 10=0 20=0 10=40 20=0 42=1 10=40 20=10 10=0 20=10 42=1
CIRCLE 8=holes 10=20 20=5 40=2
TEXT 8=notes 10=0 20=0 1=slot
"""


def test_a_slot_with_a_hole(tmp_path: Path) -> None:
    """Two straight sides and two half circles, as a polyline with bulges."""
    drawing = read_drawing(_dxf(tmp_path, SLOT))
    wanted = (40 * 10 + math.pi * 5**2 - math.pi * 2**2) * 1e-6
    assert _area(drawing) == pytest.approx(wanted, rel=2e-3)
    assert drawing.layers == {"cut": 1, "holes": 1} and drawing.skipped == {"TEXT": 1}
    only = read_drawing(_dxf(tmp_path, SLOT), layers=["CUT"])
    assert _area(only) == pytest.approx((400 + math.pi * 25) * 1e-6, rel=2e-3)


def test_loose_lines_and_arcs_are_joined(tmp_path: Path) -> None:
    """A quarter disc drawn in three pieces whose ends miss each other by a hair, in inches."""
    body = """
    LINE 10=0 20=0 11=2 21=0
    LINE 10=0.00001 20=2 11=0 21=0.00001
    ARC 10=0 20=0 40=2 50=0 51=90
    """
    drawing = read_drawing(_dxf(tmp_path, body, units=1))
    assert _area(drawing) == pytest.approx(math.pi * 0.0508**2 / 4, rel=2e-3)
    assert drawing.joined >= 2


def test_an_ellipse_a_spline_and_a_mirrored_polyline(tmp_path: Path) -> None:
    ellipse = read_drawing(_dxf(tmp_path, "ELLIPSE 10=5 20=5 11=4 21=3 40=0.5 41=0 42=6.283185307"))
    assert _area(ellipse) == pytest.approx(math.pi * 5 * 2.5 * 1e-6, rel=2e-3)
    # A quadratic Bezier from (0, 0) by (1, 2) to (2, 0) over its chord: 4/3 of an area unit
    curve = """
    SPLINE 71=2 40=0 40=0 40=0 40=1 40=1 40=1 10=0 20=0 10=1 20=2 10=2 20=0
    LINE 10=2 20=0 11=0 21=0
    """
    assert _area(read_drawing(_dxf(tmp_path, curve))) == pytest.approx(4 / 3 * 1e-6, rel=2e-3)
    back = "LWPOLYLINE 230=-1 70=1 10=-3 20=0 10=-1 20=0 10=-1 20=1"
    drawing = read_drawing(_dxf(tmp_path, back))
    assert _area(drawing) == pytest.approx(1e-6)
    assert min(e["a"][0] for e in drawing.entities) == pytest.approx(1e-3)


def test_what_is_not_an_outline_is_refused(tmp_path: Path) -> None:
    with pytest.raises(StokesError, match="no lines, arcs or curves"):
        read_drawing(_dxf(tmp_path, "TEXT 1=hello"))
    bad = tmp_path / "bad.dxf"
    bad.write_bytes(b"AutoCAD Binary DXF\r\n\x1a\x00")
    with pytest.raises(StokesError, match="binary DXF"):
        read_drawing(bad)
    bad.write_text("ISO-10303-21;\nHEADER;\n")
    with pytest.raises(StokesError, match="not a DXF drawing"):
        read_drawing(bad)
    with pytest.raises(StokesError, match="not a number"):
        read_drawing(_dxf(tmp_path, "LINE 10=0 20=nan 11=1 21=0"))


def test_the_command_answers_with_the_call_that_builds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    path = str(_dxf(tmp_path, SLOT))
    said = session.execute("geometry.read_drawing", path=path, depth="3 [mm]")
    assert (said["loops"], said["problem"]) == (2, "")
    assert said["size"] == pytest.approx([0.05, 0.01], rel=1e-3)
    open_ = str(_dxf(tmp_path, "LINE 10=0 20=0 11=5 21=0"))
    said = session.execute("geometry.read_drawing", path=open_)
    assert "not closed" in said["problem"] and "next" not in said
    with pytest.raises(StokesError, match=r"not a \.dxf file"):
        session.execute("geometry.read_drawing", path=str(tmp_path / "part.step"))


def test_the_answers_own_call_builds_the_solid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("OCP", reason="needs the cad extra (OCP)")
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", name="p")
    path = str(_dxf(tmp_path, SLOT))
    call = session.execute("geometry.read_drawing", path=path, depth="3 [mm]")["next"]
    built = session.execute(call["command"], **call["params"])
    assert built["ok"], built
    volume = (400 + math.pi * 25 - math.pi * 4) * 3e-9
    assert built["bodies"][0]["volume"] == pytest.approx(volume, rel=2e-3)
