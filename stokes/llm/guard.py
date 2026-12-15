"""Guard rails between a small model and the tools: repair, refuse, notice loops, insist on honesty.

**Why** (ADR-0056, measured with Qwen 3.5 4B on the Stokes-task benchmark, 2026-12-13, 7/11 tasks,
24 failed calls): the failures were not bad CFD reasoning but harness-shaped -

- the same search sent nine times in a row, the context filling until the step limit;
- parameters put beside ``command`` instead of inside ``params``, or ``params`` sent as a string;
- lost in a task, the model called ``project.new`` - which replaces the user's project;
- an answer given while the last call of a command had failed.

So: :func:`repair` fixes the common shape mistakes before a call runs; :class:`Guard` refuses a call
that repeats one already made (and says what it returned), refuses project-replacing commands the
user did not ask for, and, when the model answers while a command it tried still stands failed,
returns one correction asking it to fix that or say so plainly. Pure and stdlib only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

#: Commands that replace or close the project the user has open: run only when asked for.
REPLACES_PROJECT = frozenset(
    {
        "project.new",
        "project.open",
        "project.close",
        "project.sample_open",
        "project.recover",
        "project.discard_recovery",
        "tutorial.open",
    }
)
#: Words in the user's request that ask for one of them.
_ASKED = re.compile(
    r"\b(new project|(create|make|start) (a |an |the )?(new |empty |blank )?project|open|close"
    r"|start over|sample|tutorial|recover)\b",
    re.I,
)
#: Identical calls allowed before the guard refuses another.
REPEATS = 2
#: Searches in a row after which a search result says how to stop searching.
SEARCH_STREAK = 4
SEARCH_HINT = (
    "You have searched several times. The common commands and their parameters are in your "
    "instructions: run one with stokes_run. For faces of a part use geometry.faces, then "
    "boundary.assign with target set to the members it returns."
)
#: Refusals in a row after which the model must answer without tools.
STOP_AFTER = 3
#: Corrections sent for unresolved failures before the answer is accepted as it is.
MAX_CORRECTIONS = 1


def _key(tool: str, args: dict[str, Any]) -> str:  # Any: JSON
    return tool + " " + json.dumps(args, sort_keys=True, default=str)


def repair(
    tool: str,
    args: dict[str, Any],  # Any: JSON
    schema_of: Any = None,  # Any: Callable[[str], dict | None], a command's input schema
) -> tuple[dict[str, Any], list[str]]:  # Any: JSON
    """``args`` with the shape mistakes small models make fixed, and what was fixed. With
    ``schema_of``, a lone value where the command wants an array is wrapped in one, and a name
    with dashes or spaces gets underscores (Stokes names are letters, digits and underscores)."""
    fixed: list[str] = []
    out = dict(args)
    if tool == "stokes_run":
        params = out.get("params")
        if isinstance(params, str):
            try:
                parsed = json.loads(params or "{}")
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                out["params"], params = parsed, parsed
                fixed.append("params was a JSON string")
        if params is None:
            params = {}
        extra = {k: v for k, v in out.items() if k not in ("command", "params")}
        if extra and isinstance(params, dict):
            out = {"command": out.get("command"), "params": {**extra, **params}}
            fixed.append(f"moved {sorted(extra)} into params")
    if tool in ("stokes_run", "stokes_describe") and isinstance(out.get("command"), str):
        name = out["command"].strip().strip("`'\"").removeprefix("stokes.").removeprefix("/")
        name = name.replace("/", ".").replace(" ", "")
        if name != out["command"]:
            out["command"] = name
            fixed.append("cleaned the command name")
    if tool == "stokes_run" and schema_of is not None and isinstance(out.get("params"), dict):
        _fit_schema(out, schema_of(str(out.get("command", ""))), fixed)
    return out, fixed


def _fit_schema(out: dict[str, Any], schema: Any, fixed: list[str]) -> None:  # Any: JSON
    props = (schema or {}).get("properties") or {}
    params = dict(out["params"])
    for key, value in params.items():
        want = (props.get(key) or {}).get("type")
        if want == "array" and value is not None and not isinstance(value, list):
            params[key] = [value]
            fixed.append(f"wrapped {key} in a list")
        if key == "name" and isinstance(value, str) and re.search(r"[-\s.]", value.strip()):
            params[key] = re.sub(r"[-\s.]+", "_", value.strip())
            fixed.append("name: dashes and spaces to underscores")
    out["params"] = params


def _error(code: str, message: str, **details: Any) -> dict[str, Any]:  # Any: JSON
    body = {"error": {"code": code, "message": message, "details": details}}
    return {"content": [{"type": "text", "text": json.dumps(body)}], "isError": True}


@dataclass
class Guard:
    """The state of one question: which calls were made, which commands still stand failed."""

    question: str
    seen: dict[str, int] = field(default_factory=dict)
    last_text: dict[str, str] = field(default_factory=dict)
    #: Command -> the message of its latest failure, cleared when a later call of it works.
    failing: dict[str, str] = field(default_factory=dict)
    corrections: int = 0
    #: stokes_search calls in a row; past :data:`SEARCH_STREAK` the result carries a hint.
    searches: int = 0
    #: Refusals in a row; at :data:`STOP_AFTER` the loop asks for an answer with no tools.
    refused_in_a_row: int = 0

    def before(self, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:  # Any: JSON
        """A refusal (an MCP-shaped error result) for a call that must not run, else None."""
        refusal = self._refusal(tool, args)
        self.refused_in_a_row = self.refused_in_a_row + 1 if refusal is not None else 0
        return refusal

    @property
    def must_answer(self) -> bool:
        """True once the model keeps making calls that are refused: it answers with no tools."""
        return self.refused_in_a_row >= STOP_AFTER

    def _refusal(self, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:  # Any: JSON
        key = _key(tool, args)
        if self.seen.get(key, 0) >= REPEATS:
            return _error(
                "assistant.repeated_call",
                f"you already made this exact call {self.seen[key]} times; it returned: "
                f"{self.last_text.get(key, '')[:400]} - do something different, or answer the user",
            )
        command = str(args.get("command", "")) if tool == "stokes_run" else ""
        if command in REPLACES_PROJECT and not _ASKED.search(self.question):
            return _error(
                "assistant.not_asked",
                f"{command} would replace or close the project the user has open, and the user "
                "did not ask for that; work in the open project (project.digest shows it)",
                command=command,
            )
        return None

    def after(
        self, tool: str, args: dict[str, Any], result: dict[str, Any], text: str
    ) -> None:  # Any: JSON
        self.searches = self.searches + 1 if tool == "stokes_search" else 0
        key = _key(tool, args)
        self.seen[key] = self.seen.get(key, 0) + 1
        self.last_text[key] = text
        if tool != "stokes_run":
            return
        command = str(args.get("command", ""))
        if result.get("isError"):
            self.failing[command] = _message(text)
        else:
            self.failing.pop(command, None)

    def hint(self) -> str | None:
        """A note to add to this result: past a streak of searches, how to stop searching."""
        return SEARCH_HINT if self.searches >= SEARCH_STREAK else None

    def before_answer(self) -> str | None:
        """A correction to send instead of accepting the answer, or None to accept it."""
        if not self.failing or self.corrections >= MAX_CORRECTIONS:
            return None
        self.corrections += 1
        listed = "; ".join(f"{c}: {m}" for c, m in self.failing.items())
        return (
            "Before you answer: these commands failed and were not fixed - " + listed + ". "
            "Fix them now if the request needs them, or say plainly in your answer that they "
            "failed and why. Do not say a step worked unless a command did it."
        )


def _message(text: str) -> str:
    try:
        body = json.loads(text)
        return str(body["error"]["message"])[:200]
    except (ValueError, KeyError, TypeError):
        return text[:200]
