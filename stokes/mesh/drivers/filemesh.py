"""The mesh a file brought (ADR-0070): staged as it is, checked, and split into its regions.

No mesher runs. The driver reads the part's own source again, gives the outside faces to the
project's boundaries, and writes ``constant/polyMesh``. Several bodies are several cell zones, which
OpenFOAM's `splitMeshRegions` makes into regions exactly as for snappyHexMesh (ADR-0042).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stokes.mesh.drivers.snappy import SnappySnapshot
from stokes.mesh.errors import MeshInvalid

DRIVER_VERSION = "file-1"


@dataclass(frozen=True)
class FilePatch:
    """One boundary, and the faces of the file's bodies it holds."""

    name: str
    type: str
    faces: tuple[tuple[int, int], ...]
    """``(body, face)``: the part's number in the file, and the face's on that part."""


@dataclass(frozen=True)
class FileSnapshot(SnappySnapshot):
    """What the surface meshers' record has, and where the mesh itself is."""

    source: str = ""
    scale: float = 1.0
    """Metres per one of the file's units."""
    cells: int = 0
    patches: tuple[FilePatch, ...] = ()
    region_names: dict[int, str] = field(default_factory=dict)
    """The region of each body, by its number in the file; empty for one body."""


def write(snap: FileSnapshot) -> dict[str, str]:
    """The case: the mesh, and what the split reads."""
    import numpy as np

    from stokes.mesh import fluent_file
    from stokes.mesh.drivers.blockmesh import _control_dict
    from stokes.mesh.drivers.snappy import _region_files

    source = Path(snap.source)
    try:
        ready = fluent_file.bodies(fluent_file.read(source))
        patches = []
        for patch in snap.patches:
            held = [ready.bodies[body].faces[face].faces for body, face in patch.faces]
            patches.append(fluent_file.Patch(patch.name, patch.type, np.concatenate(held)))
        # The default region's cells are in no zone: that is how `splitMeshRegions` knows it
        zones = [
            (name, ready.bodies[body].cells)
            for body, name in sorted(snap.region_names.items())
            if name != snap.default_region
        ]
        files = fluent_file.foam_files(ready.mesh, patches, snap.scale, zones)
    except (OSError, IndexError) as exc:
        raise MeshInvalid(
            f"{source.name} is not the file that was imported any more; import it again",
            details={"code": "mesh.file_changed", "path": str(source)},
        ) from exc
    files["system/controlDict"] = _control_dict()
    if snap.zones:
        split = _region_files(snap)
        files |= {path: text for path, text in split.items() if "topoSet" not in path}
    return files


def steps(snap: FileSnapshot) -> list[dict[str, Any]]:  # Any: JSON steps
    """The quality check, then the split."""
    run: list[dict[str, Any]] = [
        {"name": "checkMesh", "argv": ["checkMesh"], "timeout_s": 1800, "parse": "checkMesh"}
    ]
    if snap.zones:
        run.append(
            {
                "name": "splitMeshRegions",
                "argv": [
                    "splitMeshRegions",
                    "-cellZones",
                    "all",
                    "-defaultRegion",
                    snap.default_region,
                ],
                "timeout_s": 1800,
                "parse": "splitMeshRegions",
            }
        )
    return run


def cell_count(snap: FileSnapshot) -> int:
    """The file's own count."""
    return snap.cells


def patch_types(snap: FileSnapshot) -> dict[str, str]:
    """Patch name -> its type in the boundary file."""
    return {patch.name: patch.type for patch in snap.patches}
