"""A job's record file while another program has it open, which Windows refuses to rename."""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes_agent import jobs


def test_a_record_open_elsewhere_is_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses the rename while a virus scanner has the record open: a finished job must
    not end as failed for that."""
    waited: list[float] = []
    monkeypatch.setattr(jobs.time, "sleep", waited.append)
    refused = [PermissionError("open elsewhere")] * 6
    plain = Path.replace

    def busy(self: Path, target: Path) -> Path:
        if refused:
            raise refused.pop()
        return plain(self, target)

    monkeypatch.setattr(Path, "replace", busy)
    folder = tmp_path / "jobs" / "j_0123456789ab"
    folder.mkdir(parents=True)
    jobs.write_state(folder, {"state": "done"})
    assert jobs.read_record(jobs.record_file(folder)) == {"state": "done"}
    assert len(waited) == 6 and sum(waited) > 0.5

    refused = [PermissionError("held for good")] * 50
    with pytest.raises(PermissionError, match="held for good"):
        jobs.write_state(folder, {"state": "failed"})
