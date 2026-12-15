"""The pictures a client sends for a results report, checked before any reaches the file.

The front end is the only place that can draw a saved view or a plot as it is on screen, so
`run.report` takes pictures from it. They are untrusted: each must be a PNG by its signature and
header, and the count, each size and the total are capped, so a report stays a file that can be
mailed and one call fits the server's 16 MB message. **PNG only**: an SVG can carry a script, and a
report is opened in a browser.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any

from stokes.errors import StokesError
from stokes.post.report import ReportImage

#: What a figure may be: a picture of the model, or a plot.
FIGURE_KINDS: tuple[str, ...] = ("view", "plot")
MAX_FIGURES = 40
MAX_FIGURE_BYTES = 4 * 1024 * 1024
#: The total, decoded: 10 MB is 13.4 MB of base64, inside one WebSocket message.
MAX_TOTAL_BYTES = 10 * 1024 * 1024
MAX_CAPTION = 300
MAX_SIDE = 16384

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class FigureInvalid(StokesError):
    """A picture a report cannot take, saying which and why."""

    code = "run.report_figure"


def _png(data: str, where: str) -> bytes:
    """``data`` (base64) as a PNG's bytes: its signature and a header with a sensible size."""
    if len(data) > MAX_FIGURE_BYTES * 4 // 3 + 4:
        raise FigureInvalid(f"{where} is over {MAX_FIGURE_BYTES // 1024**2} MB; make it smaller")
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FigureInvalid(f"{where} is not base64") from exc
    if not raw.startswith(_SIGNATURE) or raw[12:16] != b"IHDR":
        raise FigureInvalid(f"{where} is not a PNG picture")
    width, height = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
        raise FigureInvalid(f"{where} says it is {width} x {height} pixels")
    return raw


def read_figures(figures: list[Any] | None) -> tuple[ReportImage, ...]:  # Any: JSON, unchecked
    """The figures of a call, ``[{caption, kind, data}]``, checked; refused as a whole."""
    given = figures or []
    if len(given) > MAX_FIGURES:
        raise FigureInvalid(f"a report takes at most {MAX_FIGURES} pictures; {len(given)} given")
    out: list[ReportImage] = []
    total = 0
    for number, item in enumerate(given, start=1):
        where = f"picture {number}"
        if not isinstance(item, dict) or not isinstance(item.get("data"), str):
            raise FigureInvalid(f"{where} must be an object with a caption, a kind and data")
        kind, caption = item.get("kind", "view"), item.get("caption", "")
        if kind not in FIGURE_KINDS:
            raise FigureInvalid(f"{where}'s kind is one of {', '.join(FIGURE_KINDS)}")
        if not isinstance(caption, str) or len(caption) > MAX_CAPTION:
            raise FigureInvalid(f"{where}'s caption is text of at most {MAX_CAPTION} characters")
        raw = _png(item["data"], where)
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise FigureInvalid(
                f"the pictures are over {MAX_TOTAL_BYTES // 1024**2} MB together; leave some out"
            )
        out.append(ReportImage(caption=caption, data=raw, kind=str(kind)))
    return tuple(out)
