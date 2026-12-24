"""The refusals of a custom service that ask the person to reconnect, beside those every caller shares (`../door/refusals.py`)."""
from __future__ import annotations

from ..door import refusals

RECONNECT = frozenset({
    "Required permissions were not granted; reconnect",
    "Authorization expired; reconnect",
})


def refusal_reason(sentence: str) -> str:
    """The reason for a 409 refusal raised with ``sentence`` (a fixed sentence of this folder or of the shared list)."""
    return "reconnect_required" if sentence in RECONNECT else refusals.refusal_reason(sentence)
