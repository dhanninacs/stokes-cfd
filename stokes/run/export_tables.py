"""A run's numbers as CSV files (`results.export`): one header row with units, SI values.

Pure functions from what the commands and the host answer to text, and one that writes a file.
A value that does not exist is an empty cell, never a zero. Numbers are written with the digits that
read back to the same float.

Import rule: standard library and `stokes.run.monitors`.
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from stokes.run.monitors import MAX_ROWS, parse_table

_UNSAFE = re.compile(r"[^A-Za-z0-9_.\-]+")
MAX_NAME = 80


def cell(value: Any) -> str:  # Any: JSON scalar
    """A value as a CSV cell: nothing for None and for a number that is not one."""
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else ""
    if isinstance(value, (list, tuple)):
        return " ".join(cell(item) for item in value)
    return str(value)


def header(name: str, units: str | None) -> str:
    return f"{name} [{units}]" if units else name


def write_csv(path: Path, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
    """Write one table; how many rows it has. UTF-8 with a mark, so a spreadsheet reads it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(value) for value in row])
            count += 1
    return count


def file_name(text: str, taken: set[str]) -> str:
    """A monitor's or a patch's name as a CSV file name, unique ignoring case."""
    base = _UNSAFE.sub("_", text).strip("._")[:MAX_NAME] or "table"
    name, index = base, 2
    while name.lower() in taken:
        name, index = f"{base}_{index}", index + 1
    taken.add(name.lower())
    return f"{name}.csv"


def streams_table(reply: Mapping[str, Any]) -> tuple[list[str], list[list[Any]]]:  # Any: JSON
    """`results.streams` as one row per fluid stream."""
    units = reply.get("units") or {}
    columns = (
        ("region", None, "region"),
        ("inlets", None, "inlets"),
        ("outlets", None, "outlets"),
        ("flow_in", "mass_flow", "mass_flow"),
        ("flow_out", "mass_flow", "mass_flow_out"),
        ("pressure_in", "pressure", "p_in"),
        ("pressure_out", "pressure", "p_out"),
        ("pressure_drop", "pressure", "pressure_drop"),
        ("temperature_in", "temperature", "T_in"),
        ("temperature_out", "temperature", "T_out"),
        ("heat", "heat", "heat"),
    )
    names = [header(name, units.get(unit) if unit else None) for name, unit, _key in columns]
    rows = [[row.get(key) for _name, _unit, key in columns] for row in reply.get("streams") or []]
    return names, rows


def residual_table(blocks: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[list[Any]]]:
    """The solver's residual blocks: the iteration, the time, then a column per quantity."""
    residuals = list(dict.fromkeys(k for b in blocks for k in b.get("residuals") or {}))
    continuity = list(dict.fromkeys(k for b in blocks for k in b.get("continuity") or {}))
    columns = ["iteration", "time", *residuals, *(f"continuity_{name}" for name in continuity)]
    rows = [
        [
            block.get("iteration"),
            block.get("time"),
            *((block.get("residuals") or {}).get(name) for name in residuals),
            *((block.get("continuity") or {}).get(name) for name in continuity),
        ]
        for block in blocks
    ]
    return columns, rows


def monitor_table(text: str) -> tuple[list[str], list[list[float]]]:
    """A function object's file whole: `parse_table` thins a plot's rows, an export keeps them."""
    lines = text.splitlines()
    head = [line for line in lines if line.lstrip().startswith("#")]
    body = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    columns: list[str] = []
    rows: list[list[float]] = []
    for start in range(0, len(body), MAX_ROWS):
        table = parse_table("\n".join([*head, *body[start : start + MAX_ROWS]]))
        if not table.columns or (columns and table.columns != columns):
            continue
        columns = table.columns
        rows.extend(list(row) for row in zip(*table.values, strict=True))
    return columns, rows
