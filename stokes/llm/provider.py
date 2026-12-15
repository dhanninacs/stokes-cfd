"""An OpenAI-compatible chat client with tools, over the standard library (ADR-0010, ADR-0056).

One wire format reaches every local server the assistant supports: llama.cpp's `llama-server`,
LM Studio, Ollama and vLLM all speak `/v1/chat/completions` with `tools`. Plain HTTP is allowed
only to the loopback address; anything else needs HTTPS. Keys are passed in, never stored here.

Import rule: stdlib only.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from stokes.llm.store import AssistantError

MAX_REPLY_BYTES = 8 * 1024 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class ProviderError(AssistantError):
    code = "assistant.provider_error"


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]  # Any: JSON
    raw: str = ""


@dataclass
class Reply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)  # Any: JSON
    timings: dict[str, Any] = field(default_factory=dict)  # Any: JSON (llama.cpp's speeds)


def check_base_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK):
        return url.rstrip("/")
    raise ProviderError(
        "a model server is reached over https, or plain http on this computer only",
        details={"url_host": host},
    )


_TAGGED = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def _arguments(text: Any) -> dict[str, Any]:  # Any: JSON in, JSON out
    if isinstance(text, dict):
        return text
    try:
        value = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {"_unparsed": str(text)}
    return value if isinstance(value, dict) else {"_value": value}


def parse_reply(data: dict[str, Any]) -> Reply:  # Any: JSON
    """One chat completion's message, with tool calls in the field or, from a model whose
    server did not parse them, as `<tool_call>` JSON in the text."""
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError("the model server's reply has no message") from exc
    content = str(message.get("content") or "")
    calls: list[ToolCall] = []
    for i, call in enumerate(message.get("tool_calls") or []):
        fn = call.get("function") or {}
        calls.append(
            ToolCall(
                str(call.get("id") or f"call_{i}"),
                str(fn.get("name") or ""),
                _arguments(fn.get("arguments")),
                str(fn.get("arguments") or ""),
            )
        )
    if not calls:
        for i, match in enumerate(_TAGGED.finditer(content)):
            body = _arguments(match.group(1))
            calls.append(
                ToolCall(f"text_{i}", str(body.get("name", "")), _arguments(body.get("arguments")))
            )
        if calls:
            content = _TAGGED.sub("", content).strip()
    return Reply(content, calls, dict(data.get("usage") or {}), dict(data.get("timings") or {}))


def chat(
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],  # Any: JSON
    tools: list[dict[str, Any]],  # Any: JSON
    *,
    key: str = "",
    temperature: float = 0.2,
    max_tokens: int = 2048,
    timeout: float = 300.0,
) -> Reply:
    request_body: dict[str, Any] = {  # Any: JSON
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if tools:  # no tools: the model must answer in words
        request_body["tools"] = tools
        request_body["tool_choice"] = "auto"
    body = json.dumps(request_body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(  # noqa: S310 - checked scheme and host
        check_base_url(base_url) + "/chat/completions", data=body, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - checked
            raw = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(4000).decode("utf-8", errors="replace")
        raise ProviderError(f"the model server answered {exc.code}: {detail[:300]}") from exc
    except OSError as exc:
        raise ProviderError(f"could not reach the model server: {exc}") from exc
    if len(raw) > MAX_REPLY_BYTES:
        raise ProviderError("the model server's reply is too large")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ProviderError("the model server's reply is not JSON") from exc
    return parse_reply(data)


def list_models(base_url: str, key: str = "", timeout: float = 5.0) -> list[str]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    request = urllib.request.Request(check_base_url(base_url) + "/models", headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - checked
            data = json.loads(response.read(MAX_REPLY_BYTES))
    except (OSError, ValueError) as exc:
        raise ProviderError(f"could not list the server's models: {exc}") from exc
    return [str(m.get("id")) for m in data.get("data", []) if isinstance(m, dict)]
