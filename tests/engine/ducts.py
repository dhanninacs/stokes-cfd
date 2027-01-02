"""A box duct along x with its inlet, outlet and walls tagged, for the engine tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def make_duct(session: Any, folder: Path, length: float, side: float) -> str:
    """Build and save it (metres), meshed as a part; the part's id. No flow is set."""
    from tools.e2e_support import _faces_by_side, _output_part

    session.execute("project.new", path=str(folder), name="duct")
    made = session.execute(
        "operation.create",
        type="primitive",
        params={"shape": "box", "size": [length, side, side], "position": [0, 0, 0]},
        wait=True,
    )
    part = _output_part(session, made)
    faces = _faces_by_side(session, part)
    for name in ("inlet", "outlet", "walls"):
        session.execute(
            "tag.create", name=name, members=[{"part": part, "faces": faces[name]}], kind="boundary"
        )
    session.execute("mesh.configure", values={"domain": "part", "domain_part": part})
    return str(part)


def check_log(job: Path) -> str:
    """What a job's mesh check said: the fast check's log, or checkMesh's on older installs."""
    return next(p for p in (job / "log.check", job / "log.checkMesh") if p.is_file()).read_text()
