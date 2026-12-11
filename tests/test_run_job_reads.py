"""Reading a long job file back: the monitors' last row and the whole residual history.

A run of 14,766 steps (an 8-core hydrogen flame, 2026-12-06) wrote a 3.6 MB residual history and
monitor files past 256 kB; read from their start only, its time and last residuals were those of
30 % of the way through and a 293 K inlet read 2.9 (a value cut mid-number).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.run import executors


class FileRunner:
    """`runner.call("job.read", ...)` over one local file, as the agent answers it; ``old`` is an
    agent that does not take ``offset``."""

    def __init__(self, path: Path, old: bool = False) -> None:
        self.path, self.old, self.calls = path, old, 0

    def call(self, method: str, **params: Any) -> dict[str, Any]:  # Any: the agent's JSON
        assert method == "job.read"
        self.calls += 1
        if self.old and "offset" in params:
            raise RuntimeError("unexpected keyword argument 'offset'")
        raw = self.path.read_bytes()
        offset = int(params.get("offset", 0))
        start = max(0, len(raw) + offset) if offset < 0 else min(offset, len(raw))
        piece = raw[start : start + int(params["max_bytes"])]
        return {
            "text": piece.decode(),
            "size": len(raw),
            "offset": start,
            "truncated": start > 0 or start + len(piece) < len(raw),
        }


@pytest.fixture
def monitor(tmp_path: Path) -> Path:
    path = tmp_path / "surfaceFieldValue.dat"
    rows = "".join(f"{i * 1e-5:.5f}\t2.93000000e+02\t1.0132{i % 10}000e+05\n" for i in range(20000))
    path.write_text("# Time\taverage(T)\taverage(p)\n" + rows)
    return path


def test_the_last_row_of_a_long_monitor_is_read_whole(
    monitor: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(executors, "MAX_MONITOR_BYTES", 4096)
    values = executors._last_values(FileRunner(monitor), "j", "p", 2)
    assert values == [293.0, 101329.0]


def test_an_older_agent_gives_its_start_less_the_cut_line(
    monitor: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``offset`` the start is read; the line the cap cut is not taken for a value."""
    monkeypatch.setattr(executors, "MAX_MONITOR_BYTES", 100)
    text = executors.read_tail(FileRunner(monitor, old=True), "j", "p", 100)
    assert text is not None and text.endswith("\n")
    last = text.splitlines()[-1].split()
    assert float(last[1]) == 293.0


def test_the_history_is_read_whole_in_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "residuals.jsonl"
    path.write_text("".join(f'{{"iteration": {i}, "time": {i * 2e-5}}}\n' for i in range(5000)))
    monkeypatch.setattr(executors, "HISTORY_PIECE_BYTES", 10_000)
    runner = FileRunner(path)
    blocks = executors._read_history(runner, "j")
    assert len(blocks) == 5000 and blocks[-1]["time"] == pytest.approx(0.09998)
    assert runner.calls > 10
    old = executors._read_history(FileRunner(path, old=True), "j")
    assert 0 < len(old) < 5000  # an older agent: its first piece, and no piece twice
