"""Stokes Cloud's client against a stand-in service: signing in, renewing, machines (ADR-0078)."""

from __future__ import annotations

import dataclasses
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from stokes.cloud import config, http, keep
from stokes.cloud.account import AccountClient
from stokes.cloud.machines import Hooks, Machines
from stokes.cloud.model import CloudError, CloudRefused, Machine, Offer, SignedOut, Unreachable
from stokes.cloud.signin import SignIn
from tests.cloud_stand_in import SIGNER, StandInCloud, serving


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A credential store of the test's own: nothing may touch this computer's."""
    held: dict[str, str] = {}

    def write(token: str) -> bool:
        held["token"] = token
        return True

    monkeypatch.setattr(keep, "_read", lambda: held.get("token", ""))
    monkeypatch.setattr(keep, "_write", write)
    monkeypatch.setattr(keep, "_remove", lambda: held.pop("token", None))
    return held


@pytest.fixture(autouse=True)
def _watchers_stop(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No thread of one test is left looking for a service that has gone."""
    made: list[Machines] = []
    begin = Machines.__init__

    def remembered(self: Machines, *args: Any, **kwargs: Any) -> None:
        begin(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(Machines, "__init__", remembered)
    yield
    for one in made:
        one.close()


@pytest.fixture
def cloud() -> Iterator[StandInCloud]:
    with serving() as found:
        yield found


def sign_in(cloud: StandInCloud, home: Path) -> AccountClient:
    client = AccountClient(cloud.service(), home)
    attempt = SignIn(cloud.service(), wait_s=10)
    browser = threading.Thread(target=cloud.browser, args=(attempt.page,))
    browser.start()
    client.accept(attempt.wait())
    browser.join()
    return client


class Lent:
    """The hooks, remembering what they were asked."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.hosts: dict[str, tuple[str, int, tuple[str, ...]]] = {}
        self.running: bool | None = False
        self.missing = ""

    def hooks(self) -> Hooks:
        def login(path: Path) -> str:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("private")
            return "ssh-ed25519 AAAA login"

        def add(name: str, address: str, port: int, _key: Path, signers: tuple[str, ...]) -> None:
            self.hosts[name] = (address, port, signers)

        return Hooks(
            emit=lambda _event, data: self.events.append(data),
            add_host=add,
            remove_host=lambda name: self.hosts.pop(name, None) and None,
            check=lambda _name: self.missing,
            busy=lambda _name: self.running,
            new_login=login,
        )


def machines(cloud: StandInCloud, home: Path, lent: Lent, **changes: Any) -> Machines:
    client = sign_in(cloud, home)
    return Machines(changes.get("service", cloud.service()), home, client, lent.hooks(), tick=0.05)


def until(what: Any, seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.02)


START: dict[str, Any] = {"offer": "a6000-se", "max_price": 0.89, "hours": 2, "idle_minutes": 10}


# ----------------------------------------------------------------------------- signing in


def test_sign_in_sends_no_password_and_keeps_only_the_renewing_token(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    client = sign_in(cloud, tmp_path)
    assert client.signed_in
    assert store == {"token": cloud.refresh}
    form = next(body for _m, path, body, _h in cloud.requests if path == "/oauth/token")
    assert set(form) == {"grant_type", "client_id", "code", "redirect_uri", "code_verifier"}
    assert client.call("GET", "/v1/account")["balance"] == 20_000_000
    # Nothing of the sign-in is on disk.
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == []


@pytest.mark.parametrize("wrong", [{"state": "another"}, {"iss": "https://elsewhere.example"}])
def test_an_answer_nobody_asked_for_is_let_go(cloud: StandInCloud, wrong: dict[str, str]) -> None:
    attempt = SignIn(cloud.service(), wait_s=10)
    seen: list[int] = []

    def browser() -> None:
        seen.append(cloud.browser(attempt.page, **wrong))
        seen.append(cloud.browser(attempt.page))

    threading.Thread(target=browser).start()
    assert attempt.wait().access  # the real one still came through
    assert seen[0] == 404


def test_a_sign_in_ends_when_it_is_refused_cancelled_or_nobody_comes(cloud: StandInCloud) -> None:
    attempt = SignIn(cloud.service(), wait_s=10)
    threading.Thread(
        target=cloud.browser, args=(attempt.page,), kwargs={"code": "", "error": "access_denied"}
    ).start()
    with pytest.raises(CloudRefused, match="cancelled"):
        attempt.wait()
    with pytest.raises(CloudRefused, match="5 minutes"):
        SignIn(cloud.service(), wait_s=0.1).wait()


def test_the_code_alone_is_worth_nothing(cloud: StandInCloud) -> None:
    attempt = SignIn(cloud.service(), wait_s=10)
    page = attempt.page
    attempt._verifier = "x" * 64  # as another program has it, with the code it overheard
    browser = threading.Thread(target=cloud.browser, args=(page,))
    browser.start()
    with pytest.raises(SignedOut):
        attempt.wait()
    browser.join()


def test_the_token_is_renewed_once_and_the_new_one_kept(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    client = sign_in(cloud, tmp_path)
    first = store["token"]
    cloud.access = set()  # the short token ran out
    asked = [threading.Thread(target=client.call, args=("GET", "/v1/account")) for _ in range(6)]
    for thread in asked:
        thread.start()
    for thread in asked:
        thread.join()
    renewals = [
        body for _m, _p, body, _h in cloud.requests if body.get("grant_type") == "refresh_token"
    ]
    assert len(renewals) == 1
    assert store["token"] == cloud.refresh != first
    assert not cloud.signed_out


def test_signed_out_elsewhere_means_signed_out_here(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    client = sign_in(cloud, tmp_path)
    cloud.signed_out, cloud.access = True, set()
    with pytest.raises(SignedOut):
        client.call("GET", "/v1/account")
    assert store == {}
    with pytest.raises(SignedOut, match="sign in"):
        client.call("GET", "/v1/account")


def test_signing_out_forgets_it_even_with_no_network(tmp_path: Path, store: dict[str, str]) -> None:
    with serving() as cloud:
        client = sign_in(cloud, tmp_path)
    client.sign_out()  # the service is gone by now
    assert store == {}


def test_without_a_store_the_token_stays_in_memory(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keep, "_write", lambda token: False)
    client = sign_in(cloud, tmp_path)
    assert client.signed_in
    assert store == {}
    assert not AccountClient(cloud.service(), tmp_path).signed_in


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own store")
def test_windows_keeps_replaces_and_removes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keep, "TARGET", "stokes/test-only")
    held = keep.Keep()
    try:
        assert held.write("first")
        assert held.write("second." + "x" * 1500)
        assert keep.Keep().read() == "second." + "x" * 1500
    finally:
        held.remove()
    assert keep.Keep().read() == ""


# ------------------------------------------------------------------------------- requests


def test_only_https_and_only_the_services_machines() -> None:
    for bad in ("http://api.stokescfd.com", "https://", "ftp://x", "https://a@b.example"):
        with pytest.raises(CloudError):
            config.check_base(bad)
    found = config.Service()
    assert found.owns("m1.hosts.stokescfd.com")
    for other in ("hosts.stokescfd.com.evil.example", "evilhosts.stokescfd.com", "10.0.0.1", ""):
        assert not found.owns(other)
    assert not config.Service(hosts="").owns("anything")


def test_it_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOKES_CLOUD_API", "off")
    assert not config.current().offered
    monkeypatch.setenv("STOKES_CLOUD_API", "http://elsewhere.example")
    with pytest.raises(CloudError):
        config.current()


def test_no_answer_is_said_plainly_and_holds_no_token() -> None:
    with pytest.raises(Unreachable) as said:
        http.call("http://127.0.0.1:9", "GET", "/v1/account", token="very-secret")
    assert "may not be open yet" in str(said.value)
    assert "very-secret" not in repr(said.value.__cause__) + str(said.value)


@pytest.mark.parametrize(
    "change",
    [
        {"id": "../x"},
        {"id": ""},
        {"state": "odd"},
        {"price": 0.89},
        {"price": -1},
        {"left": float("nan")},
        {"port": 0},
        {"price": True},
    ],
)
def test_a_reply_that_makes_no_sense_is_refused(change: dict[str, Any]) -> None:
    good = {"id": "M1", "state": "ready", "price": 1, "cost": 0, "reserved": 0, "left": 5}
    assert Machine.read(good).open
    with pytest.raises(CloudError):
        Machine.read({**good, **change})


def test_the_price_shown_is_the_price_or_more() -> None:
    row = {"id": "a", "card": "L4\n\x1b[31m", "memory": 24e9, "price": 889_999, "country": "NO"}
    shown = Offer.read(row).to_json()
    assert shown["price"] == 0.89
    assert shown["card"].isprintable()


# ------------------------------------------------------------------------------- machines


def test_from_a_start_to_a_host_and_back(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    lent = Lent()
    made = machines(cloud, tmp_path, lent)
    assert [offer.id for offer in made.offers()] == ["a6000-se", "l4-no"]
    first = made.start(**START)
    assert first is not None
    assert (first["state"], first["host"]) == ("starting", "cloud-m1x")
    assert lent.hosts == {}
    _m, _p, body, headers = next(r for r in cloud.requests if r[:2] == ("POST", "/v1/machines"))
    assert body == {
        "offer": "a6000-se",
        "max_price": 890_000,
        "seconds": 7200,
        "idle_seconds": 600,
        "public_key": "ssh-ed25519 AAAA login",
    }
    assert len(headers["idempotency-key"]) == 32
    with pytest.raises(CloudRefused, match="already there"):
        made.start(**START)

    lent.missing = "the GPU is not seen yet"
    cloud.up("M1x")
    until(lambda: lent.hosts)
    assert lent.hosts == {"cloud-m1x": ("127.0.0.1", 2222, (SIGNER,))}
    assert (made.describe() or {})["state"] == "starting"  # up, and not usable yet
    lent.missing = ""
    until(lambda: (made.describe() or {})["state"] == "ready")
    assert (made.describe() or {})["supplier"] == "Example GPUs"

    lent.running = True
    with pytest.raises(CloudRefused, match="running there"):
        made.end()
    made.end(force=True)
    until(lambda: not (tmp_path / "cloud" / "M1x").exists())
    assert lent.hosts == {}
    assert (made.describe() or {})["cost"] == 0.12
    until(lambda: [e["machine"]["state"] for e in lent.events][-1] == "ended")


def test_a_refusal_can_come_after_the_start(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    lent = Lent()
    made = machines(cloud, tmp_path, lent)
    made.start(**START)
    cloud.machines["M1x"].update(
        state="ended", reason="there is not enough credit", reason_code="not_enough", reserved=0
    )
    until(lambda: (made.describe() or {})["state"] == "ended")
    last = made.describe() or {}
    assert (last["reason_code"], last["cost"]) == ("not_enough", 0)
    until(lambda: not (tmp_path / "cloud" / "M1x").exists())
    assert lent.hosts == {}


def test_the_end_is_announced_once_and_the_work_is_saved_first(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    lent = Lent()
    made = machines(cloud, tmp_path, lent)
    made.start(**START)
    cloud.up("M1x")
    until(lambda: (made.describe() or {})["state"] == "ready")
    time.sleep(0.2)
    assert not [e for e in lent.events if "warning" in e]
    cloud.machines["M1x"]["left"] = 840
    until(lambda: [e for e in lent.events if "warning" in e])
    time.sleep(0.2)
    warned = [e["warning"] for e in lent.events if "warning" in e]
    assert warned == ["the cloud machine ends in about 14 min"]

    cloud.machines["M1x"]["state"] = "saving"
    until(lambda: (made.describe() or {})["state"] == "saving")
    assert lent.hosts  # it is still there
    cloud.machines["M1x"].update(state="ended", reason_code="time", kept_until=1_800_000_000)
    until(lambda: (made.describe() or {})["kept_until"] == 1_800_000_000)
    until(lambda: lent.hosts == {})


def test_the_used_part_of_the_credit_warns_too(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    lent = Lent()
    made = machines(cloud, tmp_path, lent)
    made.start(**START)
    cloud.up("M1x")
    cloud.machines["M1x"].update(cost=1_600_000, reserved=380_000, left=1500)
    until(lambda: [e for e in lent.events if "warning" in e])


def test_the_sign_in_can_be_somebody_elses(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    """The issuer has the page and the tokens; the service only takes them."""
    with serving() as service:
        where = dataclasses.replace(cloud.service(), api=service.url, account=service.url)
        client = AccountClient(where, tmp_path)
        attempt = SignIn(where, wait_s=10)
        assert attempt.page.startswith(f"{cloud.url}/oauth/authorize?")
        browser = threading.Thread(target=cloud.browser, args=(attempt.page,))
        browser.start()
        client.accept(attempt.wait())
        browser.join()
        service.access = cloud.access
        assert client.call("GET", "/v1/account")["balance"] == 20_000_000
        client.sign_out()
        assert cloud.signed_out and not service.signed_out


def test_a_lost_reply_starts_one_machine(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    cloud.lose_start = 1
    machines(cloud, tmp_path, Lent()).start(**START)
    assert list(cloud.machines) == ["M1x"]


def test_a_restart_finds_the_machine_again(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    machines(cloud, tmp_path, Lent()).start(**START)
    cloud.up("M1x")
    later = Lent()
    Machines(
        cloud.service(),
        tmp_path,
        AccountClient(cloud.service(), tmp_path),
        later.hooks(),
        tick=0.05,
    ).resume()
    until(lambda: later.hosts)


def test_a_machine_the_service_does_not_know_is_let_go(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    made = machines(cloud, tmp_path, Lent())
    made.start(**START)
    cloud.machines.clear()
    until(lambda: made.describe() is None)
    assert not (tmp_path / "cloud" / "M1x").exists()
    made.start(**START)  # and another one can be had


def test_nothing_is_started_that_could_not_be_checked_or_is_too_dear(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    unsigned = machines(cloud, tmp_path, Lent(), service=cloud.service(signers=()))
    with pytest.raises(CloudRefused, match="update Stokes"):
        unsigned.start(**START)
    made = machines(cloud, tmp_path, Lent())
    for wrong in ({"hours": 0.1}, {"hours": 9}, {"idle_minutes": 0}):
        with pytest.raises(CloudRefused):
            made.start(**{**START, **wrong})
    with pytest.raises(CloudError):
        made.start(**{**START, "offer": "../account"})
    assert cloud.machines == {}
    cloud.balance = 1000
    with pytest.raises(CloudRefused, match="not enough credit"):
        made.start(**START)
    # A service that charges more than it was told to is not used.
    cloud.balance, cloud.charge = 20_000_000, 5_000_000
    with pytest.raises(CloudRefused, match="given back"):
        made.start(**START)
    assert cloud.machines["M1x"]["state"] == "ended"


def test_a_machine_elsewhere_is_never_connected_to(
    cloud: StandInCloud, tmp_path: Path, store: dict[str, str]
) -> None:
    lent = Lent()
    made = machines(cloud, tmp_path, lent)
    made.start(**START)
    cloud.address = "computer.evil.example"
    cloud.up("M1x")
    seen = len(cloud.requests)
    until(lambda: len(cloud.requests) > seen + 3)
    assert lent.hosts == {}
    assert (made.describe() or {})["state"] == "starting"
