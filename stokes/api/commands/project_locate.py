"""`project.locate`: which folder on this machine a dropped project is.

A browser gives a dropped folder's name and contents but never its path, and a project is opened by
path. The window sends the name and the digest of the folder's `project.json`; the projects Stokes
already knows of - the recent list and the projects folder - are compared with both. **The digest
decides, not the name**: two folders called `duct.stokes` are ordinary, and opening the other one
would be worse than asking. Nothing outside those two places is searched or read.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError

_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@command(
    "project.locate",
    params=(
        ParamDef("name", "string", description="The folder's name, such as duct.stokes."),
        ParamDef("sha256", "string", description="The sha256 of its project.json, hexadecimal."),
    ),
    requires_project=False,
    mutates=False,
)
def project_locate(ctx: CommandContext, name: str, sha256: str) -> dict[str, Any]:  # Any: JSON
    """The known projects with this folder name and this exact project.json: `{paths}`.

    Searches the recent list and the projects folder only. One path is the dropped project; none
    means Stokes has not opened it before, and several are identical copies to choose between."""
    del ctx
    from stokes.model.browse import MAX_ENTRIES, projects_folder
    from stokes.model.persist import PROJECT_FILE
    from stokes.model.recent import read_recent

    if not name or name in (".", "..") or any(c in name for c in "/\\\0"):
        raise ValidationError("name is one folder's name", details={"parameter": "name"})
    if not _DIGEST.match(sha256):
        raise ValidationError("sha256 is 64 hexadecimal digits", details={"parameter": "sha256"})
    known = [Path(entry.path) for entry in read_recent()][:MAX_ENTRIES]
    found: dict[str, None] = {}
    for folder in (*known, projects_folder() / name):
        if folder.name.lower() != name.lower():
            continue
        try:
            resolved = folder.resolve()
            with (resolved / PROJECT_FILE).open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
        except OSError:
            continue  # moved or gone since it was listed
        if digest == sha256:
            found[str(resolved)] = None
    return {"paths": list(found)}
