"""Which source a bot uses: a browser, or an official one, where the platform itself hands over the sound.

``source`` in ``POST /bots`` is optional. Absent or ``browser`` is the browser bot. The name of an official source is
refused before a row is written when this deployment does not have it or it is not one of the meeting's platform:
nothing else is tried in its place. Any other value is ignored, as an unknown field of that request always was.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Protocol

logger = logging.getLogger(__name__)

BROWSER = "browser"

#: The official sources a request may name, each with its platform. A source is added here by its own change.
OFFICIAL_SOURCES: Mapping[str, str] = {
    "jitsi_bridge": "jitsi",
}


def offered(grants: Optional[Mapping[str, Any]]) -> dict[str, str]:
    """The sources this deployment can prepare: those it was given a ``SourceGrants`` for."""
    return {kind: of for kind, of in OFFICIAL_SOURCES.items() if kind in (grants or {})}


class SourceRefused(ValueError):
    """The request names a source that cannot be used for this meeting (422)."""


def read_source(value: Any, platform: str, sources: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The official source a request names, or None for the browser bot."""
    if value is None or value == BROWSER:
        return None
    if not isinstance(value, str) or value not in OFFICIAL_SOURCES:
        logger.info("source: a value that names no official source is ignored")   # never the value itself
        return None
    sources = OFFICIAL_SOURCES if sources is None else sources
    fitting = sorted(kind for kind, of in sources.items() if of == platform)
    if value not in fitting:
        raise SourceRefused(f"this source is not available for {platform}; available: {', '.join([BROWSER, *fitting])}")
    return value


@dataclass(frozen=True)
class SourceAsk:
    """The one meeting a source is asked to prepare."""

    kind: str
    meeting_id: int
    user_id: int
    session_uid: str
    platform: str
    native_meeting_id: str
    meeting_url: Optional[str] = None
    passcode: Optional[str] = None
    bot_name: Optional[str] = None


@dataclass(frozen=True)
class SourceGrant:
    """What the bot needs to reach the source, for this meeting only, and what the source wants back at its end.

    ``grant`` goes into the bot's launch document and nowhere else. ``keep`` lies on the meeting's row, so it
    holds no secret.
    """

    grant: Mapping[str, Any] = field(repr=False)
    keep: Mapping[str, Any] = field(default_factory=dict)


class SourceGrantFailed(RuntimeError):
    """The source cannot be used for this meeting now (502). ``code`` is a fixed word; anything else is not
    repeated."""

    def __init__(self, code: str = "source_not_ready"):
        self.code = code if re.fullmatch(r"[a-z][a-z0-9_]{2,63}", code or "") else "source_not_ready"
        super().__init__(f"the source could not be prepared for this meeting: {self.code}")


class SourceGrants(Protocol):
    """One official source, as the service prepares it. A grant must end by itself after some hours: ``forget``
    is asked once and not again when it fails."""

    async def make(self, ask: SourceAsk) -> SourceGrant: ...

    async def forget(self, keep: Mapping[str, Any]) -> None: ...
