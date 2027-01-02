"""GPU cards a run can be estimated on, from NVIDIA's data sheets. Headless, stdlib only."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    """A GPU the host image is built for. ``bandwidth`` in bytes/s, ``memory`` in bytes."""

    name: str
    bandwidth: float
    memory: float
    capability: str


def _card(name: str, gigabytes_a_second: float, gigabytes: float, capability: str) -> Card:
    return Card(name, gigabytes_a_second * 1e9, gigabytes * 1e9, capability)


#: NVIDIA's data-sheet figures. Only cards the GPU programs are built for on a host: another
#: card would be paid for and then refuse to run. Longest names first, so "RTX 6000 Ada" is not
#: read as "RTX 6000" nor "L40S" as "L40".
CARDS: tuple[Card, ...] = (
    _card("RTX 6000 Ada", 960, 48, "8.9"),
    _card("RTX A6000", 768, 48, "8.6"),
    _card("H100 SXM", 3350, 80, "9.0"),
    _card("H100 PCIe", 2000, 80, "9.0"),
    _card("A100 SXM", 2039, 80, "8.0"),
    _card("A100 PCIe", 1935, 80, "8.0"),
    _card("RTX 4090", 1008, 24, "8.9"),
    _card("RTX 3090", 936, 24, "8.6"),
    _card("L40S", 864, 48, "8.9"),
    _card("L40", 864, 48, "8.9"),
    _card("A40", 696, 48, "8.6"),
    _card("L4", 300, 24, "8.9"),
)

#: How suppliers spell the cards above, once punctuation is gone.
_SPELLINGS: dict[str, str] = {
    "RTX6000ADA": "RTX 6000 Ada",
    "RTX6000ADAGENERATION": "RTX 6000 Ada",
    "RTXA6000": "RTX A6000",
    "H100SXM": "H100 SXM",
    "H100SXM5": "H100 SXM",
    "H10080GSXM5": "H100 SXM",
    "H100PCIE": "H100 PCIe",
    "H10080GPCIE": "H100 PCIe",
    "A100SXM4": "A100 SXM",
    "A10080GSXM4": "A100 SXM",
    "A100PCIE": "A100 PCIe",
    "A10080GPCIE": "A100 PCIe",
    "RTX4090": "RTX 4090",
    "RTX3090": "RTX 3090",
    "L40S": "L40S",
    "L40": "L40",
    "A40": "A40",
    "L4": "L4",
}


def card_named(name: str) -> Card | None:
    """The card a supplier's name means, or None for one the image is not built for."""
    plain = "".join(ch for ch in name.upper() if ch.isalnum())
    known = _SPELLINGS.get(plain)
    return next((card for card in CARDS if card.name == known), None)
