"""`host.keygen` and `host.usage` (ADR-0062, M2 and M7).

No network and no host: `ssh-keygen` is a fake that writes files unless the real one is asked for
by name, and "checked" hosts are what a check would have left in the session's registry.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.run import ssh_keys
from stokes.run.hosts import HostRegistry

PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakePublicKeyForTestsOnlyFakePublicKeyForTe"
PRIVATE_MARK = "PRIVATE-KEY-MATERIAL-MUST-NOT-LEAVE-THE-FILE"
FINGERPRINT = "SHA256:dGVzdC1rZXktZmluZ2VycHJpbnQ"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    monkeypatch.setenv("STOKES_HOME", str(path))
    monkeypatch.setenv("STOKES_USER_HOME", str(path / "user"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setattr("stokes.run.hosts.wsl_host_names", lambda: [])
    return path


class FakeKeygen:
    """`ssh-keygen` as far as this module uses it: make a pair, print a public key, fingerprint."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(ssh_keys.shutil, "which", lambda tool: f"/usr/bin/{tool}")
        monkeypatch.setattr(ssh_keys, "run_local", self.run)

    def run(self, argv: list[str], **more: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        out = ""
        if "-t" in argv:
            target = Path(argv[argv.index("-f") + 1])
            target.write_text(PRIVATE_MARK + "\n", encoding="utf-8")
            if os.name != "nt":
                target.chmod(0o644)  # worse than the real tool, so the narrowing is exercised
            comment = argv[argv.index("-C") + 1]
            target.with_name(target.name + ".pub").write_text(f"{PUBLIC} {comment}\n")
        elif "-y" in argv:
            out = PUBLIC + "\n"
        elif "-lf" in argv:
            out = f"256 {FINGERPRINT} stokes-host-key (ED25519)\n"
        return subprocess.CompletedProcess(argv, 0, out, "")


# ------------------------------------------------------------------ host.keygen


def test_keygen_makes_one_pair_and_returns_only_the_public_half(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tool = FakeKeygen()
    tool.install(monkeypatch)
    reply = Session().execute("host.keygen")

    private = home / "ssh" / "id_ed25519"
    assert reply["created"] is True
    assert reply["key"] == private.as_posix()
    assert reply["public_key"] == f"{PUBLIC} stokes-host-key"
    assert reply["fingerprint"] == FINGERPRINT and reply["type"] == "ssh-ed25519"
    assert "authorized_keys" in reply["install"]
    assert private.is_file() and private.with_name("id_ed25519.pub").is_file()
    # The private key is in its file and nowhere else: not in the reply, not in the log.
    assert PRIVATE_MARK not in str(reply)
    assert PRIVATE_MARK not in caplog.text
    make = next(argv for argv in tool.calls if "-t" in argv)
    assert make[make.index("-t") + 1] == "ed25519"
    assert make[make.index("-N") + 1] == "", "no passphrase: every ssh call is BatchMode"
    assert make[make.index("-C") + 1] == "stokes-host-key", "the default comment names the machine"


@pytest.mark.skipif(os.name == "nt", reason="mode bits are not meaningful on Windows")
def test_the_private_key_and_its_folder_are_kept_to_the_owner(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeKeygen().install(monkeypatch)
    Session().execute("host.keygen")
    private = home / "ssh" / "id_ed25519"
    assert private.stat().st_mode & 0o077 == 0, oct(private.stat().st_mode)
    assert private.parent.stat().st_mode & 0o077 == 0, oct(private.parent.stat().st_mode)


def test_an_existing_key_is_returned_and_never_replaced(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = FakeKeygen()
    tool.install(monkeypatch)
    session = Session()
    first = session.execute("host.keygen")
    private = home / "ssh" / "id_ed25519"
    before = private.read_bytes()
    made = len([argv for argv in tool.calls if "-t" in argv])
    second = session.execute("host.keygen")
    assert second["created"] is False
    assert second["public_key"] == first["public_key"]
    assert private.read_bytes() == before
    assert len([argv for argv in tool.calls if "-t" in argv]) == made == 1


def test_a_lost_public_file_is_derived_again_without_a_new_key(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = FakeKeygen()
    tool.install(monkeypatch)
    session = Session()
    session.execute("host.keygen")
    private = home / "ssh" / "id_ed25519"
    before = private.read_bytes()
    private.with_name("id_ed25519.pub").unlink()
    reply = session.execute("host.keygen")
    assert reply["created"] is False and reply["public_key"].startswith(PUBLIC)
    assert private.read_bytes() == before


def test_no_ssh_keygen_is_said_plainly(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ssh_keys.shutil, "which", lambda tool: None)
    with pytest.raises(Exception, match="ssh-keygen") as caught:
        Session().execute("host.keygen")
    assert getattr(caught.value, "code", "") == "host.ssh_unavailable"
    assert not (home / "ssh").exists()


def test_a_public_file_that_is_not_one_key_is_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeKeygen().install(monkeypatch)
    session = Session()
    session.execute("host.keygen")
    (home / "ssh" / "id_ed25519.pub").write_text("not a key\nand a second line\n")
    with pytest.raises(Exception, match="not a public key file"):
        session.execute("host.keygen")


def test_a_key_path_host_add_would_refuse_is_reported_not_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Stokes folder with a space in it (a Windows user name) makes a key `host.add` refuses."""
    spaced = tmp_path / "my home"
    monkeypatch.setenv("STOKES_HOME", str(spaced))
    FakeKeygen().install(monkeypatch)
    reply = Session().execute("host.keygen")
    assert reply["key_usable"] is False and reply["key_problem"]
    assert reply["public_key"].startswith(PUBLIC)


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="no ssh-keygen on this machine")
def test_the_real_ssh_keygen_makes_a_pair_this_module_can_read(home: Path) -> None:
    """Once against the real tool, in a temporary folder: the argv is one it accepts, and the
    fingerprint it prints is the one read back."""
    reply = Session().execute("host.keygen")
    assert reply["created"] is True and reply["type"] == "ssh-ed25519"
    assert reply["fingerprint"].startswith("SHA256:")
    assert reply["public_key"].endswith("stokes-host-key")
    private = Path(reply["key"])
    assert private.is_file()
    assert private.read_text(encoding="utf-8").strip() not in str(reply)
    again = Session().execute("host.keygen")
    assert again["created"] is False and again["fingerprint"] == reply["fingerprint"]


# ------------------------------------------------------------------ a host that is there


class Runner:
    name = "gpubox"
    available = True
    why = ""

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> Any:
        raise AssertionError(f"nothing may contact the host here (asked {method})")

    def close(self) -> None:
        return


INSTALLS = [
    {"id": "e_0123456789ab", "bashrc": "/opt/openfoam14/etc/bashrc", "supported": True, "why": ""},
    {
        "id": "e_ba9876543210",
        "bashrc": "/opt/openfoam13/etc/bashrc",
        "supported": False,
        "why": "13",
    },
]
READY = {"ready": True, "gpu_ready": True, "engines": ["gpu.simple", "gpu.pimple"], "gpus": []}


@pytest.fixture
def session(home: Path) -> Session:
    made = Session()
    made.execute("host.add", name="gpubox", host="gpubox.example", user="stokes")
    registry = HostRegistry.of(made)
    registry._runners["gpubox"] = Runner()  # type: ignore[assignment]
    return made


def checked(session: Session, summary: dict[str, Any] | None = None) -> None:
    """Leave in the registry what a `host.check` of gpubox would have."""
    registry = HostRegistry.of(session)
    registry._records["gpubox"] = {"installs": INSTALLS}
    registry.remember_check("gpubox", summary or READY)


# ---------------------------------------------------------------- host.usage (ADR-0062 M7)


class UsageRunner(Runner):
    """A host whose agent answers `host.usage` (or, with ``old``, does not know it)."""

    def __init__(self, old: bool = False) -> None:
        self.old = old
        self.asked: list[dict[str, Any]] = []

    def call(self, method: str, timeout: float = 60.0, **params: Any) -> Any:
        assert method == "host.usage", f"only the usage may be asked (asked {method})"
        self.asked.append(params)
        if self.old:
            raise StokesError("unknown method: host.usage", code="agent.unknown_method")
        return {"jobs": 2, "wall_s": 120.0, "gpu_s": 90.0, "gpus_held": []}


def test_usage_asks_the_agent_and_names_the_host(session: Session) -> None:
    runner = UsageRunner()
    HostRegistry.of(session)._runners["gpubox"] = runner  # type: ignore[assignment]
    reply = session.execute("host.usage", host="gpubox", since=1_700_000_000)
    assert reply == {"host": "gpubox", "jobs": 2, "wall_s": 120.0, "gpu_s": 90.0, "gpus_held": []}
    assert runner.asked == [{"since": 1_700_000_000}]


def test_usage_on_an_agent_without_a_record_says_so(session: Session) -> None:
    HostRegistry.of(session)._runners["gpubox"] = UsageRunner(old=True)  # type: ignore[assignment]
    with pytest.raises(StokesError) as caught:
        session.execute("host.usage", host="gpubox")
    assert caught.value.code == "host.usage_unsupported"


def test_usage_refuses_a_since_in_the_future_without_asking(session: Session) -> None:
    runner = UsageRunner()
    HostRegistry.of(session)._runners["gpubox"] = runner  # type: ignore[assignment]
    with pytest.raises(StokesError) as caught:
        session.execute("host.usage", host="gpubox", since=4_000_000_000)
    assert caught.value.code == "host.bad_since"
    assert runner.asked == []
