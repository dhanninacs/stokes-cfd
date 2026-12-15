"""Measured data for a plot: reading a table of columns from a file nobody has checked, converting
two of them to SI, and the difference between the points and a computed curve.

**The file is untrusted.** It is decoded strictly (UTF-8, or UTF-16 with its mark), capped in bytes,
rows and columns, and every cell of the two columns used must be a finite number; the refusal names
the row. Nothing is guessed: a decimal comma is refused rather than read as a separator.

**The difference** is computed minus measured at each measured position inside the curve's range,
the curve taken as straight between its samples. With ``d_i`` those differences and ``n`` of them:
``max = max |d_i|``, ``rms = sqrt(sum(d_i^2) / n)`` and ``mean = sum(d_i) / n``: the definitions of
the largest deviation, the root mean square and the bias. Points outside the curve are counted,
never extrapolated to.

Pure and headless: numpy and the units registry only, imported inside the functions.
"""

from __future__ import annotations

import base64
import binascii
import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError

if TYPE_CHECKING:  # pragma: no cover - typing only
    import numpy as np

#: The largest file read: 5000 rows of a wide export fit, and one journal line still holds it.
MAX_FILE_BYTES = 512 * 1024
MAX_COLUMNS = 64
#: The most curve samples a comparison takes (a monitor's history is at most 20,000 rows).
MAX_CURVE_POINTS = 20_000
#: The rows a preview hands back.
PREVIEW_ROWS = 5

_UNIT_IN_HEAD = re.compile(r"^(.*?)\s*(?:\[([^\[\]]*)\]|\(([^()]*)\))\s*$")


class ReferenceInvalid(StokesError):
    """A file or a pair of columns that cannot be measured data, saying where and why."""

    code = "results.reference_invalid"


@dataclass(frozen=True)
class Table:
    """The file as columns of text: ``heads`` (names) and ``rows``, with each row's line number."""

    heads: tuple[str, ...]
    units: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    lines: tuple[int, ...]


def decode(text: str | None, data: str | None) -> str:
    """The table's text from ``text`` as given, or from ``data``, a file's bytes in base64."""
    if (text is None) == (data is None):
        raise ReferenceInvalid("give the table as text, or a file's bytes as data, not both")
    if text is not None:
        if len(text.encode("utf-8", "surrogatepass")) > MAX_FILE_BYTES:
            raise ReferenceInvalid(_too_big())
        body = text
    else:
        assert data is not None
        if len(data) > MAX_FILE_BYTES * 4 // 3 + 4:
            raise ReferenceInvalid(_too_big())
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ReferenceInvalid("the file's bytes are not base64") from exc
        utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        try:
            body = raw.decode("utf-16" if utf16 else "utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ReferenceInvalid(
                "the file is not UTF-8 text; save it as CSV UTF-8 and import it again",
                code="results.reference_encoding",
            ) from exc
    body = body.removeprefix("\ufeff")
    if any(ord(c) < 32 and c not in "\t\r\n" for c in body):
        raise ReferenceInvalid(
            "the file is not plain text (a spreadsheet file?); save it as CSV UTF-8",
            code="results.reference_encoding",
        )
    return body


def _too_big() -> str:
    return f"the table is over {MAX_FILE_BYTES // 1024} KB; keep only the rows and columns compared"


def _number(cell: str) -> float | None:
    try:
        return float(cell) if "_" not in cell else None
    except ValueError:
        return None


def _splitter(line: str) -> str | None:
    """The separator of a table from its first line: tab, semicolon, comma, else spaces (None)."""
    return next((s for s in ("\t", ";", ",") if s in line), None)


def _head(cell: str, index: int) -> tuple[str, str]:
    """A heading as its name and the unit it states, ``y [mm]`` or ``U (m/s)``."""
    text = cell.strip()
    match = _UNIT_IN_HEAD.match(text)
    name, unit = (match.group(1), match.group(2) or match.group(3) or "") if match else (text, "")
    return (name.strip() or f"column {index + 1}")[:MAX_HEAD], unit.strip()[:MAX_HEAD]


#: The longest column name or unit kept (the node's own text limit).
MAX_HEAD = 120


def read_table(body: str) -> Table:
    """The table in ``body``. Blank lines and lines starting with ``#`` or ``%`` are skipped; a
    first line with a cell that is not a number is the heading."""
    lines = [
        (number, line.strip("\r"))
        for number, line in enumerate(body.split("\n"), start=1)
        if line.strip() and line.lstrip()[0] not in "#%"
    ]
    if not lines:
        raise ReferenceInvalid("the table has no rows")
    separator = _splitter(lines[0][1])
    cells = [
        (n, tuple(c.strip().strip('"').strip() for c in line.strip(" ").split(separator)))
        for n, line in lines
    ]
    width = len(cells[0][1])
    if not 2 <= width <= MAX_COLUMNS:
        raise ReferenceInvalid(f"the table needs 2 to {MAX_COLUMNS} columns; it has {width}")
    first = cells[0][1]
    headed = any(_number(c) is None for c in first)
    heads = [_head(c, i) if headed else (f"column {i + 1}", "") for i, c in enumerate(first)]
    body_rows = cells[1:] if headed else cells
    if not body_rows:
        raise ReferenceInvalid("the table has a heading and no rows")
    for number, row in body_rows:
        if len(row) != width:
            raise ReferenceInvalid(
                f"line {number} has {len(row)} columns where the first has {width} (use a "
                "decimal point, not a comma)",
                details={"line": number},
            )
    return Table(
        heads=tuple(h for h, _u in heads),
        units=tuple(u for _h, u in heads),
        rows=tuple(r for _n, r in body_rows),
        lines=tuple(n for n, _r in body_rows),
    )


def column_index(table: Table, column: str | int) -> int:
    """A column by its heading or by its number, the first being 1."""
    if isinstance(column, str) and column in table.heads:
        if table.heads.count(column) > 1:
            raise ReferenceInvalid(f"two columns are called {column!r}; give its number")
        return table.heads.index(column)
    try:
        at = int(column)
    except ValueError:
        at = 0
    if not 1 <= at <= len(table.heads):
        raise ReferenceInvalid(
            f"there is no column {column!r}; the table has {', '.join(table.heads)}",
            details={"column": column},
        )
    return at - 1


def column_values(table: Table, index: int, limit: int) -> list[float]:
    """One column as finite floats; the first cell that is not one is refused by its line."""
    if len(table.rows) > limit:
        raise ReferenceInvalid(f"the table has {len(table.rows)} rows; at most {limit} are kept")
    out: list[float] = []
    for line, row in zip(table.lines, table.rows, strict=True):
        value = _number(row[index])
        if value is None or not math.isfinite(value):
            raise ReferenceInvalid(
                f"line {line}, {table.heads[index]}: {row[index][:40]!r} is not a finite number",
                details={"line": line, "column": table.heads[index]},
            )
        out.append(value)
    return out


def _parsed_units(units: str) -> Any:  # Any: pint.Unit
    from stokes.post.calculator import unit_text
    from stokes.units.registry import ureg

    text = units.strip()
    if text in ("", "-", "1"):
        return ureg().dimensionless
    # A unit is a product of names and powers: letters, digits and these signs, nothing that runs.
    if len(text) > 40 or not re.fullmatch(r"[A-Za-zµμ°%0-9 ./*^()+-]+", text):
        raise ReferenceInvalid(f"unknown unit {units!r}", code="results.reference_units")
    try:
        return ureg().parse_units(unit_text(text))
    except Exception as exc:  # pint raises several types of its own for a bad unit
        raise ReferenceInvalid(
            f"unknown unit {units!r}; write it like mm, m/s or Pa", code="results.reference_units"
        ) from exc


def to_si(values: list[float], units: str) -> list[float]:
    """``values`` given in ``units``, in SI base units."""
    import numpy as np

    from stokes.units.registry import ureg

    found = ureg().Quantity(np.asarray(values, dtype=np.float64), _parsed_units(units))
    out = [float(v) for v in found.to_base_units().magnitude]
    if not all(math.isfinite(v) for v in out):
        raise ReferenceInvalid("a value is too large in SI units")
    return out


def same_dimension(a: str, b: str) -> bool:
    """Whether two unit texts measure the same thing (``mm`` and ``m``; not ``Pa`` and
    ``m2/s2``, a pressure and a pressure over density)."""
    return bool(_parsed_units(a).dimensionality == _parsed_units(b).dimensionality)


def curve(x: list[Any], y: list[Any]) -> tuple[np.ndarray, np.ndarray]:  # Any: JSON, unchecked
    """The computed curve as arrays: finite pairs, x strictly increasing. A sample with no value
    (NaN or null) splits nothing here: it is refused, as a gap cannot be interpolated over."""
    import numpy as np

    if len(x) != len(y) or not 2 <= len(x) <= MAX_CURVE_POINTS:
        raise ReferenceInvalid(
            f"the curve needs two equally long lists of 2 to {MAX_CURVE_POINTS} numbers",
            code="results.reference_curve",
        )
    numbers = [*x, *y]
    if any(isinstance(v, bool) or not isinstance(v, int | float) for v in numbers):
        raise ReferenceInvalid("the curve has a gap", code="results.reference_curve")
    xs, ys = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    if not (np.all(np.isfinite(xs)) and np.all(np.isfinite(ys))) or not np.all(np.diff(xs) > 0):
        raise ReferenceInvalid(
            "the curve must have one value at each x, in order (a cloud of points does not)",
            code="results.reference_curve",
        )
    return xs, ys


def difference(
    measured_x: list[float], measured_y: list[float], x: np.ndarray, y: np.ndarray
) -> dict[str, Any]:  # Any: JSON
    """Computed minus measured at the measured positions (see the module's head).

    Answers ``{points, outside, max, max_at, rms, mean, scale, max_relative, rms_relative}``; the
    relative values divide by ``scale``, the largest measured magnitude of the points compared, and
    are None when that is zero. With no point inside the curve every statistic is None.
    """
    import numpy as np

    mx = np.asarray(measured_x, dtype=np.float64)
    my = np.asarray(measured_y, dtype=np.float64)
    # A part in 10^9 of the span: the end point of a duct typed as 5 mm is the curve's own end.
    slack = 1e-9 * float(x[-1] - x[0])
    inside = (mx >= x[0] - slack) & (mx <= x[-1] + slack)
    used = int(inside.sum())
    out: dict[str, Any] = {"points": used, "outside": int(mx.size - used)}
    keys = ("max", "max_at", "rms", "mean", "scale", "max_relative", "rms_relative")
    out.update(dict.fromkeys(keys))
    if used == 0:
        return out
    gap = np.interp(mx[inside], x, y) - my[inside]
    at = int(np.argmax(np.abs(gap)))
    scale = float(np.max(np.abs(my[inside])))
    largest, rms = float(abs(gap[at])), float(np.sqrt(np.mean(gap**2)))
    out.update(
        max=largest, max_at=float(mx[inside][at]), rms=rms, mean=float(gap.mean()), scale=scale
    )
    if scale > 0:
        out.update(max_relative=largest / scale, rms_relative=rms / scale)
    return out
