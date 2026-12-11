"""The long validation sweep (docs/plans/FAST-TURB-1-VALIDATION.md): every case, closure and
fidelity of the baseline, each in its own process, appended to a JSON-lines file.

About two hours of GPU time, so it runs only when asked for: ``STOKES_FAST_SWEEP=<file>`` names the
results file (cases already in it are skipped), then ``python -m tests.fast_validation report
<file>`` prints the table. ``gpu`` and ``slow`` like every long GPU test.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.fast_validation.__main__ import main, sweep_specs

pytestmark = [pytest.mark.gpu, pytest.mark.slow]


def test_the_baseline_sweep_runs_every_case() -> None:
    target = os.environ.get("STOKES_FAST_SWEEP")
    if not target:
        pytest.skip("STOKES_FAST_SWEEP=<results file> runs the two-hour sweep")
    out = Path(target)
    assert main(["sweep", "--out", str(out)]) == 0
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line]
    assert len(rows) >= len(sweep_specs())
    assert all(row.get("frames_per_section", 8) >= 8 for row in rows)
    # A refusal is a result (the table says so); a row is either its figures or its error.
    assert all("f" in row or "error" in row for row in rows)
