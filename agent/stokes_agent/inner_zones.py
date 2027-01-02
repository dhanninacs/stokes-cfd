"""Volumes set apart inside a fluid region of a multi-region mesh (ADR-0057).

snappyHexMesh gives each cell one zone, and `splitMeshRegions -cellZones all` makes a region of
every zone, so a porous block inside a channel would be split off the channel. Two steps keep it in:

* **fold**, before the split: the block's cells join their host's zone and the block's zone leaves
  `cellZones`. Its cells are kept in `constant/innerZones.json`. Cells of the host that the block
  cut off from the host's own walk join too (a block that fills its channel leaves the downstream
  half in no zone): **the host is the pieces of the mesh, bounded by the regions' own zone faces,
  that hold a cell of the block**. Its zone as snappyHexMesh left it is not trusted: the walk out of
  a block that touches a solid crosses the solid's wall and calls the solid by the host's name
  (measured: a chip over a porous block became water, and the split found one region).
* **apart**, after it: each region's mesh gets its volumes as cell zones. The split keeps the cells
  of a region in their order in the whole mesh (`stokes_agent.regions`), so the region's cell is the
  rank of the whole mesh's cell in `constant/cellToRegion`; the region's index there is the one of
  the block's own cells, and the count is checked against the region's mesh.

Only ASCII is read and written, only inside the job folder. Numpy and the standard library.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from .foamascii import inner_neighbours
from .zones import MAX_BYTES, _label_list, _write_zones, _zones, components

#: Where the fold keeps the volumes' cells until the split is done.
KEPT = "innerZones.json"
_FACE_ZONE = re.compile(
    rb"(\w+)\s*\{\s*faceLabels\s+List<label>\s*(\d+)\s*\(([^)]*)\)\s*;[^}]*\}", re.S
)


def _face_zones(path: Path) -> dict[str, np.ndarray]:
    """The `faceZones` file's faces by zone; nothing when the mesh has no such file."""
    if not path.is_file() or path.is_symlink():
        return {}
    data = path.read_bytes()[:MAX_BYTES]
    out: dict[str, np.ndarray] = {}
    for match in _FACE_ZONE.finditer(data):
        faces = np.array(match.group(3).split(), dtype=np.int64)
        if faces.size != int(match.group(2)):
            raise ValueError(f"face zone {match.group(1).decode()!r} does not hold its count")
        out[match.group(1).decode()] = faces
    return out


def fold_zones(case_dir: Path, hosts: dict[str, str]) -> str:
    """Put each inner zone named in ``hosts`` into its host's zone; a report, a line each."""
    mesh = Path(case_dir) / "constant" / "polyMesh"
    owner = _label_list(mesh / "owner")
    neighbour = inner_neighbours(_label_list(mesh / "neighbour"))
    head, zones, tail = _zones(mesh / "cellZones")
    cells = dict(zones)
    missing = [name for name in hosts if name not in cells or cells[name].size == 0]
    if missing:
        raise ValueError(f"the mesh has no cells for {', '.join(sorted(missing))}")
    n_cells = int(max(owner.max(initial=-1), neighbour.max(initial=-1))) + 1
    walls = [f for name, f in _face_zones(mesh / "faceZones").items() if name not in hosts]
    open_face = np.ones(neighbour.size, dtype=bool)
    for faces in walls:
        open_face[faces[faces < neighbour.size]] = False
    piece = components(
        np.arange(n_cells), owner[: neighbour.size][open_face], neighbour[open_face], n_cells
    )
    outer = {name: held for name, held in cells.items() if name not in hosts}
    lines: list[str] = []
    for host in dict.fromkeys(hosts.values()):
        if host not in outer:
            continue  # the default region: the cells in no zone, as the volumes' now are
        inner = [name for name, where in hosts.items() if where == host]
        volume = np.concatenate([cells[name] for name in inner])
        others = [held for name, held in outer.items() if name != host]
        own = np.isin(piece, np.unique(piece[volume]))
        for held in others:
            own[held] = False
        found = np.flatnonzero(own)
        wrong = np.setdiff1d(outer[host], found).size
        lines.append(
            f"{', '.join(inner)}: {volume.size} cells in {host}, {found.size} in all "
            f"({outer[host].size} before, {wrong} of them not its own)"
        )
        outer[host] = found
    kept = {name: cells[name].tolist() for name in hosts}
    (mesh.parent / KEPT).write_text(json.dumps(kept), encoding="ascii")
    _write_zones(mesh / "cellZones", head, list(outer.items()), tail)
    return "\n".join(lines)


def region_zones(case_dir: Path, hosts: dict[str, str]) -> str:
    """Write the folded volumes as cell zones of their hosts' own meshes; a report."""
    constant = Path(case_dir) / "constant"
    kept = json.loads((constant / KEPT).read_text(encoding="ascii"))
    where = _label_list(constant / "cellToRegion")
    by_host: dict[str, list[tuple[str, np.ndarray]]] = {}
    for name, host in hosts.items():
        cells = np.asarray(kept[name], dtype=np.int64)
        index = np.unique(where[cells])
        if index.size != 1:
            raise ValueError(f"{name} lies in {index.size} regions of the split mesh, not one")
        members = np.flatnonzero(where == index[0])
        own = constant / host / "polyMesh"
        count = int(_label_list(own / "owner").max(initial=-1)) + 1
        if count != members.size:
            raise ValueError(f"region {host} has {count} cells, the split counted {members.size}")
        by_host.setdefault(host, []).append((name, np.searchsorted(members, np.sort(cells))))
    lines: list[str] = []
    for host, zones in by_host.items():
        head = (
            "FoamFile\n{\n    format      ascii;\n    class       cellZoneList;\n"
            f'    location    "constant/{host}/polyMesh";\n    object      cellZones;\n}}\n'
        )
        _write_zones(
            constant / host / "polyMesh" / "cellZones", head.encode("ascii"), zones, b")\n"
        )
        lines += [f"{host}: {name}, {cells.size} cells" for name, cells in zones]
    return "\n".join(lines)
