"""What is wrong with a finished mesh and where, the layers it really has, a place mended, and ways
out of a surface (`stokes.mesh.problems`). The meshes are in
`tests/engine/test_mesh_problems_engine.py`."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from stokes.errors import StokesError
from stokes.mesh.problems import first_layer_note, leak_note, with_advice, with_calls
from stokes.mesh.service import MeshService
from stokes_agent import engine_env
from stokes_agent.flags import ARGV_PATTERNS
from stokes_agent.parsers import PARSERS
from stokes_agent.parsers.meshadvice import MAX_PROBLEMS
from tests.test_mesh_service import GOOD_REPORT, FakeRunner, make, settle

BENT = {
    "what": "skewed faces",
    "fails_check": True,
    "count": 3,
    "worst": 7.5,
    "limit": 4.0,
    "at": [0.012, -0.004, 0.25],
    "near": "wall",
}
WALL = {
    "wall": "walls",
    "faces": 1200,
    "covered": 0.62,
    "layers": 5,
    "fewest": 1,
    "most": 5,
    "first": 4e-4,
    "total": 3e-3,
    "bare_at": [0.0, 0.01, 0.1],
}


def read(parser: str, text: str) -> dict[str, Any]:
    made = PARSERS[parser]()
    lines = text.splitlines()
    assert made.feed(lines[:2]) == [] and made.feed(lines[2:]) == []
    return made.report()


def test_the_advice_is_read_over_several_lines() -> None:
    said = {"cells": 9, "sound": False, "walls": [WALL], "problems": [{**BENT, "try": ["improve"]}]}
    text = "a line before\n" + json.dumps(said, indent=1) + "\nEnd\n"
    assert read("meshAdvice", text) == {"problems": [BENT], "walls": [WALL]}


@pytest.mark.parametrize(
    "text",
    ["", "no object", '{"problems": [', "[1, 2]", '{"problems": 3, "walls": {}}', "{" * 5000],
)
def test_a_broken_report_never_raises(text: str) -> None:
    assert not any(read("meshAdvice", text).values())
    assert read("surfaceLeak", text) == {}


def test_malformed_rows_are_left_out_and_long_lists_cut() -> None:
    bad = [{**BENT, "at": [1, 2]}, {**BENT, "count": True}, {**BENT, "worst": "x"}, 7]
    rows = [*bad, *([BENT] * 50)]
    walls = [{**WALL, "covered": None}, {**WALL, "wall": 4}, WALL]
    found = read("meshAdvice", json.dumps({"problems": rows, "walls": walls}))
    assert 0 < len(found["problems"]) <= MAX_PROBLEMS
    assert found["walls"] == [WALL]
    endless = json.dumps({"problems": [], "walls": []}).replace("[]", "[NaN, Infinity]")
    assert read("meshAdvice", endless) == {"problems": [], "walls": []}


def test_the_steps_are_ones_the_agent_takes() -> None:
    surface = "constant/geometry/domain.stl"
    wrap = ["stokesmesh", "surface-wrap", surface, "-o", surface, "--size", "0.001"]
    wrap += ["--gap", "0.004", "--inside", "0.01,-0.02,0"]
    steps = [{"name": "wrapSurface", "argv": wrap}, {"name": "check", "argv": ["stokesmesh"]}]
    leak, _wrap, _check, advice = with_advice(steps)
    assert leak["argv"][1:] == [
        *("surface-leak", surface, "--size", "0.001", "--inside", "0.01,-0.02,0")
    ]
    for step in (leak, advice):
        line = " ".join(step["argv"][1:])
        assert any(re.fullmatch(p, line) for p in ARGV_PATTERNS["stokesmesh"]), line
        assert step["parse"] in PARSERS


def test_only_one_place_gets_a_call() -> None:
    here, everywhere, mild = with_calls(
        [BENT, {**BENT, "count": 90_000}, {**BENT, "fails_check": False}]
    )
    assert here["do"]["params"] == {
        "kind": "mend",
        "centre": ["0.012 [m]", "-0.004 [m]", "0.25 [m]"],
    }
    assert "do" not in everywhere and "do" not in mild


def test_a_leak_is_read_over_the_lines_of_its_way() -> None:
    way = ",\n".join("[0.001, 0.002, 0.003]" for _ in range(400))
    text = '{"open": true, "width": 0.0027, "narrowest": [0.02, 0.01, 0.02], "way": [\n'
    found = read("surfaceLeak", text + way + "]}\n")
    assert found == {"open": True, "width": 0.0027, "at": [0.02, 0.01, 0.02]}
    assert read("surfaceLeak", '{"open": false, "none_wider_than": 0.001}') == {"open": False}


def test_a_leak_is_told_with_its_place() -> None:
    def said(**found: Any) -> str:
        return leak_note({"reports": {"findLeak": found}}, 0.002)

    assert said(open=False) == "" and leak_note({}, 0.0) == ""
    wide = said(open=True, width=0.0031, at=[0.01, 0.0, -0.02])
    assert "3.1 mm wide at (10, 0, -20) mm" in wide and "raise wrap_gap" in wide
    assert "covered it" in said(open=True, width=0.001, at=[0.0, 0.0, 0.0])


def test_a_first_layer_of_another_height_is_told() -> None:
    row = {"patch": "blade", "first": 4.7e-5, "first_asked": 1e-4}
    assert "0.047 mm high, not the 0.1 mm" in first_layer_note(row)
    assert first_layer_note({**row, "first": 9e-5}) == ""
    assert first_layer_note({**row, "first_asked": None}) == ""


def host_with_advice(fake: FakeRunner, report: dict[str, Any]) -> None:
    real = fake.call

    def call(method: str, timeout: float = 60.0, **params: Any) -> Any:
        reply = real(method, timeout, **params)
        if method == "host.probe":
            reply["installs"][0].update(mesh_check=True, mesh_advice=True)
        if method == "job.status":
            reply["reports"] = {"check": GOOD_REPORT, "adviseMesh": report}
        return reply

    fake.call = call  # type: ignore[method-assign]


def test_the_problems_and_the_layers_reach_the_quality_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, fake = make(tmp_path)
    wish = {"walls": {"count": 5, "first": 8e-4}}
    monkeypatch.setattr("stokes.mesh.service.layers_asked", lambda _snap: wish)
    bare = {**WALL, "wall": "lid", "covered": 0.0, "layers": 0, "bare_at": None}
    host_with_advice(fake, {"problems": [BENT], "walls": [WALL, bare]})
    info = session.execute("mesh.generate")
    names = [
        step["name"]
        for step in next(p for m, p in reversed(fake.calls) if m == "job.create")["steps"]
    ]
    assert names[-2:] == ["check", "adviseMesh"]
    fake.finish_with()
    settle(session, info["path"])
    assert MeshService.of(session).wait(10.0)  # the tables are written after the state
    said = session.execute("mesh.quality")
    assert [p["what"] for p in said["problems"]] == ["skewed faces"]
    status = session.execute("mesh.status")
    assert "walls: layers on 62 % of the faces of walls" in status["warnings"]
    assert any("0.4 mm high, not the 0.8 mm" in w for w in status["warnings"])
    assert status["error"] == ""
    row = said["layers"][0]
    assert (row["patch"], row["layers_mean"], row["coverage_percent"]) == ("walls", 5, 62.0)
    assert [r["patch"] for r in said["layers"]] == ["walls"], "a wall that was to have none"

    # Its own call makes the change, about four cells round the place
    do = said["problems"][0]["do"]
    made = session.execute(do["command"], **do["params"])
    assert made["kind"] == "mend" and made["uses"] == ["centre", "radius"]
    node = session.require_project().get(made["id"])
    assert node.params["radius"].value > 0


def test_a_mend_needs_a_place(tmp_path: Path) -> None:
    session, _fake = make(tmp_path)
    with pytest.raises(StokesError, match="centre"):
        session.execute("mesh.edit_add", kind="mend")


@pytest.mark.parametrize(
    ("commands", "has"),
    [
        (("check",), False),
        (("advise", "surface-leak"), False),
        (("advise", "surface-leak", "layers-seen"), True),
    ],
)
def test_the_host_says_whether_it_can(
    monkeypatch: pytest.MonkeyPatch, commands: tuple[str, ...], has: bool
) -> None:
    monkeypatch.setattr(engine_env, "stokesmesh_commands", lambda _env: frozenset(commands))
    env: Any = object()
    assert engine_env.has_mesh_advice(env) is has
