"""What this computer's last probe said, read from the session without contacting anything.

`solve.engines` uses it to say which engines' programs are missing here, so a client (the Run
card, an assistant) can tell before a job fails. Kept apart from the commands that use it so a
build without the hosting commands has it too.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext

#: The session extension the host registry lives under (`stokes.api.commands.hosts`).
HOSTS_EXTENSION = "hosts"


def local_record(ctx: CommandContext) -> dict[str, Any] | None:
    """What this computer's probe said in this session (the Run card asks for it), or None.

    **Nothing is contacted**: without a probe in this session this computer counts as usable,
    as it always did.
    """
    registry = ctx.session.extensions.get(HOSTS_EXTENSION)
    cached = getattr(registry, "cached_record", None)
    found = cached("local") if callable(cached) else None
    return found if isinstance(found, dict) else None


def local_programs(record: dict[str, Any]) -> dict[str, Any]:
    """The default install's utilities: program -> path, or None where it looked and found none."""
    wanted = record.get("default_install_id")
    for entry in record.get("installs") or []:
        if isinstance(entry, dict) and entry.get("id") == wanted:
            found = entry.get("utilities")
            return found if isinstance(found, dict) else {}
    return {}
