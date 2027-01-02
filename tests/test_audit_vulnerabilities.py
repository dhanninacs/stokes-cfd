"""The vulnerability gate (ADR-0067): what passes, what does not, and when an exception ends."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import audit_vulnerabilities as gate  # noqa: E402

EXCEPTION = {"package": "Pillow", "id": "CVE-1", "adr": "ADR-0067", "reason": "not reachable"}


def package(*vulns: dict[str, Any], name: str = "pillow") -> dict[str, Any]:  # Any: JSON
    return {"name": name, "version": "13.0.0", "vulns": list(vulns)}


def flaw(name: str = "CVE-1", fixes: tuple[str, ...] = (), aliases: tuple[str, ...] = ()) -> Any:
    return {"id": name, "fix_versions": list(fixes), "aliases": list(aliases)}


def test_a_clean_environment_passes() -> None:
    assert gate.judge([package(name="numpy")], []) == ([], [])


def test_an_unlisted_advisory_fails_fixed_or_not() -> None:
    problems, _ = gate.judge([package(flaw(), flaw("CVE-2", ("14.0",)))], [])
    assert problems == ["pillow 13.0.0: CVE-1 (no fix yet)", "pillow 13.0.0: CVE-2 (fixed in 14.0)"]


def test_an_exception_covers_its_advisory_and_nothing_else() -> None:
    problems, accepted = gate.judge([package(flaw(), flaw("CVE-2"))], [EXCEPTION])
    assert problems == ["pillow 13.0.0: CVE-2 (no fix yet)"]
    assert accepted == ["pillow 13.0.0: CVE-1, no fix yet (ADR-0067)"]
    assert gate.judge([package(flaw(), name="other")], [EXCEPTION])[0]


def test_an_advisory_is_known_by_its_alias() -> None:
    problems, accepted = gate.judge([package(flaw("GHSA-x", aliases=("CVE-1",)))], [EXCEPTION])
    assert problems == [] and len(accepted) == 1


def test_an_exception_ends_when_a_fix_is_published() -> None:
    problems, _ = gate.judge([package(flaw(fixes=("13.0.1",)))], [EXCEPTION])
    assert problems == [
        "pillow 13.0.0: CVE-1 is fixed in 13.0.1: update it and remove its exception"
    ]


def test_an_exception_left_behind_fails_and_one_for_an_absent_package_does_not() -> None:
    assert "remove its exception" in gate.judge([package()], [EXCEPTION])[0][0]
    assert gate.judge([package(name="numpy")], [EXCEPTION]) == ([], [])


def test_an_audit_that_says_nothing_is_not_a_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        stdout, stderr = "", "no network"

    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: Broken())
    with pytest.raises(SystemExit, match="no network"):
        gate.report()


def test_every_exception_gives_its_reason_and_an_adr_that_exists() -> None:
    for entry in gate.load_exceptions():
        assert list((ROOT / "docs/adr").glob(f"{entry['adr']}-*.md")), entry


def test_an_exception_without_a_reason_is_refused(tmp_path: Path) -> None:
    held = tmp_path / "exceptions.toml"
    held.write_text('[[exception]]\npackage = "x"\nid = "CVE-1"\nadr = "ADR-0067"\n', "utf-8")
    with pytest.raises(SystemExit, match="needs reason"):
        gate.load_exceptions(held)


def test_nothing_here_calls_the_flawed_pillow_function() -> None:
    """CVE-2026-137940, fixed in Pillow 13.1.0: an installation may still hold an older one."""
    call = re.compile(r"\bimport\s+ImageMath|\bImageMath\s*\.")
    offenders = [
        str(path.relative_to(ROOT))
        for folder in ("stokes", "agent", "tools")
        for path in (ROOT / folder).rglob("*.py")
        if call.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    assert offenders == []
