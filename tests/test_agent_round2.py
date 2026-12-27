"""Round 2 of the agent-facing API (ADR-0056): stokes_wait, project.digest and view.show.

A small local model pays a full model call for every tool call, so: one call to wait for a job
instead of polling, one call for the whole case instead of ten, and one call to set what the user
sees instead of asking them to click.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api.commands.digest import compact
from stokes.errors import ValidationError
from stokes.mcp.server import StokesTools


def _payload(result: dict[str, Any]) -> Any:  # Any: JSON
    return json.loads(result["content"][0]["text"])


def test_wait_returns_the_first_job_end_after_it_was_called() -> None:
    session = Session()
    tools = StokesTools(session)
    session.emit("mesh.done", node_id="old", path="/x", seconds=1.0)  # before the wait: not it

    def later() -> None:
        time.sleep(0.2)
        session.emit("run.log", run_id="r", text="...")  # not a job end
        session.emit("run.finished", run_id="r_1", state="done", seconds=3.0, converged=True)

    threading.Thread(target=later, daemon=True).start()
    started = time.monotonic()
    got = _payload(tools.wait({"timeout_s": 10}))
    assert got["event"] == "run.finished" and got["data"]["run_id"] == "r_1"
    assert time.monotonic() - started < 5


def test_wait_times_out_and_takes_named_events() -> None:
    session = Session()
    tools = StokesTools(session)
    assert _payload(tools.wait({"timeout_s": 1}))["timed_out"] is True
    threading.Timer(0.1, lambda: session.emit("custom.ping", n=1)).start()
    assert _payload(tools.wait({"until": "custom.ping", "timeout_s": 5}))["data"] == {"n": 1}


def test_the_digest_is_the_whole_case_in_one_reply(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "d.stokes"), name="d")
    digest = session.execute("project.digest")
    for key in (
        "project",
        "parts",
        "regions",
        "materials",
        "boundaries",
        "checks",
        "mesh",
        "solve",
        "run",
    ):
        assert key in digest, key
    assert digest["project"]["name"] == "d"
    assert digest["run"]["state"] == "none"
    assert digest["sources"]["mesh"] == "mesh.status"
    assert digest["solve"]["state"] == "not_ready", "no mesh yet: it cannot run"


def test_compact_cuts_lists_text_and_face_ids() -> None:
    value = {"faces": list(range(100)), "names": [str(i) for i in range(40)], "note": "x" * 500}
    out = compact(value, items=10)
    assert out["faces_count"] == 100 and "faces" not in out
    assert len(out["names"]) == 11 and out["names"][-1] == {"more": 30}
    assert len(out["note"]) < 260


def test_view_show_relays_a_partial_view_to_the_windows(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "v.stokes"), name="v")
    seen: list[dict[str, Any]] = []
    session.events.subscribe("view.show", lambda name, data: seen.append(data))
    reply = session.execute(
        "view.show",
        field="T",
        colormap="inferno",
        range_min=290,
        range_max=320,
        streamlines=True,
        seeds="inlet",
        count=200,
    )
    stokes = reply["record"]["stokes"]
    assert stokes["field"] == {"name": "T"} and stokes["map"] == "inferno"
    assert stokes["range"] == {"min": 290.0, "max": 320.0, "locked": True}
    assert stokes["looks"] == {"streamlines": True}
    assert stokes["extras"]["stream"] == {"seeds": "inlet", "count": 200}
    assert seen and seen[-1]["record"] == reply["record"]


def test_view_show_of_a_saved_view_and_bad_settings(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "v.stokes"), name="v")
    record = {"stokes": {"field": {"name": "U"}, "map": "turbo"}}
    session.execute("view.save", name="speed", record=record)
    assert session.execute("view.show", view="speed")["record"] == record
    for bad in (
        {"colormap": "rainbow"},
        {"range_min": 1.0},
        {"range_min": 2.0, "range_max": 1.0},
        {"seeds": "everywhere"},
        {},
    ):
        with pytest.raises(ValidationError):
            session.execute("view.show", **bad)


@pytest.mark.parametrize(
    ("wrong", "meant"),
    [("project.nwe", "project.new"), ("mesh.run", "mesh.generate"), ("tag.make", "tag.create")],
)
def test_an_unknown_command_names_the_close_ones_not_all(wrong: str, meant: str) -> None:
    from stokes.errors import UnknownCommand

    with pytest.raises(UnknownCommand) as caught:
        Session().execute(wrong)
    assert caught.value.details["did_you_mean"][0] == meant
    assert meant in str(caught.value) and "known" not in caught.value.details


def test_an_unknown_parameter_names_the_close_one(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as caught:
        Session().execute("project.new", pth=str(tmp_path / "x.stokes"), name="x")
    assert caught.value.details["did_you_mean"] == {"pth": "path"}
    assert "did you mean 'path'" in str(caught.value)


def test_inputs_small_models_get_wrong_are_understood(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", path=str(tmp_path / "f.stokes"), name="f")
    for i, unit in enumerate(["[m/s]", "2 [m/s]", "mm"]):
        session.execute("parameter.define", name=f"p{i}", dimension=unit, value="1")
    dims = [p["dimension"] for p in session.execute("parameter.list")]
    assert dims == ["velocity", "velocity", "length"]
    session.execute("material.create", name="a1", kind="fluid", template="air")
    session.execute("material.create", name="tmp1")
    session.execute("node.rename", node="/physics/materials/tmp1", name="/physics/materials/fin")
    assert [m["name"] for m in session.execute("material.list")] == ["a1", "fin"]
    with pytest.raises(Exception, match="bare name"):
        session.execute("parameter.define", name="q", dimension="velocity", value="{U} * 2")
    with pytest.raises(ValidationError, match="the unit goes in value"):
        session.execute("parameter.define", name="r", dimension="bogus", value="1")


def test_a_bare_member_and_a_dashed_kind_are_understood(tmp_path: Path) -> None:
    from stokes.llm.bench import add_duct

    session = Session()
    session.execute("project.new", path=str(tmp_path / "b.stokes"), name="b")
    add_duct(session)
    session.execute(
        "boundary.assign",
        target={"part": "duct", "faces": [0]},
        kind="velocity-inlet",
        values={"velocity": "2 [m/s]"},
    )
    assert [b["kind"] for b in session.execute("boundary.list")] == ["velocity_inlet"]


def test_faces_say_which_end_they_are_on_and_kinds_read_camel_case(tmp_path: Path) -> None:
    from stokes.errors import StokesError
    from stokes.llm.bench import add_duct

    session = Session()
    session.execute("project.new", path=str(tmp_path / "c.stokes"), name="c")
    add_duct(session)
    ats = {f["id"]: f["at"] for f in session.execute("geometry.faces", part="duct")["faces"]}
    assert ats[0] == ["x_min"] and ats[1] == ["x_max"] and ats[3] == ["y_max"]
    session.execute("boundary.assign", target={"part": "duct", "faces": [0]}, kind="velocityInlet")
    with pytest.raises(StokesError, match="it uses"):
        session.execute(
            "boundary.assign",
            target={"part": "duct", "faces": [1]},
            kind="pressure_outlet",
            values={"p": "0 [Pa]"},
        )
