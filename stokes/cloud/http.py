"""One bounded JSON request to the service.

HTTPS only, and no redirect is followed: a redirect would carry the token to another address. An
error never quotes the request or a token.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import check_base
from .model import CloudError, CloudRefused, SignedOut, Unreachable, plain

MAX_REPLY_BYTES = 1024 * 1024
TIMEOUT_S = 30.0
AGENT = "stokes"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:  # Any: urllib's signature
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def call(
    base: str,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,  # Any: JSON
    form: dict[str, str] | None = None,
    token: str = "",
    key: str = "",
    timeout_s: float = TIMEOUT_S,
) -> Any:  # Any: JSON
    """``key`` names one intention: the service does a repeated request with it once."""
    headers = {"Accept": "application/json", "User-Agent": AGENT}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    request = urllib.request.Request(  # noqa: S310 - checked by check_base
        check_base(base) + path, data=data, headers=headers, method=method
    )
    try:
        with _OPENER.open(request, timeout=timeout_s) as response:
            raw = response.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise _refusal(exc) from None
    except OSError:
        raise Unreachable(
            "Stokes Cloud did not answer. It may not be open yet, or this computer is offline."
        ) from None
    if len(raw) > MAX_REPLY_BYTES:
        raise CloudError("the service's reply is too large")
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise CloudError("the service's reply is not JSON") from None


def _refusal(exc: urllib.error.HTTPError) -> CloudError:
    """The service's own reason where it gave one: ``{"error": "code", "message": "..."}``."""
    code = said = ""
    try:
        reply = json.loads(exc.read(8000))
        if isinstance(reply, dict):
            code, said = plain(reply.get("error"), 60), plain(reply.get("message"))
    except (OSError, ValueError):
        code = said = ""
    if exc.code == 401 or code == "invalid_grant":
        return SignedOut("you are signed out of Stokes Cloud; sign in again", status=exc.code)
    if exc.code == 429:
        return CloudRefused("Stokes Cloud was asked too often; wait a minute", status=429)
    if 400 <= exc.code < 500:
        return CloudRefused(
            said or f"Stokes Cloud refused it ({exc.code})",
            status=exc.code,
            details={"reason": code} if code else None,
        )
    return CloudError(f"Stokes Cloud has a fault ({exc.code}); try again later", status=exc.code)
