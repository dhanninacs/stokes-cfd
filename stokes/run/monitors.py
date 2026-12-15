"""What a run's function objects wrote, as tables a client can plot (plan T-311).

OpenFOAM's function objects write `postProcessing/<function>/<time>/<file>.dat`: comment lines
starting `#`, the last of which names the columns (`# Time   p   U`), then one row per write. A
vector or tensor value is written in parentheses, `(1 0 0)`, and becomes one column per component
(`U_x`, `U_y`, `U_z`; `_0`, `_1`, ... past three). A row that does not read as numbers is skipped,
not guessed at.

**Bounded**: at most `MAX_TABLE_BYTES` of a file is read by the agent, at most `MAX_ROWS` rows are
kept (every n-th past that, so the whole run stays on the plot) and at most `MAX_COLUMNS` columns.

**The user's monitors** (ADR-0023 addendum 2026-12-15) are read from the same files. A run keeps
what it measured in its record (`monitor_records`: the label, the unit, and where the value is), so
a run reads back the same after the model has changed. `series` turns a file's text into that
number at every iteration and `summary` into its last value and its average.

Import rules: standard library and `stokes.compile` only. Headless.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

#: The suffixes of the files offered as monitors.
TABLE_SUFFIXES: tuple[str, ...] = (".dat", ".xy", ".csv")
MAX_TABLE_BYTES = 1024 * 1024
MAX_ROWS = 20000
MAX_COLUMNS = 64
_COMPONENTS = ("x", "y", "z")
_GROUP_RE = re.compile(r"\(([^()]*)\)")


@dataclass
class Table:
    """One monitor file as columns of floats."""

    columns: list[str] = field(default_factory=list)
    values: list[list[float]] = field(default_factory=list)
    truncated: bool = False

    def to_json(self) -> dict[str, object]:
        return {
            "columns": self.columns,
            "values": dict(zip(self.columns, self.values, strict=True)),
            "truncated": self.truncated,
        }


def is_table(path: str) -> bool:
    """Whether a `postProcessing/` file is one this reader plots."""
    return path.lower().endswith(TABLE_SUFFIXES)


def monitor_name(path: str) -> str:
    """The name a client shows: the path under `postProcessing/`."""
    return path.removeprefix("postProcessing/")


def _cells(line: str) -> list[list[str]]:
    """A data row as cells; a parenthesised group is one cell of several components."""
    cells: list[list[str]] = []
    position = 0
    for match in _GROUP_RE.finditer(line):
        cells.extend([word] for word in line[position : match.start()].replace(",", " ").split())
        cells.append(match.group(1).replace(",", " ").split())
        position = match.end()
    cells.extend([word] for word in line[position:].replace(",", " ").split())
    return cells


def _names(header: list[str], shapes: list[int]) -> list[str]:
    """Column names: the header's, with a component suffix for each component of a group."""
    names: list[str] = []
    for index, width in enumerate(shapes):
        base = header[index] if index < len(header) else f"col{index}"
        if width == 1:
            names.append(base)
        else:
            suffixes = _COMPONENTS if width <= len(_COMPONENTS) else [str(n) for n in range(width)]
            names.extend(f"{base}_{suffix}" for suffix in suffixes[:width])
    return names


def parse_table(text: str) -> Table:
    """The columns and values of one function-object file. Never raises."""
    header: list[str] = []
    rows: list[list[float]] = []
    shapes: list[int] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            words = line.lstrip("#").split()
            if words and not rows:
                header = words
            continue
        cells = _cells(line)
        widths = [len(cell) for cell in cells]
        if shapes is None:
            shapes = widths
        if widths != shapes:
            continue
        try:
            row = [float(word) for cell in cells for word in cell]
        except ValueError:
            continue
        if not all(math.isfinite(value) for value in row):
            continue
        rows.append(row)
    table = Table()
    if shapes is None or not rows:
        return table
    names = _names(header, shapes)[:MAX_COLUMNS]
    if len(rows) > MAX_ROWS:
        stride = math.ceil(len(rows) / MAX_ROWS)
        rows = rows[::stride]
        table.truncated = True
    table.columns = names
    table.values = [[row[index] for row in rows] for index in range(len(names))]
    return table


# ---------------------------------------------------------------- the user's monitors

#: What `run.monitor` calls a user's monitor: this prefix and its name, never a file name.
USER_PREFIX = "monitor:"
#: The function objects' folders that are read here and not offered as raw tables: a user's
#: monitor, the parts of a difference, and the helpers (`stokes.compile.monitors`).
_OWN_FOLDERS = re.compile(
    r"(?:^|/)(?:mon_[A-Za-z0-9_]+(?:\.region[12])?|monitor(?:Speed|Flux)\w*)/"
)
#: Iterations a summary averages over when the monitor does not say.
DEFAULT_WINDOW = 50
#: `stokes.compile.monitors.NOT_FOUND`: a probe in no cell.
NOT_FOUND = 1e300

Rows = list[tuple[float, float]]


def is_user_table(path: str) -> bool:
    """Whether a `postProcessing/` file belongs to a user's monitor rather than to the case."""
    return _OWN_FOLDERS.search(monitor_name(path)) is not None


def monitor_records(snap: Any) -> list[dict[str, Any]]:  # Any: SolveSnapshot
    """What a run's record keeps of each monitor: enough to read and print it without the model."""
    from stokes.compile.monitors import after_run, reading

    return [
        {
            "name": m.name,
            "kind": m.kind,
            "label": m.label,
            "unit": m.unit,
            "scale": m.scale,
            "window": m.window or DEFAULT_WINDOW,
            "stop": m.tolerance > 0,
            "after_run": after_run(snap),
            **reading(m).to_json(),
        }
        for m in snap.user_monitors
    ]


def _time_of(path: str) -> float | None:
    parts = path.split("/")
    try:
        return float(parts[-2])
    except (ValueError, IndexError):
        return None


def files_of(record: dict[str, Any], paths: list[str]) -> list[str]:
    """A monitor's files among a job's outputs, oldest time folder first (a resumed run or a
    restart writes a new folder)."""
    start = f"postProcessing/{record['folder']}/"
    mine = [
        (at, path)
        for path in paths
        if path.startswith(start)
        and path.endswith(f"/{record['file']}")
        and (at := _time_of(path)) is not None
    ]
    return [path for _at, path in sorted(mine)]


def series(record: dict[str, Any], texts: list[str]) -> Rows:
    """``(iteration or time, value)`` in the user's unit, from a monitor's files in order. The row
    of the initial field (time 0) is left out, and so is a row whose probe found no cell."""
    columns, weights = list(record["columns"]), list(record["weights"])
    scale, norm = float(record["scale"]), bool(record["norm"])
    offset = float(record.get("offset") or 0.0)
    rows: dict[float, float] = {}
    for text in texts:
        for line in text.splitlines():
            words = line.replace("(", " ").replace(")", " ").split()
            if not words or words[0].startswith("#"):
                continue
            try:
                at = float(words[0])
                picked = [float(words[1 + c]) for c in columns]
            except (ValueError, IndexError):
                continue
            if any(not math.isfinite(v) or abs(v) > NOT_FOUND for v in picked) or at <= 0:
                continue
            value = (
                math.sqrt(sum(v * v for v in picked))
                if norm
                else sum(w * v for w, v in zip(weights, picked, strict=True)) - offset
            )
            rows[at] = value * scale
    return sorted(rows.items())


def summary(record: dict[str, Any], rows: Rows) -> dict[str, Any]:
    """The last value, the average over the last ``window`` rows and how far they spread."""
    tail = [value for _at, value in rows[-int(record.get("window") or DEFAULT_WINDOW) :]]
    if not tail:
        return {"value": None, "average": None, "averaged": 0, "spread": None, "at": None}
    return {
        "value": tail[-1],
        "average": math.fsum(tail) / len(tail),
        "averaged": len(tail),
        "spread": max(tail) - min(tail),
        "at": rows[-1][0],
    }


def thinned(rows: Rows, limit: int) -> Rows:
    """At most about ``limit`` rows, evenly, the last one always among them."""
    if len(rows) <= limit:
        return rows
    stride = math.ceil(len(rows) / limit)
    kept = rows[::stride]
    return kept if kept[-1] == rows[-1] else [*kept, rows[-1]]


def fluid_constants(snap: Any) -> dict[str, dict[str, float]]:  # Any: SolveSnapshot
    """What the sums need of each fluid, by mesh region ("" for one region): the density, the
    kinematic viscosity and the operating pressure an absolute pressure includes. The executor
    keeps it in the run's record, so a later change of material cannot change an old run's force."""
    cases = {r.name: r.fluid for r in snap.regions if r.fluid is not None} or {"": snap}
    out: dict[str, dict[str, float]] = {}
    for region, case in cases.items():
        # No one density: a gas's varies, and two fluids have one each (ADR-0059).
        varies = (case.energy and case.density_model == "ideal_gas") or case.two_phase is not None
        nu = case.mu / case.rho if case.energy and case.rho > 0 else case.nu
        out[region] = {
            "density": 0.0 if varies else case.rho,
            "nu": nu,
            "p_ref": case.p_ref if case.energy else 0.0,
        }
    return out
