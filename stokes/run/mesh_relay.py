"""Carry a mesh from the host that made it to the host that will solve on it (ADR-0060, step 1c).

**Why a relay.** A solve copies its mesh out of the mesh job (`copy_from`), which only works inside
one agent: a run sent to another machine (a cloud GPU, say) found no such job there. Hosts do not
hold credentials for each other, so the mesh comes through this computer: the mesh host packs it
(`job.export`, the same packing Export uses, `include=["mesh"]`: every `polyMesh`, the regions' and
`cellToRegion`), this computer fetches the zip with its checksum, and the files go up with the
solve's own case (`staging.stage`, chunked through `job.put`).

**The zip is untrusted input.** Every name is checked: relative, no `..`, under `constant/`, and a
mesh file (a `polyMesh` member or `cellToRegion`); the total is bounded by the agent's own limit for
one job, so a relay that could not be staged is refused before it is fetched.
"""

from __future__ import annotations

import secrets
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from stokes.log import fields, get_logger
from stokes.run.artifacts import fetch_artifact
from stokes.run.errors import SolveInvalid

log = get_logger(__name__)

#: The most a relayed mesh may hold, unpacked: the agent's limit for one job (`MAX_JOB_BYTES`).
MAX_RELAY_BYTES = 1024 * 1024 * 1024
#: The most whatever the solving host allows: the files pass through this computer's memory.
MOST_RELAYED_BYTES = 4 * 1024 * 1024 * 1024
#: How long the mesh host may take to pack the mesh.
PACK_TIMEOUT_S = 1800.0


def mesh_member(name: str) -> bool:
    """Whether a zip member is a mesh file a solve may receive."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != "constant":
        return False
    return "polyMesh" in path.parts[1:-1] or path.name == "cellToRegion"


def read_mesh_zip(zipped: Path, limit: int = MAX_RELAY_BYTES) -> dict[str, bytes]:
    """The mesh files of a host's export zip, every name and the total checked."""
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(zipped) as archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        total = sum(info.file_size for info in members)
        if total > limit:
            raise SolveInvalid(
                f"the mesh is {total / 1e9:.1f} GB, over the {limit / 1e9:.1f} GB one job can "
                "take; mesh on the machine that will solve instead",
                code="run.mesh_too_large_to_relay",
                details={"bytes": total, "limit": limit},
            )
        for info in members:
            if not mesh_member(info.filename):
                raise SolveInvalid(
                    f"the mesh host sent {info.filename!r}, which is not a mesh file",
                    code="run.mesh_relay_refused",
                    details={"name": info.filename[:200]},
                )
            files[info.filename] = archive.read(info)
    if not any("polyMesh" in name for name in files):
        raise SolveInvalid("the mesh host sent no polyMesh", code="run.mesh_relay_refused")
    return files


def relay_mesh(
    source: Any,  # Any: the Runner protocol
    mesh_job: str,
    limit: int = MAX_RELAY_BYTES,
) -> dict[str, bytes]:
    """The mesh of ``mesh_job`` on ``source``, as files to stage with a solve elsewhere.

    ``limit`` is what one job may hold on the host that will SOLVE: its owner's own setting when
    the agent reports one (`stokes.run.upload.host_job_limit`), else the old 1 GiB. It is held to
    `MOST_RELAYED_BYTES` here.
    """
    limit = min(limit, MOST_RELAYED_BYTES)
    token = secrets.token_hex(6)
    reply = source.call(
        "job.export",
        job=mesh_job,
        token=token,
        include=["mesh"],
        times="none",
        timeout=PACK_TIMEOUT_S,
    )
    try:
        size = int(reply["size"])
        if size > limit:
            raise SolveInvalid(
                f"the packed mesh is {size / 1e9:.1f} GB, over the "
                f"{limit / 1e9:.1f} GB one job can take there; mesh on the machine that will "
                "solve instead",
                code="run.mesh_too_large_to_relay",
                details={"bytes": size},
            )
        with tempfile.TemporaryDirectory(prefix="stokes-relay-") as scratch:
            zipped = Path(scratch) / "mesh.zip"
            fetch_artifact(
                source, mesh_job, str(reply["artifact"]), zipped, str(reply["sha256"]), size
            )
            files = read_mesh_zip(zipped, limit)
    finally:
        try:
            source.call("job.export_drop", job=mesh_job, token=token, timeout=30.0)
        except Exception:
            log.debug("no relay export to drop on the mesh host", exc_info=True)
    log.info("relayed a mesh", extra=fields(job=mesh_job, files=len(files), bytes=size))
    return files
