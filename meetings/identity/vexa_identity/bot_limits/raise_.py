"""An operator's temporary raise of one account's concurrent-bot cap.

The account's own cap stays ``users.max_concurrent_bots``. A raise is kept in ``users.data["bot_limits"]["raise"]``
as ``{max, until, set_by, reason, set_at}`` and is written only by the admin-credential routes
``PUT``/``DELETE /admin/users/{id}/bot-limits/raise``. While ``now < until`` the cap in force is the larger of the
two; after ``until`` the raise is ignored, so it ends by itself. A raise only raises: it never lowers a cap, and it
never lifts a blocked account (own cap 0) or the instance admin account. A raise taken back early stays as
``users.data["bot_limits"]["last_raise"]``, with ``{cleared_at, cleared_by, clear_reason}``, and lifts nothing.
``set_by`` and ``cleared_by`` are what the caller says: the admin credential is one key, so no name is proven.
It changes nothing for a pay-as-you-go
account while the bot limit switch (VEXA_BOT_LIMITS) is off, since then no cap is answered for it
(``limits.bot_cap``). No schema change.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

KEY = "bot_limits"
RAISE_KEY = "raise"
LAST_KEY = "last_raise"
_INT4_MAX = 2147483647

#: Bounds on what an operator may grant, so a slip of the keyboard is refused: not a plan, not a limit.
RAISE_MAX_BOTS = 500
RAISE_MAX_DAYS = 90


def _layer(value: Any) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _until(value: Any) -> Optional[datetime]:
    """An ISO time WITH a time zone, as UTC; anything else is None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def live_raise(data: Any, now: Optional[datetime] = None) -> Optional[dict]:
    """The account's raise if it can be read and has not ended, else None."""
    held = _layer(_layer(data).get(KEY)).get(RAISE_KEY)
    if not isinstance(held, dict):
        return None
    top, until = held.get("max"), _until(held.get("until"))
    if isinstance(top, bool) or not isinstance(top, int) or not 0 < top <= _INT4_MAX or until is None:
        return None
    now = now or datetime.now(timezone.utc)
    if not now < until:
        return None
    # The write bounds hold at read time too: a raise stored past them some other way (a hand edit, an
    # older writer) lifts at most RAISE_MAX_BOTS and ends at most RAISE_MAX_DAYS from now.
    if until > now + timedelta(days=RAISE_MAX_DAYS):
        return None
    return {**held, "max": min(top, RAISE_MAX_BOTS)}


def effective_cap(own: Optional[int], data: Any, now: Optional[datetime] = None) -> int:
    """The cap in force now: the account's own, or a live raise above it. A blocked account (0) stays 0."""
    own_cap = int(own or 0)
    if own_cap <= 0:
        return 0
    held = live_raise(data, now)
    return max(own_cap, held["max"]) if held is not None else own_cap


class RaiseRequest(BaseModel):
    """``PUT /admin/users/{id}/bot-limits/raise``. Everything is required: what, until when, who, why."""

    max_concurrent_bots: int = Field(ge=1, le=RAISE_MAX_BOTS, strict=True)
    until: str
    set_by: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=500)

    model_config = {"extra": "forbid", "str_strip_whitespace": True}

    @field_validator("until")
    @classmethod
    def _bounded(cls, value: str) -> str:
        until, now = _until(value), datetime.now(timezone.utc)
        if until is None:
            raise ValueError("until must be an ISO time with a time zone, such as 2026-12-31T18:00:00Z")
        if until <= now:
            raise ValueError("until is already past")
        if until > now + timedelta(days=RAISE_MAX_DAYS):
            raise ValueError(f"until may be at most {RAISE_MAX_DAYS} days ahead")
        return until.isoformat().replace("+00:00", "Z")


class ClearRequest(BaseModel):
    """``DELETE /admin/users/{id}/bot-limits/raise``, whose body may be left out: who ends the raise, and why."""

    set_by: Optional[str] = Field(default=None, min_length=1, max_length=200)
    reason: Optional[str] = Field(default=None, min_length=1, max_length=500)

    model_config = {"extra": "forbid", "str_strip_whitespace": True}


def _stamp(now: Optional[datetime]) -> str:
    return (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")


def with_raise(data: Any, asked: RaiseRequest, now: Optional[datetime] = None) -> dict:
    """``users.data`` with this raise in place of any other; every other key is kept."""
    held = {"max": asked.max_concurrent_bots, "until": asked.until, "set_by": asked.set_by,
            "reason": asked.reason, "set_at": _stamp(now)}
    return {**_layer(data), KEY: {**_layer(_layer(data).get(KEY)), RAISE_KEY: held}}


def without_raise(data: Any, asked: Optional[ClearRequest] = None, now: Optional[datetime] = None) -> dict:
    """``users.data`` with no raise, and the one it held as the last raise; every other key is kept."""
    asked = asked or ClearRequest()
    out = _layer(data)
    limits = _layer(out.get(KEY))
    held = _layer(limits.pop(RAISE_KEY, None))
    if held:
        limits[LAST_KEY] = {**held, "cleared_at": _stamp(now), "cleared_by": asked.set_by,
                            "clear_reason": asked.reason}
    if limits:
        out[KEY] = limits
    else:
        out.pop(KEY, None)
    return out
