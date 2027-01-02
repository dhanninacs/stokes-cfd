"""What a mesh can follow in a finished run, by what one is after and not by a field's name.

``heat`` is the temperature. The others are worked out here, because no solver writes them:

- ``wakes``: the total pressure, ``p + rho |U|^2 / 2``. It is the same all through a flow without
  losses, so its jumps show where the flow loses something: shear layers, wakes, boundary layers.
- ``shocks``: the speed over the root of the temperature. For a gas of one kind it is the Mach
  number but for a constant, and a jump's share of all of them does not change with a constant.
- ``free_surface``: the volume fraction of the heavier phase.

Only jumps between neighbours are used (`stokes_agent.solution_sizes`), so none of them needs its
absolute value. numpy, imported where used.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .foamascii import FoamReadError, _text, read_field

CRITERIA = ("wakes", "shocks", "heat", "free_surface")
_KINEMATIC = re.compile(r"\bdimensions\s+\[\s*0\s+2\s+-2\b")
MAX_FILES = 512


def criterion(source: Path, time: str, name: str, mesh: Any) -> Any:  # Any: PolyMesh, numpy array
    """One value for a cell: what the named criterion compares between neighbours."""
    folder = source / time
    if name == "heat":
        return _field(folder, "T", mesh, "heat was not solved for")
    if name == "free_surface":
        return _volume_fraction(folder, mesh)
    speed = _field(folder, "U", mesh, "it has no velocity")
    if name == "shocks":
        if not (folder / "T").is_file() or _kinematic(folder):
            raise FoamReadError("that run is of an incompressible flow, and that has no shocks")
        heat = _field(folder, "T", mesh, "heat was not solved for")
        return (speed**2).sum(axis=1) ** 0.5 / heat.clip(min=1e-9) ** 0.5
    if name != "wakes":
        raise FoamReadError(f"{name!r} is none of {', '.join(CRITERIA)}")
    half = 0.5 * (speed**2).sum(axis=1)
    pressure = _field(folder, "p", mesh, "it has no pressure")
    if _kinematic(folder):
        return pressure + half
    return pressure + half * _field(folder, "rho", mesh, "it wrote no density")


def _kinematic(folder: Path) -> bool:
    """Whether the pressure is divided by the density, as an incompressible solver has it."""
    return _KINEMATIC.search(_text(folder / "p")) is not None


def _field(folder: Path, name: str, mesh: Any, without: str) -> Any:
    if not (folder / name).is_file():
        raise FoamReadError(f"that run has no {name}: {without}")
    return read_field(folder.parent, folder.name, name, mesh).internal


def _volume_fraction(folder: Path, mesh: Any) -> Any:
    names = sorted(p.name for p in list(folder.iterdir())[:MAX_FILES] if p.name[:6] == "alpha.")
    names = [name for name in names if re.fullmatch(r"alpha\.[A-Za-z]\w*", name)]
    if not names:
        raise FoamReadError("that run has no free surface: it has one fluid")
    return _field(folder, names[0], mesh, "")
