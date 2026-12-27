"""Two or more flat cuts as one page that opens in any browser: drag, zoom, read values.

The cuts are what `compare.cut` answers (`stokes.run.side_cuts`): points on the plane, a fan of
triangles per cut cell, the cells' own edges, and one field value per point. The drawing is
`side_by_side.js`, the same file the app bundles, so the page and the app show one picture.

**The page loads nothing.** Its data, its script and its styles are inside it, and its content
policy forbids any request. Names from the project are text to it: they arrive as JSON and reach
the page through `textContent`. Pure functions, headless.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:
    import numpy as np

#: A page over this is refused: a browser would open it slowly and a mail would not carry it.
MAX_PAGE_BYTES = 80 * 1024 * 1024

#: The app's own default map (viridis), nine stops, when the caller names none.
DEFAULT_STOPS: tuple[str, ...] = (
    "#440154",
    "#472d7b",
    "#3b528b",
    "#2c728e",
    "#21918c",
    "#28ae80",
    "#5ec962",
    "#addc30",
    "#fde725",
)


@dataclass(frozen=True)
class Side:
    """One cut: its arrays in metres on the plane, and what a reader is told about it."""

    id: str
    label: str
    note: str
    points: np.ndarray
    triangles: np.ndarray
    edges: np.ndarray
    cells: int = 0
    values: np.ndarray | None = None
    regions: np.ndarray | None = None
    names: tuple[str, ...] = ()
    kinds: tuple[str, ...] = field(default=())
    #: A colour for each of `regions`' numbers, '#rrggbb', where they stand for types of cells
    fills: tuple[str, ...] = field(default=())


def _b64(array: np.ndarray | None, kind: str) -> str:
    import numpy as np

    if array is None:
        return ""
    return base64.b64encode(np.ascontiguousarray(array, dtype=kind).tobytes()).decode("ascii")


def payload(side: Side) -> dict[str, Any]:
    """The cut as JSON: the arrays as base64 of little-endian float32, uint32 and uint8."""
    return {
        "id": side.id,
        "label": side.label,
        "note": side.note,
        "cells": side.cells,
        "names": list(side.names),
        "kinds": list(side.kinds),
        "fills": list(side.fills),
        "points": _b64(side.points, "<f4"),
        "triangles": _b64(side.triangles, "<u4"),
        "edges": _b64(side.edges, "<u4"),
        "values": _b64(side.values, "<f4"),
        "regions": _b64(side.regions, "|u1"),
    }


def value_range(sides: Sequence[Side]) -> tuple[float, float] | None:
    """The least and the largest value on any of the cuts: one scale for all of them."""
    import numpy as np

    found = [
        s.values[np.isfinite(s.values)] for s in sides if s.values is not None and s.values.size
    ]
    found = [v for v in found if v.size]
    if not found:
        return None
    return float(min(v.min() for v in found)), float(max(v.max() for v in found))


def check_stops(stops: Any) -> tuple[str, ...]:  # Any: JSON
    """A colour map's stops, low to high; the default for None."""
    if stops is None:
        return DEFAULT_STOPS
    if (
        not isinstance(stops, list)
        or not 2 <= len(stops) <= 64
        or not all(isinstance(s, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", s) for s in stops)
    ):
        raise ValidationError(
            "colours is 2 to 64 colours as '#rrggbb', low to high", code="compare.invalid"
        )
    return tuple(stops)


def page(
    sides: Sequence[Side],
    *,
    title: str,
    plane: str,
    field_label: str = "",
    units: str = "",
    limits: tuple[float, float] | None = None,
    stops: Sequence[str] = DEFAULT_STOPS,
) -> str:
    """The whole page as text. `plane` and `field_label` are the words a reader sees."""
    from html import escape

    limits = limits or value_range(sides)
    data = {
        "title": title,
        "plane": plane,
        "field": field_label if limits is not None else "",
        "units": units,
        "low": limits[0] if limits else 0.0,
        "high": limits[1] if limits else 1.0,
        "stops": list(stops),
        "sides": [payload(s) for s in sides],
    }
    # `<` never appears inside the data block, so no name can end it early.
    text = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    drawing = (Path(__file__).parent / "side_by_side.js").read_text(encoding="utf-8")
    shell = (Path(__file__).parent / "side_by_side.html").read_text(encoding="utf-8")
    parts = {"TITLE": escape(title), "DRAWING": drawing, "DATA": text}
    # One pass, so a project named "%DATA%" is a name and not a place to put the data.
    html = re.sub(r"%(TITLE|DRAWING|DATA)%", lambda m: parts[m.group(1)], shell)
    if len(html) > MAX_PAGE_BYTES:
        raise ValidationError(
            "the page would be larger than 80 MB; compare fewer meshes at once, or coarser ones",
            code="compare.too_large",
        )
    return html
