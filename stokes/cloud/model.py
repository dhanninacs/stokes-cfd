"""What the service answers, checked at the boundary: an account, an offer, a machine.

Money on the wire is a whole number of millionths of a US dollar (the contract, "Money").
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from stokes.errors import StokesError

#: States of a machine as the service reports them.
STATES = ("starting", "ready", "saving", "ending", "ended")
_IDENT = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")
MAX_TEXT = 300


class CloudError(StokesError):
    """Stokes Cloud could not do it. Never carries a token or a request."""

    code = "service.failed"

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        details: dict[str, Any] | None = None,  # Any: JSON
    ) -> None:
        super().__init__(
            message, details={**({"status": status} if status else {}), **(details or {})}
        )
        self.status = status


class CloudRefused(CloudError):
    """A limit, a missing choice, or a price that moved."""

    code = "service.refused"


class SignedOut(CloudError):
    """There is no sign-in on this computer, or the service ended it."""

    code = "service.signed_out"


class Unreachable(CloudError):
    """No answer: the service is not open yet, or this computer is offline."""

    code = "service.unreachable"


def plain(value: Any, limit: int = MAX_TEXT) -> str:  # Any: JSON
    """A text of the service's for a person to read: one line, bounded, nothing unprintable."""
    if not isinstance(value, str):
        return ""
    return "".join(ch if ch.isprintable() else " " for ch in value[: limit * 2]).strip()[:limit]


def ident(value: Any) -> str:  # Any: JSON
    """An id. It goes into an address and a file name, so it is one plain word or nothing."""
    if not isinstance(value, str) or not _IDENT.match(value):
        raise CloudError("the service's reply has an id that is not one")
    return value


def number(value: Any, *, least: float = 0.0, most: float = 1e15) -> float:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise CloudError("the service's reply has a number that is not one")
    if not least <= value <= most:
        raise CloudError("the service's reply has a number out of range")
    return float(value)


def dollars(value: Any, *, least: float = 0.0) -> float:  # Any: JSON
    """US$ from the wire's millionths."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise CloudError("the service's reply has an amount that is not a whole number")
    return number(value, least=least * 1e6) / 1e6


def record(value: Any) -> dict[str, Any]:  # Any: JSON
    if not isinstance(value, dict):
        raise CloudError("the service's reply is not what was asked for")
    return value


def code(value: Any) -> str:  # Any: JSON
    """A word a program can act on, beside a sentence for a person; "" when there is none."""
    return value if isinstance(value, str) and _IDENT.match(value) else ""


def records(value: Any, most: int = 200) -> list[dict[str, Any]]:  # Any: JSON
    if not isinstance(value, list):
        raise CloudError("the service's reply is not what was asked for")
    return [record(row) for row in value[:most]]


@dataclass(frozen=True)
class Account:
    """What the app may know about the account. ``label`` is masked by the service."""

    label: str
    balance: float
    reserved: float
    #: Spent in the last 24 hours, with everything that is held now: what the limit is for.
    spent_today: float
    daily_limit: float
    #: Why nothing may be started now, in the service's words; "" when something may.
    held: str
    held_code: str = ""

    @classmethod
    def read(cls, reply: Any) -> Account:  # Any: JSON
        row = record(reply)
        return cls(
            label=plain(row.get("label"), 80),
            # Below zero after a refund of credit that was already spent.
            balance=dollars(row.get("balance"), least=-1e6),
            reserved=dollars(row.get("reserved")),
            spent_today=dollars(row.get("spent_today")),
            daily_limit=dollars(row.get("daily_limit")),
            held=plain(row.get("held")),
            held_code=code(row.get("held_code")),
        )

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "label": self.label,
            "balance": self.balance,
            "reserved": self.reserved,
            "spent_today": self.spent_today,
            "daily_limit": self.daily_limit,
            "held": self.held,
            "held_code": self.held_code,
        }


@dataclass(frozen=True)
class Offer:
    """One kind of machine in one country. ``price`` is US$ an hour; ``minimum`` is the least that
    one machine costs however short it was there. There is no other charge."""

    id: str
    card: str
    memory: float
    price: float
    country: str
    available: bool
    minimum: float = 0.0
    #: How many days the service keeps the results after the machine has ended; 0 for not at all.
    keep_days: float = 0.0

    @classmethod
    def read(cls, reply: Any) -> Offer:  # Any: JSON
        row = record(reply)
        return cls(
            id=ident(row.get("id")),
            card=plain(row.get("card"), 60),
            memory=number(row.get("memory")),
            price=dollars(row.get("price")),
            country=plain(row.get("country"), 60),
            available=row.get("available") is True,
            minimum=dollars(row.get("minimum", 0)),
            keep_days=number(row.get("keep_days", 0), most=3650),
        )

    def to_json(self) -> dict[str, Any]:  # Any: JSON
        return {
            "offer": self.id,
            "card": self.card,
            "memory": self.memory,
            # Rounded up: it comes back as the most the user agrees to pay.
            "price": math.ceil(round(self.price * 1e4, 6)) / 1e4,
            "country": self.country,
            "available": self.available,
            "minimum": math.ceil(round(self.minimum * 1e4, 6)) / 1e4,
            "keep_days": self.keep_days,
        }


@dataclass(frozen=True)
class Machine:
    """A machine the service keeps for this account, as it says it is now."""

    id: str
    state: str
    card: str
    country: str
    price: float
    cost: float
    reserved: float
    #: Seconds until the service ends it whatever it does.
    left: float
    #: Who runs the computer; known once it has started.
    supplier: str
    reason: str
    address: str
    port: int
    #: Why it ended or was refused, as a word of the contract's.
    reason_code: str = ""
    #: Until when its results can be fetched from the account site (Unix time); 0 when they cannot.
    kept_until: float = 0.0

    @property
    def open(self) -> bool:
        return self.state != "ended"

    @classmethod
    def read(cls, reply: Any) -> Machine:  # Any: JSON
        row = record(reply)
        state = row.get("state")
        if state not in STATES:
            raise CloudError("the service's reply has a machine in no known state")
        place = row.get("address")
        return cls(
            id=ident(row.get("id")),
            state=state,
            card=plain(row.get("card"), 60),
            country=plain(row.get("country"), 60),
            price=dollars(row.get("price")),
            cost=dollars(row.get("cost")),
            reserved=dollars(row.get("reserved")),
            left=number(row.get("left"), most=1e7),
            supplier=plain(row.get("supplier"), 80),
            reason=plain(row.get("reason")),
            address=place if isinstance(place, str) else "",
            port=int(number(row.get("port", 22), least=1, most=65535)),
            reason_code=code(row.get("reason_code")),
            kept_until=number(row.get("kept_until", 0), most=1e11),
        )
