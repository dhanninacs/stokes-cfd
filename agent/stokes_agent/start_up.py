"""A solve that starts from a few iterations of a thicker fluid (ADR-0022 addendum 2027-01-01).

Steady natural convection in a closed space can blow up from rest. Its case carries a second
`controlDict` and a second `physicalProperties` beside its own, for the thicker fluid
(`stokes.compile.of14.start_up`). :func:`begin` puts them in place; the solver then runs; and
:func:`end` puts the case's own back, gives `0/` the last cell values the thicker fluid wrote, and
removes the times it wrote, so the real run starts at 0 like any other.

Headless; the standard library only. Touches this job's own folder and the two files named here.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .foamascii import FoamReadError
from .start_fields import take_fields

ENDING = ".startUp"
#: Where the case's own file waits meanwhile.
OWN = ".run"
FILES = ("system/controlDict", "constant/physicalProperties")


def _file(job_dir: Path, rel: str) -> Path:
    path = job_dir / rel
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise FoamReadError(f"{rel} is not a file of the case")
    return path


def begin(job_dir: Path) -> str:
    """The thicker fluid's files in the place of the case's own, which are kept beside them."""
    for rel in FILES:
        _file(job_dir, rel)
        _file(job_dir, rel + ENDING)
    for rel in FILES:
        (job_dir / rel).replace(job_dir / (rel + OWN))
        shutil.copy2(job_dir / (rel + ENDING), job_dir / rel)
    return "the thicker fluid of the start-up is in place: " + " ".join(FILES)


def end(job_dir: Path) -> str:
    """The case's own files back, and `0/` with the values the thicker fluid reached."""
    times = _written(job_dir)
    if not times:
        raise FoamReadError("the start-up wrote no fields")
    for rel in FILES:
        _file(job_dir, rel + OWN).replace(job_dir / rel)
    said = take_fields(job_dir, job_dir, times[-1].name, "same")
    for folder in times:
        shutil.rmtree(folder)
    return said


def _written(job_dir: Path) -> list[Path]:
    """The iterations written, oldest first; `0` is not one."""
    found = [
        path
        for path in job_dir.iterdir()
        if path.name.isdigit() and int(path.name) > 0 and path.is_dir() and not path.is_symlink()
    ]
    return sorted(found, key=lambda path: int(path.name))
