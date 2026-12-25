"""The link to a call: a secret that only this deployment can make, for one room.

The secret is an HMAC over the room and a link number, keyed from the LiveKit API secret. The number is in the
room's notice, so nothing is stored elsewhere: a new link is the next number, which ends the one before, and every
link ends with its room.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any

from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig

FIRST_LINK = 1
_SECRET_BYTES = 24


def derived_key(cfg: LiveKitConfig, use: str) -> bytes:
    """A key for one use. It never equals the API secret and does not reveal it."""
    return hmac.new(cfg.api_secret.encode("utf-8"), f"vexa call {use} v1".encode("ascii"), hashlib.sha256).digest()


def link_number(notice: dict) -> int:
    """Which link of the room holds now."""
    number = notice.get("link")
    return number if isinstance(number, int) and not isinstance(number, bool) and number > 0 else FIRST_LINK


def invite_secret(cfg: LiveKitConfig, room: str, number: int) -> str:
    """The secret the link carries after its `#`, which a browser never sends to a server by itself."""
    mac = hmac.new(derived_key(cfg, "link"), f"{room}\n{number}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac[:_SECRET_BYTES]).decode("ascii")


def invite_holds(cfg: LiveKitConfig, room: str, notice: dict, given: Any) -> bool:
    """Whether `given` is the secret of the room's present link."""
    if not isinstance(given, str) or not given.isascii():
        return False
    return hmac.compare_digest(invite_secret(cfg, room, link_number(notice)), given)
