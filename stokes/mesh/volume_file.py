"""Any file with a volume mesh in it, read into the one form the rest of Stokes works on.

Headless; numpy only.
"""

from __future__ import annotations

from pathlib import Path

from stokes.mesh import fluent_file
from stokes.mesh.fluent_file import Bodies

#: The suffixes of a Nastran bulk data file.
NASTRAN = (".nas", ".bdf")
#: The suffix of a CGNS file.
CGNS = (".cgns",)


def declared_units(path: Path) -> str | None:
    """The length unit the file itself says it is in, or None."""
    if path.suffix.lower() not in CGNS:
        return None
    from stokes.mesh import cgns_file

    return cgns_file.length_unit(path)


def read_bodies(path: Path) -> Bodies:
    """The mesh of ``path`` and its bodies, or `fluent_file.VolumeFileError`."""
    if path.suffix.lower() in NASTRAN:
        from stokes.mesh import nastran_file

        mesh, notes = nastran_file.read(path)
        ready = fluent_file.bodies(mesh)
        return Bodies(ready.mesh, ready.bodies, (*notes, *ready.notes))
    if path.suffix.lower() in CGNS:
        from stokes.mesh import cgns_file

        mesh, notes = cgns_file.read(path)
        ready = fluent_file.bodies(mesh)
        return Bodies(ready.mesh, ready.bodies, (*notes, *ready.notes))
    return fluent_file.bodies(fluent_file.read(path))
