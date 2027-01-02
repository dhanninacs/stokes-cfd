"""The ``service.*`` commands, who may run them, and the signature on a machine (ADR-0078)."""

from __future__ import annotations

import contextlib
import getpass
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session, cloud_host
from stokes.api.cloud_host import CloudHost
from stokes.cloud.model import CloudRefused, SignedOut, Unreachable
from stokes.errors import HumanOnly, ValidationError
from stokes.run.ssh import SshError, forget_signers, run_remote, trust_signers
from stokes.run.ssh_hosts import SshHost, known_hosts_path, read_hosts
from stokes.run.ssh_keys import new_pair
from stokes.workspace.merge import stokes_home
from tests.cloud_stand_in import SIGNER, StandInCloud, serving
from tests.test_cloud import _watchers_stop, store, until

__all__ = ["_watchers_stop", "store"]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    return stokes_home()


@pytest.fixture
def cloud(
    home: Path, store: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> Iterator[StandInCloud]:
    with serving() as found:
        monkeypatch.setenv("STOKES_CLOUD_API", found.url)
        monkeypatch.setenv("STOKES_CLOUD_HOSTS", "127.0.0.1")
        monkeypatch.setenv("STOKES_CLOUD_HOST_CA", SIGNER)
        yield found


def known_hosts() -> str:
    """The file's text, asked for again where it is just being replaced (Windows)."""
    while True:
        with contextlib.suppress(PermissionError):
            return known_hosts_path().read_text(encoding="utf-8")


def test_from_signing_in_to_a_machine_and_back(
    cloud: StandInCloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages: list[str] = []

    def browser(page: str) -> bool:
        pages.append(page)
        if "/oauth/" in page:
            threading.Thread(target=cloud.browser, args=(page,)).start()
        return True

    monkeypatch.setattr(cloud_host, "show_page", browser)
    monkeypatch.setattr(cloud_host.Cloud.__init__, "__defaults__", (None, browser))
    monkeypatch.setattr(CloudHost, "check", lambda self, name: "")
    monkeypatch.setattr(CloudHost, "busy", lambda self, name: False)
    session = Session()
    before = session.execute("service.status")
    assert (before["offered"], before["signed_in"], before["account"]) == (True, False, None)
    assert cloud.requests == []  # showing it sends nothing
    with pytest.raises(SignedOut):
        session.execute("service.offers")

    assert session.execute("service.sign_in")["opened"]
    until(lambda: session.execute("service.status")["account"] is not None)
    status = session.execute("service.status", refresh=True)
    assert status["account"]["balance"] == 20.0
    for token in (cloud.refresh, *cloud.access):
        assert token not in str(status)

    session.execute("service.open", page="credit")
    assert pages[-1] == f"{cloud.url}/credit"
    with pytest.raises(ValidationError):
        session.execute("service.open", page="https://elsewhere.example")

    offers = session.execute("service.offers")["offers"]
    assert [row["offer"] for row in offers] == ["a6000-se", "l4-no"]
    session.execute("service.start", offer="a6000-se", max_price=offers[0]["price"])
    cloud.up("M1x")
    until(lambda: session.execute("service.status")["machine"]["state"] == "ready")
    assert [held.name for held in read_hosts()] == ["cloud-m1x"]
    line = known_hosts_path().read_text(encoding="utf-8")
    assert line.startswith("@cert-authority [127.0.0.1]:2222 ssh-ed25519 ")

    # The credit follows the machine a moment later.
    until(lambda: session.execute("service.status")["account"]["reserved"] == 1.78)
    session.execute("service.end")
    until(lambda: "2222" not in known_hosts())
    assert read_hosts() == []
    until(lambda: session.execute("service.status")["account"]["reserved"] == 0)
    assert not session.execute("service.sign_out")["signed_in"]
    assert cloud.signed_out


def test_an_agent_cannot_sign_in_or_spend(cloud: StandInCloud) -> None:
    session = Session(caller="mcp")
    asked: dict[str, dict[str, Any]] = {
        "service.sign_in": {},
        "service.open": {"page": "credit"},
        "service.start": {"offer": "a6000-se", "max_price": 1},
    }
    for name, params in asked.items():
        with pytest.raises(HumanOnly):
            session.execute(name, **params)
    assert cloud.requests == []


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ((200, {"open": False, "message": "We open in March."}), "We open in March."),
        ((200, {}), "not open yet"),
        ((404, {}), "not open yet"),
        ((-1, {}), "did not answer"),
    ],
)
def test_no_browser_opens_for_a_service_that_is_not_open(
    cloud: StandInCloud, monkeypatch: pytest.MonkeyPatch, status: tuple[int, Any], said: str
) -> None:
    pages: list[str] = []
    monkeypatch.setattr(
        cloud_host.Cloud.__init__, "__defaults__", (None, lambda page: pages.append(page) is None)
    )
    cloud.status = status
    session = Session()
    with pytest.raises(Unreachable, match=said):
        session.execute("service.sign_in")
    assert pages == [] and not session.execute("service.status")["signing_in"]


def test_switched_off_it_says_so(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOKES_CLOUD_API", "off")
    session = Session()
    assert not session.execute("service.status")["offered"]
    with pytest.raises(CloudRefused, match="switched off"):
        session.execute("service.sign_in")


# --------------------------------------------------------------------- the signature


@pytest.fixture
def signed_server(tmp_path: Path) -> Iterator[tuple[int, Path, str]]:
    """This computer's sshd with a host certificate, made as the service makes one."""
    sshd = shutil.which("sshd") or ("/usr/sbin/sshd" if Path("/usr/sbin/sshd").is_file() else "")
    if sys.platform == "win32" or not sshd or os.geteuid() == 0:
        pytest.skip("needs an sshd and an ordinary account")
    keys = tmp_path / "keys"
    login, signer = new_pair(keys / "login"), new_pair(keys / "signer")
    new_pair(keys / "machine")
    tool = shutil.which("ssh-keygen")
    assert tool is not None
    for_this_host = ["-h", "-n", "127.0.0.1", "-V", "-5m:+1h"]
    subprocess.run(
        [tool, "-q", "-s", f"{keys}/signer", "-I", "m", *for_this_host, f"{keys}/machine.pub"],
        check=True,
    )
    (tmp_path / "allowed").write_text(login + "\n")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    (tmp_path / "config").write_text(
        f"Port {port}\nListenAddress 127.0.0.1\nHostKey {keys}/machine\n"
        f"HostCertificate {keys}/machine-cert.pub\nPidFile none\n"
        f"AuthorizedKeysFile {tmp_path}/allowed\nStrictModes no\nUsePAM no\n"
        "PasswordAuthentication no\n"
    )
    running = subprocess.Popen([sshd, "-D", "-e", "-f", str(tmp_path / "config")])
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        yield port, keys / "login", signer
    finally:
        running.terminate()
        running.wait(10)


def a_host(port: int, key: str = "") -> SshHost:
    user = getpass.getuser()
    return SshHost(
        name="cloud-1", host="127.0.0.1", user=user, port=port, key=key, python="python3", added=""
    )


def test_only_a_machine_the_service_signed_is_used(
    home: Path, tmp_path: Path, signed_server: tuple[int, Path, str]
) -> None:
    port, login, signer = signed_server
    host = a_host(port, str(login))
    with pytest.raises(SshError):
        run_remote(host, ["true"])
    trust_signers(host, (new_pair(tmp_path / "other" / "k"),))
    with pytest.raises(SshError):
        run_remote(host, ["true"])  # somebody else's signature
    trust_signers(host, (new_pair(tmp_path / "next" / "k"), signer))
    assert run_remote(host, ["echo", "hello"]).stdout.strip() == "hello"
    forget_signers(host)
    with pytest.raises(SshError):
        run_remote(host, ["true"])


def test_signers_are_trusted_for_one_address_and_forgotten(home: Path, tmp_path: Path) -> None:
    signer = new_pair(tmp_path / "k")
    trust_signers(a_host(2222), (signer,))
    trust_signers(a_host(2223), (signer,))
    trust_signers(a_host(2222), (signer,))
    held = known_hosts_path().read_text(encoding="utf-8").splitlines()
    assert sorted(line.split()[1] for line in held) == ["[127.0.0.1]:2222", "[127.0.0.1]:2223"]
    forget_signers(a_host(2222))
    assert "2222" not in known_hosts_path().read_text(encoding="utf-8")
    for bad in ((), ("ssh-rsa AAAA",), (signer, "x")):
        with pytest.raises(SshError):
            trust_signers(a_host(2222), bad)
