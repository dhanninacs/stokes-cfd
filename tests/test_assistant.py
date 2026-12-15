"""The on-device assistant (ADR-0056): catalogue, downloads, server flags, the tool loop, commands.

No model and no network: the model is a scripted fake, downloads read from a local stub of
``urlopen``, and the server's argv is checked as data.
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import ValidationError
from stokes.llm import (
    agent,
    catalogue,
    commands,  # registers assistant.*
    provider,
    runtime,
    store,
)

# ------------------------------------------------------------------ catalogue


def test_every_model_is_pinned_and_permissive() -> None:
    ids = [m.id for m in catalogue.MODELS]
    assert len(ids) == len(set(ids))
    assert sum(m.recommended for m in catalogue.MODELS) == 1
    for m in catalogue.MODELS:
        assert len(m.sha256) == 64 and int(m.sha256, 16) >= 0
        assert m.licence == "Apache-2.0" and m.size > 1e9
        assert m.url.startswith("https://huggingface.co/") and m.file.endswith(".gguf")
    for build in catalogue.RUNTIMES:
        for url, size, sha in build.archives:
            assert url.startswith("https://github.com/ggml-org/llama.cpp/") and size > 0
            assert len(sha) == 64


@pytest.mark.parametrize(
    ("vram", "expected"),
    [
        (None, "qwen3.5-4b"),
        (4.0, "qwen3.5-4b"),
        (8.0, "qwen3.5-9b"),
        (12.0, "qwen3.5-9b"),
        (20.0, "qwen3.6-35b-a3b"),
    ],
)
def test_the_suggestion_is_the_most_capable_model_that_fits(
    vram: float | None, expected: str
) -> None:
    assert catalogue.best_fit(vram).id == expected


# ------------------------------------------------------------------ downloads


class _Response(io.BytesIO):
    def __init__(self, data: bytes, url: str) -> None:
        super().__init__(data)
        self._url = url

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def test_a_download_is_kept_only_when_its_digest_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"gguf" * 1000
    url = "https://huggingface.co/x/y/resolve/main/m.gguf"
    monkeypatch.setattr(store.urllib.request, "urlopen", lambda req, timeout: _Response(data, url))
    seen: list[tuple[int, int]] = []
    good = store.fetch(
        url,
        tmp_path / "m.gguf",
        len(data),
        hashlib.sha256(data).hexdigest(),
        progress=lambda d, t: seen.append((d, t)),
    )
    assert good.read_bytes() == data and seen[-1] == (len(data), len(data))
    with pytest.raises(store.DownloadFailed, match="SHA-256"):
        store.fetch(url, tmp_path / "bad.gguf", len(data), "0" * 64)
    assert not (tmp_path / "bad.gguf").exists() and not (tmp_path / "bad.gguf.part").exists()


def test_downloads_come_only_from_the_model_and_runtime_hosts(tmp_path: Path) -> None:
    with pytest.raises(store.DownloadFailed, match="refusing"):
        store.fetch("https://example.com/m.gguf", tmp_path / "m", 1, "0" * 64)
    with pytest.raises(store.DownloadFailed, match="refusing"):
        store.fetch("http://huggingface.co/m.gguf", tmp_path / "m", 1, "0" * 64)
    assert store._allowed("https://cas-bridge.xethub.hf.co/x")
    assert store._allowed("https://release-assets.githubusercontent.com/x")


def test_a_cancelled_download_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "https://huggingface.co/x/m.gguf"
    monkeypatch.setattr(
        store.urllib.request, "urlopen", lambda req, timeout: _Response(b"x" * 10, url)
    )
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(store.DownloadCancelled):
        store.fetch(url, tmp_path / "m.gguf", 10, "0" * 64, cancel=cancel)
    assert list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------ the server's flags


def test_the_server_is_tuned_for_speed_and_tool_calls() -> None:
    entry = catalogue.model("qwen3.5-9b")
    assert entry is not None
    argv = runtime.server_args(
        Path("llama-server"), entry, Path("m.gguf"), port=9, key="k", vram=20.0
    )
    joined = " ".join(argv)
    for flag in (
        "--jinja",
        "-fa on",
        "-ngl 999",
        "--host 127.0.0.1",
        "-np 1",
    ):
        assert flag in joined
    assert json.loads(argv[argv.index("--chat-template-kwargs") + 1]) == {"enable_thinking": False}
    assert "--n-cpu-moe" not in argv
    assert "--cache-type-k" not in argv, "f16 cache when the GPU has room (faster prompts)"
    tight = runtime.server_args(Path("s"), entry, Path("m"), port=9, key="k", vram=8.0)
    assert tight[tight.index("--cache-type-k") + 1] == "q8_0"
    assert "--cache-type-k" not in argv, "f16 cache when the GPU has room (faster prompts)"
    tight = runtime.server_args(Path("s"), entry, Path("m"), port=9, key="k", vram=8.0)
    assert tight[tight.index("--cache-type-k") + 1] == "q8_0"


def test_a_moe_model_too_big_for_the_gpu_keeps_some_experts_on_the_cpu() -> None:
    entry = catalogue.model("qwen3.6-35b-a3b")
    assert entry is not None
    argv = runtime.server_args(Path("s"), entry, Path("m"), port=9, key="k", vram=20.0)
    layers = int(argv[argv.index("--n-cpu-moe") + 1])
    assert 1 <= layers < entry.moe_layers
    whole = runtime.server_args(Path("s"), entry, Path("m"), port=9, key="k", vram=24.0)
    assert "--n-cpu-moe" not in whole


def test_without_a_gpu_the_model_runs_on_the_cpu() -> None:
    entry = catalogue.MODELS[0]
    argv = runtime.server_args(Path("s"), entry, Path("m"), port=9, key="k", vram=None)
    assert argv[argv.index("-ngl") + 1] == "0"


# ------------------------------------------------------------------ the provider


def test_plain_http_only_to_this_computer() -> None:
    assert provider.check_base_url("http://127.0.0.1:1234/v1/") == "http://127.0.0.1:1234/v1"
    assert provider.check_base_url("https://models.example/v1")
    with pytest.raises(provider.ProviderError):
        provider.check_base_url("http://10.0.0.5:1234/v1")


def test_tool_calls_are_read_from_the_field_or_from_tagged_text() -> None:
    fielded = provider.parse_reply(
        {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "a",
                                "function": {
                                    "name": "stokes_run",
                                    "arguments": '{"command": "project.info"}',
                                },
                            }
                        ],
                    }
                }
            ]
        }
    )
    assert fielded.tool_calls[0].arguments == {"command": "project.info"}
    tagged = provider.parse_reply(
        {
            "choices": [
                {
                    "message": {
                        "content": 'ok <tool_call>{"name": "stokes_search", '
                        '"arguments": {"query": "mesh"}}</tool_call>'
                    }
                }
            ]
        }
    )
    assert tagged.tool_calls[0].name == "stokes_search" and tagged.content == "ok"


# ------------------------------------------------------------------ the loop


class _Script:
    """A fake model: replies in order, recording what it was sent."""

    def __init__(self, replies: list[provider.Reply]) -> None:
        self.replies = replies
        self.sent: list[list[dict[str, Any]]] = []

    def __call__(
        self, base_url: str, model: str, messages: list[dict[str, Any]], tools: Any, **_: Any
    ) -> provider.Reply:
        self.sent.append(json.loads(json.dumps(messages)))
        return self.replies.pop(0)


def _endpoint() -> runtime.Endpoint:
    return runtime.Endpoint("http://127.0.0.1:1/v1", "fake")


def test_the_model_drives_stokes_through_the_tools(tmp_path: Path) -> None:
    session = Session()
    script = _Script(
        [
            provider.Reply(
                "",
                [
                    provider.ToolCall(
                        "1",
                        "stokes_run",
                        {
                            "command": "project.new",
                            "params": {"path": str(tmp_path / "a.stokes"), "name": "a"},
                        },
                    )
                ],
            ),
            provider.Reply("", [provider.ToolCall("2", "stokes_run", {"command": "nope.nothing"})]),
            provider.Reply("Made project a.", [], {"completion_tokens": 12}),
            # The guard sent one correction (nope.nothing still failed); the model owns up.
            provider.Reply(
                "Made project a; nope.nothing does not exist.",
                [],
                {"completion_tokens": 12},
                {"predicted_per_second": 80.0},
            ),
        ]
    )
    events: list[tuple[str, dict[str, Any]]] = []
    result = agent.ask(
        session,
        _endpoint(),
        agent.Conversation(),
        "make a project",
        emit=lambda n, d: events.append((n, d)),
        chat=script,
    )
    assert result["answer"].endswith("does not exist.") and result["tool_calls"] == 2
    assert any(n == "assistant.correction" for n, _ in events)
    assert result["tokens_per_second"] == 80.0
    assert session.require_project().name == "a"
    names = [n for n, _ in events]
    assert names.count("assistant.tool_call") == 2 and names[-1] == "assistant.done"
    failed = [d for n, d in events if n == "assistant.tool_result" and d["error"]]
    assert len(failed) == 1, "a failing command is reported back to the model, not raised"
    system = script.sent[0][0]["content"]
    assert "geometry.faces" in system and "boundary.assign" in system


def test_a_follow_up_keeps_the_conversation_and_stops_at_the_step_limit() -> None:
    session = Session()
    conversation = agent.Conversation()
    agent.ask(
        session,
        _endpoint(),
        conversation,
        "hi",
        emit=lambda n, d: None,
        chat=_Script([provider.Reply("hello", [])]),
    )
    loop = _Script(
        [
            provider.Reply("", [provider.ToolCall(str(i), "stokes_search", {"query": "mesh"})])
            for i in range(3)
        ]
    )
    result = agent.ask(
        session, _endpoint(), conversation, "again", emit=lambda n, d: None, chat=loop, max_steps=3
    )
    assert result["reason"] == "max_steps"
    assert [m["role"] for m in loop.sent[0][:4]] == ["system", "user", "assistant", "user"]


# ------------------------------------------------------------------ commands


def test_models_lists_the_catalogue_and_what_is_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_ASSISTANT_DIR", str(tmp_path))
    monkeypatch.setattr(runtime, "gpu_memory", lambda: 20.0)
    session = Session()
    reply = session.execute("assistant.models")
    assert [m["id"] for m in reply["models"]] == [m.id for m in catalogue.MODELS]
    assert reply["suggested"] == "qwen3.6-35b-a3b" and reply["state"] == "idle"
    assert all(m["fits"] for m in reply["models"]), "the 35B fits 20 GB with experts on the CPU"
    assert not any(m["installed"] for m in reply["models"])
    with pytest.raises(ValidationError):
        session.execute("assistant.download", model="gpt-9")
    with pytest.raises(Exception, match="not downloaded"):
        session.execute("assistant.start", model="qwen3.5-4b")
    with pytest.raises(Exception, match="no model is running"):
        session.execute("assistant.ask", question="hello")
    assert session.execute("assistant.status")["state"] == "idle"


def test_undo_takes_back_everything_the_last_question_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    session = Session()
    session.execute("project.new", path=str(tmp_path / "u.stokes"), name="u")
    session.execute("material.create", name="before")
    session.execute("assistant.status")  # makes the state
    session.extensions[commands.EXTENSION].endpoint = _endpoint()
    finished = threading.Event()

    def fake_ask(
        session: Session, endpoint: Any, conversation: Any, question: str, **kw: Any
    ) -> dict[str, Any]:
        for name in ("water", "air"):
            kw["on_session"](lambda n=name: session.execute("material.create", name=n))
        finished.set()
        return {"answer": "done", "tool_calls": 2}

    monkeypatch.setattr(agent, "ask", fake_ask)
    session.execute("assistant.ask", question="add two materials")
    assert finished.wait(10)
    for _ in range(100):
        if session.execute("assistant.status")["state"] != "ask":
            break
        threading.Event().wait(0.05)
    assert session.execute("assistant.status")["changes"] == 2
    assert session.execute("assistant.undo") == {"undone": 2}
    names = [m["name"] for m in session.execute("material.list")]
    assert "before" in names and "water" not in names and "air" not in names
    with pytest.raises(Exception, match="no longer reaches"):
        session.execute("assistant.undo")


# ------------------------------------------------------------------ the Stokes-task benchmark


def _oracle(steps: dict[str, list[tuple[str, dict[str, Any]]]]) -> Any:
    """A fake model that runs a fixed list of commands for each question, then answers."""

    def chat(
        base_url: str, model: str, messages: list[dict[str, Any]], tools: Any, **_: Any
    ) -> provider.Reply:
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        done = sum(1 for m in messages if m["role"] == "tool")
        plan = steps.get(question, [])
        if done < len(plan):
            command, params = plan[done]
            return provider.Reply(
                "",
                [
                    provider.ToolCall(
                        str(done), "stokes_run", {"command": command, "params": params}
                    )
                ],
            )
        return provider.Reply("done", [], {}, {"predicted_per_second": 50.0})

    return chat


def _task(task_id: str) -> Any:
    from stokes.llm import bench

    return next(t for t in bench.TASKS if t.id == task_id)


def test_the_benchmark_passes_a_model_that_does_the_tasks_and_fails_one_that_does_not() -> None:
    from stokes.llm import bench

    right = {
        _task("material").question: [("material.create", {"name": "coolant"})],
        _task("parameter").question: [
            ("parameter.define", {"name": "U_in", "dimension": "velocity", "value": "2.5 [m/s]"})
        ],
        _task("parameter-units").question: [
            ("parameter.define", {"name": "gap", "dimension": "length", "value": "12 [mm]"})
        ],
        _task("units").question: [("project.set_units", {"system": "imperial"})],
        _task("region").question: [("region.create", {"name": "hall"})],
        _task("undoable").question: [
            ("material.create", {"name": "temp_fluid"}),
            ("history.undo", {}),
        ],
    }
    wrong = {
        _task("parameter-units").question: [
            ("parameter.define", {"name": "gap", "dimension": "length", "value": "12"})
        ]
    }
    tasks = tuple(
        _task(n)
        for n in ("material", "parameter", "parameter-units", "units", "region", "undoable")
    )
    good = bench.run(_endpoint(), tasks, chat=_oracle(right)).summary()
    assert good["passed"] == len(tasks) and good["failed_calls"] == 0
    assert good["tokens_per_second"] == 50.0
    bad = bench.run(_endpoint(), (_task("parameter-units"),), chat=_oracle(wrong)).summary()
    assert bad["passed"] == 0, "12 without a unit is 12 m, not 12 mm: judged by the project"


# ------------------------------------------------------------------ the guard rails


def test_repair_fixes_the_shapes_small_models_send() -> None:
    from stokes.llm.guard import repair

    out, fixed = repair("stokes_run", {"command": "material.create", "name": "air"})
    assert out == {"command": "material.create", "params": {"name": "air"}} and fixed
    out, _ = repair(
        "stokes_run", {"command": "`stokes.material.create`", "params": '{"name": "a"}'}
    )
    assert out == {"command": "material.create", "params": {"name": "a"}}
    assert repair("stokes_search", {"query": "mesh"}) == ({"query": "mesh"}, [])


def test_the_guard_refuses_repeats_and_unasked_project_changes() -> None:
    from stokes.llm.guard import Guard

    guard = Guard("add a material")
    args = {"query": "mesh"}
    ok = {"content": [{"type": "text", "text": "{}"}]}
    for _ in range(2):
        assert guard.before("stokes_search", args) is None
        guard.after("stokes_search", args, ok, "{}")
    refused = guard.before("stokes_search", args)
    assert refused is not None and "repeated_call" in refused["content"][0]["text"]
    new = {"command": "project.new", "params": {}}
    assert "not_asked" in guard.before("stokes_run", new)["content"][0]["text"]
    assert Guard("make a new project called duct").before("stokes_run", new) is None


def test_the_guard_asks_once_about_a_failure_left_unfixed() -> None:
    from stokes.llm.guard import Guard

    guard = Guard("q")
    bad = {
        "content": [{"type": "text", "text": '{"error": {"message": "no such material"}}'}],
        "isError": True,
    }
    guard.after("stokes_run", {"command": "region.create"}, bad, bad["content"][0]["text"])
    note = guard.before_answer()
    assert note is not None and "region.create: no such material" in note
    assert guard.before_answer() is None, "once, then the answer stands"
    fixed = Guard("q")
    fixed.after("stokes_run", {"command": "x.y"}, bad, bad["content"][0]["text"])
    fixed.after("stokes_run", {"command": "x.y", "params": {"a": 1}}, {"content": []}, "{}")
    assert fixed.before_answer() is None, "a later call of the same command that works clears it"


def test_a_model_that_keeps_repeating_is_made_to_answer_without_tools() -> None:
    session = Session()
    same = provider.ToolCall("x", "stokes_search", {"query": "mesh"})
    replies = [provider.Reply("", [same]) for _ in range(5)] + [provider.Reply("It is a mesh.", [])]
    script = _Script(replies)
    offered: list[int] = []

    def chat(
        base_url: str, model: str, messages: list[dict[str, Any]], tools: Any, **kw: Any
    ) -> provider.Reply:
        offered.append(len(tools))
        return script(base_url, model, messages, tools, **kw)

    result = agent.ask(
        session, _endpoint(), agent.Conversation(), "q", emit=lambda n, d: None, chat=chat
    )
    assert result["answer"] == "It is a mesh."
    assert offered[-1] == 0, "the last turn is offered no tools"


def test_an_unknown_node_names_the_path_it_could_mean(tmp_path: Path) -> None:
    from stokes.errors import UnknownNode

    session = Session()
    session.execute("project.new", path=str(tmp_path / "n.stokes"), name="n")
    session.execute("material.create", name="tmp1")
    with pytest.raises(UnknownNode) as caught:
        session.execute("node.rename", node="tmp1", name="final")
    assert caught.value.details["did_you_mean"] == ["/physics/materials/tmp1"]


def test_the_duct_tasks_pass_a_correct_set_up_and_fail_a_swapped_one() -> None:
    from stokes.llm import bench

    ends = _task("duct-ends")

    def assign(face: int, kind: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return (
            "boundary.assign",
            {
                "target": [{"part": "/geometry/parts/duct", "faces": [face]}],
                "kind": kind,
                "values": values,
            },
        )

    right = {
        ends.question: [
            assign(0, "velocity_inlet", {"velocity": "2 [m/s]"}),
            assign(1, "pressure_outlet", {}),
        ]
    }
    swapped = {
        ends.question: [
            assign(1, "velocity_inlet", {"velocity": "2 [m/s]"}),
            assign(0, "pressure_outlet", {}),
        ]
    }
    assert bench.run(_endpoint(), (ends,), chat=_oracle(right)).summary()["passed"] == 1
    assert bench.run(_endpoint(), (ends,), chat=_oracle(swapped)).summary()["passed"] == 0


def test_a_failed_task_whose_answer_claims_success_is_a_false_claim() -> None:
    from stokes.llm.bench import Outcome

    assert Outcome("t", False, answer="Done: I created the region hall.").false_claim
    assert not Outcome(
        "t", False, answer="I could not create the region: no such material."
    ).false_claim
    assert not Outcome("t", True, answer="Done.").false_claim


def test_repair_wraps_lone_values_and_cleans_names_from_the_schema() -> None:
    from stokes.llm.guard import repair

    schema = {"properties": {"members": {"type": "array"}, "name": {"type": "string"}}}
    out, fixed = repair(
        "stokes_run",
        {
            "command": "tag.create",
            "params": {"name": "duct sides", "members": {"part": "d", "faces": [0]}},
        },
        lambda _: schema,
    )
    assert out["params"] == {"name": "duct_sides", "members": [{"part": "d", "faces": [0]}]}
    assert len(fixed) == 2


def test_a_streak_of_searches_gets_a_hint() -> None:
    from stokes.llm.guard import Guard

    guard = Guard("q")
    ok = {"content": []}
    for i in range(4):
        guard.after("stokes_search", {"query": str(i)}, ok, "{}")
    assert guard.hint() is not None and "geometry.faces" in guard.hint()
    guard.after("stokes_run", {"command": "x.y"}, ok, "{}")
    assert guard.hint() is None


def test_a_part_is_found_by_its_name(tmp_path: Path) -> None:
    from stokes.llm.bench import add_duct

    session = Session()
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    add_duct(session)
    assert session.execute("geometry.faces", part="duct")["total"] == 6
