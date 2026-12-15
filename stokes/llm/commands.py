"""assistant.*: the on-device assistant - pick a model, download it, start it, ask it (ADR-0056).

The model runs on this computer (llama.cpp's `llama-server`, or the user's own LM Studio, Ollama or
any OpenAI-compatible server) and drives Stokes through the same tools as the MCP connector.
Downloads, the server start and every question run on their own threads and report by events
(`assistant.download_progress`, `assistant.ready`, `assistant.tool_call`, `assistant.message`,
`assistant.done`, ...); the commands a model calls run where every command runs, through the
geometry store's hand-off to the server's event loop.

Nothing here touches the project except through the tools, so every change the assistant makes
is an ordinary journaled, undoable command.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.log import fields, get_logger

log = get_logger(__name__)

EXTENSION = "assistant"
_PROGRESS_INTERVAL_S = 0.25
_lock = threading.Lock()


class AssistantBusy(StokesError):
    code = "assistant.busy"


class AssistantNotReady(StokesError):
    code = "assistant.not_ready"


@dataclass
class _State:
    """The assistant of one session."""

    endpoint: Any = None  # Any: stokes.llm.runtime.Endpoint (imported lazily)
    conversation: Any = None  # Any: stokes.llm.agent.Conversation
    tools: Any = None  # Any: stokes.llm.agent.LocalTools
    task: str = ""  # "download" | "start" | "ask" while one runs
    cancel: threading.Event = field(default_factory=threading.Event)
    download: dict[str, Any] | None = None  # Any: JSON progress
    last: dict[str, Any] | None = None  # Any: JSON stats of the last answer
    #: The undo step on top when the last question was asked: what `assistant.undo` goes back to.
    mark: Any = None  # Any: stokes.model.Command | None
    marked: bool = False


def _state(ctx: CommandContext) -> _State:
    with _lock:
        found = ctx.session.extensions.get(EXTENSION)
        if not isinstance(found, _State):
            found = _State()
            ctx.session.extensions[EXTENSION] = found
        return found


def _claim(state: _State, task: str) -> threading.Event:
    with _lock:
        if state.task:
            raise AssistantBusy(f"the assistant is busy ({state.task}); wait or cancel it")
        state.task = task
        state.cancel = threading.Event()
        return state.cancel


def _release(state: _State) -> None:
    with _lock:
        state.task = ""


def _background(
    ctx: CommandContext, state: _State, name: str, work: Any
) -> None:  # Any: a callable
    session = ctx.session

    def run() -> None:
        try:
            work()
        except StokesError as exc:
            log.warning("assistant task failed", extra=fields(task=name, code=exc.code))
            session.emit(f"assistant.{name}_failed", error=exc.to_dict())
        except Exception as exc:  # the thread must report, not die silently
            log.exception("assistant task crashed")
            session.emit(
                f"assistant.{name}_failed",
                error={"code": "assistant.error", "message": str(exc), "details": {}},
            )
        finally:
            _release(state)

    threading.Thread(target=run, name=f"stokes-assistant-{name}", daemon=True).start()


def _entry(model: str) -> Any:  # Any: LocalModel
    from stokes.llm import catalogue

    entry = catalogue.model(model)
    if entry is None:
        raise ValidationError(
            f"no local model {model!r}; assistant.models lists them",
            details={"parameter": "model", "choices": [m.id for m in catalogue.MODELS]},
        )
    return entry


def _runtime() -> Any:  # Any: RuntimeBuild | None
    from stokes.llm import catalogue

    return catalogue.RUNTIMES[0] if sys.platform == "win32" else None


@command("assistant.models", params=(), requires_project=False, mutates=False)
def assistant_models(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The models the assistant can download, which are here, which fits this GPU, and the
    runtime that runs them. Reads the disk and asks `nvidia-smi` once; downloads nothing."""
    from stokes.llm import catalogue, runtime, store

    vram = runtime.gpu_memory()
    build = _runtime()
    program = store.server_program(build) if build is not None else None
    state = _state(ctx)
    return {
        "models": [
            {**store.describe(m), "fits": catalogue.runs_on(m, vram)} for m in catalogue.MODELS
        ],
        "suggested": catalogue.best_fit(vram).id,
        "gpu_memory_gib": round(vram, 1) if vram is not None else None,
        "runtime": {
            **(build.to_json() if build is not None else {"id": None, "size": 0}),
            "installed": program is not None,
            "program": str(program) if program is not None else None,
            "note": None
            if build is not None
            else "on this system run llama-server, LM Studio or Ollama "
            "yourself and connect with assistant.start base_url",
        },
        "folder": str(store.root()),
        "disk_free": store.disk_free(),
        "state": state.task or ("ready" if state.endpoint is not None else "idle"),
        "endpoint": state.endpoint.to_json() if state.endpoint is not None else None,
    }


@command(
    "assistant.download",
    params=(ParamDef("model", "string", description="A model id from assistant.models."),),
    requires_project=False,
    mutates=False,
)
def assistant_download(ctx: CommandContext, model: str) -> dict[str, Any]:  # Any: JSON
    """Download the model (and on Windows the llama.cpp runtime, once), each checked against the
    catalogue's SHA-256. Progress and the outcome arrive as events."""
    from stokes.llm import store

    entry = _entry(model)
    build = _runtime()
    need = entry.size if not store.installed(entry) else 0
    if build is not None and store.server_program(build) is None:
        need += sum(size for _, size, _ in build.archives) * 2  # the zips and what they unpack to
    if need and store.disk_free() < need + 1024**3:
        raise ValidationError(
            f"not enough free disk in {store.root()} for {entry.label}",
            details={"needed": need, "free": store.disk_free()},
        )
    state = _state(ctx)
    cancel = _claim(state, "download")
    session = ctx.session
    last = [0.0]

    def progress(stage: str) -> Any:  # Any: a progress callback
        def report(done: int, total: int) -> None:
            now = time.monotonic()
            if done < total and now - last[0] < _PROGRESS_INTERVAL_S:
                return
            last[0] = now
            state.download = {"model": entry.id, "stage": stage, "done": done, "total": total}
            session.emit("assistant.download_progress", **state.download)

        return report

    def work() -> None:
        if build is not None and store.server_program(build) is None:
            store.download_runtime(build, progress=progress("runtime"), cancel=cancel)
        if not store.installed(entry):
            store.download_model(entry, progress=progress("model"), cancel=cancel)
        state.download = None
        session.emit("assistant.downloaded", model=entry.id, path=str(store.model_path(entry)))

    _background(ctx, state, "download", work)
    return {"started": True, "model": entry.id, "bytes": need}


@command("assistant.cancel", params=(), requires_project=False, mutates=False)
def assistant_cancel(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Stop a download, a server start or the current question."""
    state = _state(ctx)
    with _lock:
        task = state.task
    if task:
        state.cancel.set()
    return {"cancelled": bool(task), "task": task or None}


@command(
    "assistant.remove",
    params=(ParamDef("model", "string", description="A model id from assistant.models."),),
    requires_project=False,
    mutates=False,
)
def assistant_remove(ctx: CommandContext, model: str) -> dict[str, Any]:  # Any: JSON
    """Delete a downloaded model's file (stopping it first if it is the running one)."""
    from stokes.llm import runtime, store

    entry = _entry(model)
    state = _state(ctx)
    if state.endpoint is not None and state.endpoint.model == entry.id:
        runtime.stop(state.endpoint)
        state.endpoint = None
    return {"model": entry.id, "removed": store.remove_model(entry)}


@command(
    "assistant.start",
    params=(
        ParamDef(
            "model",
            "string",
            required=False,
            description="A downloaded model id; default: the suggested one.",
        ),
        ParamDef(
            "base_url",
            "string",
            required=False,
            description="Instead of a downloaded model: "
            "your own OpenAI-compatible server, e.g. http://127.0.0.1:1234/v1 (LM Studio) or "
            "http://127.0.0.1:11434/v1 (Ollama).",
        ),
        ParamDef(
            "server_model",
            "string",
            required=False,
            description="With base_url: the model name on that server; default: its first.",
        ),
        ParamDef(
            "think",
            "boolean",
            required=False,
            default=False,
            description="Let the model "
            "reason before it answers (slower; off is better for tool calls).",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def assistant_start(
    ctx: CommandContext,
    model: str | None = None,
    base_url: str | None = None,
    server_model: str | None = None,
    think: bool = False,
) -> dict[str, Any]:  # Any: JSON
    """Start the local model (or connect to your own server); `assistant.ready` says when."""
    from stokes.llm import catalogue, provider, runtime, store

    state = _state(ctx)
    session = ctx.session
    if base_url:
        url = provider.check_base_url(base_url)
        cancel = _claim(state, "start")

        def connect() -> None:
            names = provider.list_models(url)
            name = server_model or (names[0] if names else "")
            if not name:
                raise provider.ProviderError("the server lists no models")
            runtime.stop(state.endpoint)
            state.endpoint = runtime.Endpoint(url, name, "", f"{name} at {url}")
            if not cancel.is_set():
                session.emit("assistant.ready", **state.endpoint.to_json())

        _background(ctx, state, "start", connect)
        return {"started": True, "base_url": url}
    vram = runtime.gpu_memory()
    entry = _entry(model or catalogue.best_fit(vram).id)
    if not store.installed(entry):
        raise AssistantNotReady(
            f"{entry.label} is not downloaded yet; use assistant.download",
            details={"model": entry.id},
        )
    build = _runtime()
    program = store.server_program(build) if build is not None else None
    if program is None:
        raise runtime.RuntimeMissing(
            "no llama-server here: download a model on Windows (it brings the runtime), or start "
            "your own server and pass base_url"
        )
    cancel = _claim(state, "start")
    session.emit("assistant.starting", model=entry.id, label=entry.label)

    def launch() -> None:
        runtime.stop(state.endpoint)
        state.endpoint = None
        state.endpoint = runtime.start(
            program,
            entry,
            store.model_path(entry),
            log_dir=store.root() / "logs",
            vram=vram,
            think=think,
            cancel=cancel,
        )
        session.emit("assistant.ready", **state.endpoint.to_json())

    _background(ctx, state, "start", launch)
    return {"started": True, "model": entry.id}


@command("assistant.stop", params=(), requires_project=False, mutates=False)
def assistant_stop(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Stop the local model server (a connected server of your own is only forgotten)."""
    from stokes.llm import runtime

    state = _state(ctx)
    was = state.endpoint is not None
    runtime.stop(state.endpoint)
    state.endpoint = None
    ctx.session.emit("assistant.stopped")
    return {"stopped": was}


@command("assistant.status", params=(), requires_project=False, mutates=False)
def assistant_status(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """What the assistant is doing, which model answers, and the last answer's speed."""
    state = _state(ctx)
    turns = len(state.conversation.messages) if state.conversation is not None else 0
    return {
        "state": state.task or ("ready" if state.endpoint is not None else "idle"),
        "endpoint": state.endpoint.to_json() if state.endpoint is not None else None,
        "download": state.download,
        "last": state.last,
        "messages": turns,
        "changes": _changes(ctx, state),
    }


def _changes(ctx: CommandContext, state: _State) -> int | None:
    """Undo steps the last question added (None: none asked, or the history moved past it)."""
    if not state.marked:
        return None
    return ctx.session.undo.steps_since(state.mark)


@command("assistant.undo", params=(), requires_project=True, mutates=False)
def assistant_undo(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Take back everything the last question changed, one `history.undo` per step (each one
    journaled and redoable). Refused while the assistant is answering, and when the history no
    longer reaches back to where the question started."""
    state = _state(ctx)
    if state.task == "ask":
        raise AssistantBusy("the assistant is answering; cancel first")
    steps = _changes(ctx, state)
    if steps is None:
        raise ValidationError(
            "the history no longer reaches back to the last question; use undo step by step",
            code="assistant.undo_unavailable",
        )
    for _ in range(steps):
        ctx.session.execute("history.undo")
    state.marked = False
    return {"undone": steps}


@command(
    "assistant.ask",
    params=(ParamDef("question", "string", description="Your request, in plain words."),),
    requires_project=False,
    mutates=False,
)
def assistant_ask(ctx: CommandContext, question: str) -> dict[str, Any]:  # Any: JSON
    """Ask the running model; it works through the tools and answers in an `assistant.message`.
    Each command it runs is an ordinary journaled, undoable command."""
    from stokes.geometry.store import GeometryStore
    from stokes.llm import agent

    text = question.strip()
    if not text:
        raise ValidationError("ask something", details={"parameter": "question"})
    state = _state(ctx)
    if state.endpoint is None:
        raise AssistantNotReady("no model is running; assistant.start first")
    cancel = _claim(state, "ask")
    session = ctx.session
    if state.conversation is None:
        state.conversation = agent.Conversation()
    if state.tools is None:
        state.tools = agent.LocalTools(session)
    store = GeometryStore.of(session)

    def on_session(action: Any) -> Any:  # Any: a command's callable and its result
        return store.on_session_thread(action, cancel)

    def emit(name: str, data: dict[str, Any]) -> None:  # Any: JSON
        session.emit(name, **data)

    def work() -> None:
        result = agent.ask(
            session,
            state.endpoint,
            state.conversation,
            text,
            emit=emit,
            on_session=on_session,
            cancel=cancel,
            tools=state.tools,
        )
        state.last = {k: v for k, v in result.items() if k != "answer"}

    state.mark, state.marked = session.undo.top, True
    session.emit("assistant.asked", question=text)
    _background(ctx, state, "ask", work)
    return {"started": True}


@command("assistant.reset", params=(), requires_project=False, mutates=False)
def assistant_reset(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Forget the conversation (the model keeps running)."""
    state = _state(ctx)
    if state.task == "ask":
        raise AssistantBusy("the assistant is answering; cancel first")
    state.conversation = None
    return {"reset": True}
