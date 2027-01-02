"""A machine that is a host for a while: listed, checked, asked whether it works, and dropped again.

Shared by every way of borrowing one (ADR-0078). Called from worker threads.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.run import ssh, ssh_hosts
from stokes.run.hosts import HostRegistry

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session

ACTIVE = ("queued", "running", "cancelling")


class BorrowedHost:
    """One session's side of it."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._registry = HostRegistry.of(session)

    def _list(
        self,
        name: str,
        address: str,
        port: int,
        login: Path,
        *,
        user: str,
        python: str,
        trust: Callable[[ssh_hosts.SshHost], None],
    ) -> None:
        record = ssh_hosts.SshHost(
            name=ssh_hosts.check_name(name),
            host=ssh_hosts.check_host(address),
            user=user,
            port=port,
            key=ssh_hosts.check_key(login.as_posix()) or "",
            python=python,
            added=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        # Trusted before it is listed: nothing may connect to it unchecked.
        trust(record)
        kept = [held for held in ssh_hosts.read_hosts() if held.name != name]
        ssh_hosts.write_hosts([*kept, record])
        self._registry.refresh_hosts()

    def remove(self, name: str) -> None:
        from stokes.api.commands.host import _forget_key

        held = ssh_hosts.read_hosts()
        mine = next((record for record in held if record.name == name), None)
        if mine is not None:
            ssh_hosts.write_hosts([record for record in held if record.name != name])
            _forget_key(mine)
            ssh.forget_signers(mine)
        self._registry.guard_jobs(name, None)
        self._registry.refresh_hosts()

    def check(self, name: str) -> str:
        from stokes.run.host_check import check_host

        report = check_host(self._registry, name)
        self._registry.remember_check(name, report)
        if report.get("gpu_ready"):
            return ""
        missing = report.get("missing") or []
        return str(missing[0].get("what") or missing[0].get("id")) if missing else "not ready"

    def _jobs(self, name: str) -> list[dict[str, Any]]:  # Any: JSON
        reply = self._registry.runner(name).call("job.list", timeout=20.0)
        return list(reply.get("jobs") or [])

    def busy(self, name: str) -> bool | None:
        from stokes.run.exporter import ExportService

        exports = self._session.extensions.get("exports")
        if isinstance(exports, ExportService):
            with contextlib.suppress(Exception):
                if exports.get(None).state == "running":
                    return True
        try:
            return any(job.get("state") in ACTIVE for job in self._jobs(name))
        except Exception:
            return None

    def stop_runs(self, name: str) -> None:
        from stokes.run.store import RunStore

        store = RunStore.of(self._session)
        running = store.running()
        if running is not None and running.host == name:
            store.stop_run(running.id)
