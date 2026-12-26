"""A seat: what a person who joined a call holds to prove, later, that they are that participant.

It opens nothing in LiveKit. It lets its holder change their own choice about transcription, and come back after a
reload as the same participant when they also hold the call's link.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Any, Optional

from vexa_meeting_api.meeting.calls.invite import derived_key
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig

#: `u:` for a signed-in person, `g:` and a random value for a guest.
IDENTITY_RE = re.compile(r"^[ug]:[0-9a-f]{16}$")


def account_identity(cfg: LiveKitConfig, room: str, user_id: int) -> str:
    """An account's identity in one room: always the same there, another in every other room. Everyone in a call sees
    everyone's identity, and this one does not tell them which account it is."""
    raw = hmac.new(derived_key(cfg, "person"), f"{room}\n{int(user_id)}".encode("ascii"), hashlib.sha256)
    return f"u:{raw.hexdigest()[:16]}"


def seat_for(cfg: LiveKitConfig, room: str, identity: str) -> str:
    return f"{identity}.{_mac(cfg, room, identity)}"


def seated_identity(cfg: LiveKitConfig, room: str, seat: Any) -> Optional[str]:
    """The participant this seat is for in this room, or None for anything this deployment did not sign."""
    if not isinstance(seat, str) or not seat.isascii():
        return None
    identity, _, mac = seat.rpartition(".")
    if not IDENTITY_RE.match(identity) or not hmac.compare_digest(_mac(cfg, room, identity), mac):
        return None
    return identity


def _mac(cfg: LiveKitConfig, room: str, identity: str) -> str:
    raw = hmac.new(derived_key(cfg, "seat"), f"{room}\n{identity}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
