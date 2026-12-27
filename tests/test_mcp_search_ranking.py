"""What a model searches for lands on the command a case is built from.

The queries are the plan's §2.2 table, measured with a scripted agent on the five MCP tools: before
B1 "duct" found nothing, "mesh" put `mesh.generate` behind three others (ties sorted by name) and
"run simulation" kept `run.start` out of the top five.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from stokes.api import Session
from stokes.mcp.server import StokesTools


@pytest.fixture(scope="module")
def tools() -> StokesTools:
    return StokesTools(Session())


def _top(tools: StokesTools, query: str, n: int = 3) -> list[str]:
    reply: dict[str, Any] = json.loads(tools.search({"query": query})["content"][0]["text"])
    return [m["command"] for m in reply["matches"][:n]]


@pytest.mark.parametrize(
    ("query", "wanted"),
    [
        ("new project", "project.new"),
        ("create box geometry", "cad.build"),
        ("duct", "cad.build"),
        ("pipe", "cad.build"),
        ("parametric flange", "cad.build"),
        ("fillet an edge", "cad.build"),
        ("mesh", "mesh.generate"),
        ("run simulation", "run.start"),
        ("solve", "run.start"),
        ("inlet velocity", "boundary.assign"),
        ("pressure drop", "results.streams"),
        ("flow rate", "results.streams"),
        ("assign material", "region.assign"),
        ("what is wrong with the setup", "setup.check"),
    ],
)
def test_the_command_a_case_is_built_from_is_in_the_top_three(
    tools: StokesTools, query: str, wanted: str
) -> None:
    assert wanted in _top(tools, query), _top(tools, query, 8)


def test_a_primary_command_wins_a_tie_in_its_area(tools: StokesTools) -> None:
    # The two a mesh is made with, the one to start from first (ADR-0071)
    assert _top(tools, "mesh", 2) == ["mesh.advise", "mesh.generate"]


def test_the_primary_mark_is_in_the_schema(tools: StokesTools) -> None:
    described = json.loads(tools.describe({"command": "run.start"})["content"][0]["text"])
    assert described["primary"] is True
    marked = {e["name"] for e in tools.session.registry.json_schema() if e["primary"]}
    assert {"project.new", "operation.create", "mesh.generate", "run.start"} <= marked


def test_a_synonym_adds_to_the_query_instead_of_replacing_a_word(tools: StokesTools) -> None:
    """ "velocity" used to become "parameter": a boundary's speed led to the parameter commands."""
    assert not any(c.startswith("parameter.") for c in _top(tools, "inlet velocity"))


def test_a_word_nothing_holds_still_says_how_to_search(tools: StokesTools) -> None:
    reply = json.loads(tools.search({"query": "zzzz"})["content"][0]["text"])
    assert reply["total"] == 0 and "hint" in reply
