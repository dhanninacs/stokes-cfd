"""Every command runs under a caller class; the commands that set up
or trust a host refuse an agent caller (ADR-0062 decision 7); an MCP agent cannot replace the
user's project or unsaved work, and its changes can be taken back as one.

R2's done-criterion: each human-only command, called from an MCP session and from the on-device
assistant, gets the refusal; the window and the CLI do not.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.api import caller as caller_mod
from stokes.api.caller import acting_as
from stokes.api.journal import Journal, replay
from stokes.errors import HumanOnly, StokesError, UserProject, ValidationError
from stokes.llm.agent import LocalTools
from stokes.mcp.server import StokesTools

HUMAN_ONLY = {
    "host.add",
    "host.keygen",
    "host.trust",
    "host.foamwin_install",
    "compute.add_install",
    "compute.set_confirm_python",
    "service.open",
    "service.sign_in",
    "service.start",
}


def _reply(result: dict[str, Any]) -> dict[str, Any]:  # Any: an MCP tool result
    return dict(json.loads(result["content"][0]["text"]))


def test_the_human_only_commands_are_exactly_the_host_setup_ones() -> None:
    """A command losing its mark would open host trust to agents without a test noticing."""
    marked = {d["name"] for d in Session().registry.json_schema() if d["human_only"]}
    assert marked == HUMAN_ONLY


@pytest.mark.parametrize("name", sorted(HUMAN_ONLY))
@pytest.mark.parametrize("agent", sorted(caller_mod.AGENTS))
def test_an_agent_caller_is_refused_before_anything_runs(name: str, agent: str) -> None:
    session = Session(caller=agent)
    with pytest.raises(HumanOnly) as refused:
        session.execute(name)  # no parameters: the refusal comes before validation
    assert refused.value.code == "api.human_only"
    assert refused.value.details == {"command": name, "caller": agent}
    assert session.journal.records == []


@pytest.mark.parametrize("name", sorted(HUMAN_ONLY))
@pytest.mark.parametrize("person", [caller_mod.GUI, caller_mod.CLI, caller_mod.API])
def test_the_user_is_not_refused(name: str, person: str) -> None:
    """Called without its parameters the command may still fail, but never as human-only."""
    try:
        Session(caller=person).execute(name)
    except HumanOnly:  # pragma: no cover - the failure this test exists for
        pytest.fail(f"{name} refused {person}")
    except StokesError:
        pass


@pytest.mark.parametrize("name", sorted(HUMAN_ONLY))
def test_the_mcp_tools_and_the_on_device_assistant_get_the_refusal(name: str) -> None:
    for tools in (StokesTools(Session()), LocalTools(Session(caller="gui"))):
        result = tools.run({"command": name, "params": {}})
        assert result["isError"] is True
        assert _reply(result)["error"]["code"] == "api.human_only", type(tools).__name__


def test_the_on_device_assistant_is_refused_on_the_windows_own_session() -> None:
    """The app's one session serves the window and the assistant: the caller is per call."""
    session = Session(caller=caller_mod.GUI)
    result = LocalTools(session).run({"command": "host.keygen", "params": {}})
    assert _reply(result)["error"]["details"]["caller"] == caller_mod.ON_DEVICE_ASSISTANT
    assert session.caller == caller_mod.GUI  # the window's calls are unchanged after


def test_the_journal_records_who_ran_each_command(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.CLI, journal_path=tmp_path / "journal.jsonl")
    session.execute("project.new", name="demo", path=str(tmp_path / "proj"))
    with acting_as(caller_mod.MCP):
        session.execute("parameter.define", name="U_in", dimension="velocity", value="2 [m/s]")
    callers = [r["caller"] for r in Journal.read(tmp_path / "journal.jsonl")]
    assert callers == [caller_mod.CLI, caller_mod.MCP]


def test_a_journal_with_callers_replays(tmp_path: Path) -> None:
    first = Session(caller=caller_mod.MCP)
    first.execute("project.new", name="demo", path=str(tmp_path / "a"))
    records = [dict(r) for r in first.journal.records]
    records[0]["params"] = {**records[0]["params"], "path": str(tmp_path / "b")}
    again = Session()
    replay(again, records)
    assert again.project is not None and again.project.name == "demo"


def test_the_caller_is_per_thread_and_restored_after() -> None:
    """acting_as on one thread does not leak into another (the server's loop and a tool thread)."""
    session = Session(caller=caller_mod.GUI)
    seen: list[str] = []
    with acting_as(caller_mod.MCP):
        worker = threading.Thread(target=lambda: seen.append(session.caller))
        worker.start()
        worker.join()
        assert session.caller == caller_mod.MCP
    assert seen == [caller_mod.GUI]
    assert session.caller == caller_mod.GUI


def test_an_unknown_caller_is_refused() -> None:
    with pytest.raises(ValidationError):
        Session(caller="robot")
    with pytest.raises(ValidationError), acting_as("robot"):
        pass


# ---------------------------------------------------------------- R4: project guard and undo


def _project(session: Session, folder: Path) -> None:
    session.execute("project.new", name="demo", path=str(folder))


def _define(session: Session, name: str) -> None:
    session.execute("parameter.define", name=name, dimension="velocity", value="2 [m/s]")


def _parameters(session: Session) -> set[str]:
    listed = session.execute("parameter.list")
    rows = listed.get("parameters", listed) if isinstance(listed, dict) else listed
    return {str(r["name"]) for r in rows}


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("project.new", {"name": "x"}),
        ("project.close", {}),
        ("tutorial.open", {"tutorial": "cavity"}),
    ],
)
def test_an_mcp_agent_cannot_replace_the_users_project(
    tmp_path: Path, name: str, params: dict[str, str]
) -> None:
    session = Session(caller=caller_mod.GUI)
    _project(session, tmp_path / "users")
    before = session.project
    with acting_as(caller_mod.MCP), pytest.raises(UserProject) as refused:
        session.execute(name, **params)
    assert refused.value.details["opened_by"] == caller_mod.GUI
    assert session.project is before


def test_the_mcp_tool_returns_the_refusal(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.GUI)
    _project(session, tmp_path / "users")
    result = StokesTools(session).run(
        {"command": "project.new", "params": {"name": "x", "path": str(tmp_path / "x")}}
    )
    assert _reply(result)["error"]["code"] == "api.user_project"


def test_an_mcp_agent_replaces_its_own_project_unless_it_holds_unsaved_work(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.MCP)
    _project(session, tmp_path / "a")
    _project(session, tmp_path / "b")  # untouched since made: nothing to lose
    _define(session, "U_in")
    with pytest.raises(UserProject) as refused:
        _project(session, tmp_path / "c")
    assert refused.value.details["unsaved"] is True
    session.execute("project.save")
    _project(session, tmp_path / "c")
    assert session.project_path is not None and session.project_path.stem == "c"


def test_the_on_device_assistant_keeps_its_own_guard_instead(tmp_path: Path) -> None:
    """It sees the user's words: `stokes.llm.guard` lets it start a project when asked."""
    session = Session(caller=caller_mod.GUI)
    _project(session, tmp_path / "users")
    with acting_as(caller_mod.ON_DEVICE_ASSISTANT):
        _project(session, tmp_path / "asked")
    assert session.project_opened_by == caller_mod.ON_DEVICE_ASSISTANT


def test_undo_agent_takes_back_the_agents_changes_as_one(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.GUI)
    _project(session, tmp_path / "users")
    _define(session, "U_user")
    assert session.execute("project.info")["agent_changes"] is False
    with acting_as(caller_mod.MCP):
        _define(session, "U_a")
        _define(session, "U_b")
        # What the project menu offers its "Undo assistants' changes" by.
        assert session.execute("project.info")["agent_changes"] is True
        assert session.execute("history.undo_agent") == {"undone": 2}
    assert session.execute("project.info")["agent_changes"] is False
    assert _parameters(session) >= {"U_user"}
    assert not _parameters(session) & {"U_a", "U_b"}
    with pytest.raises(ValidationError) as again:
        session.execute("history.undo_agent")
    assert again.value.code == "history.undo_agent_unavailable"


def test_undo_agent_reaches_back_to_a_project_the_agent_made(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.MCP)
    _project(session, tmp_path / "own")
    _define(session, "U_a")
    assert session.execute("history.undo_agent") == {"undone": 1}
    assert "U_a" not in _parameters(session)


def test_undo_agent_has_nothing_when_only_the_user_changed(tmp_path: Path) -> None:
    session = Session(caller=caller_mod.GUI)
    _project(session, tmp_path / "users")
    _define(session, "U_user")
    with pytest.raises(ValidationError):
        session.execute("history.undo_agent")
