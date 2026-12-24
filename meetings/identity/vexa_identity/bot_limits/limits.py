"""An account's bot limits as identity states them to meetings: the ``bot_limits`` object.

meeting-api reads ``bot_limits`` from ``/internal/users/{id}/bot-context`` on every spawn path. This
module is the one place that builds it. Identity only states values; meetings decides what they mean
and enforces them (the ceiling, the peak, bookings and the queue are all computed there).

WHAT IT CARRIES (version 1):

* ``max_concurrent_bots``: the account's cap as it is today (``users.max_concurrent_bots``, or 0 for
  the instance admin account). The same number the bot-context's ``max_concurrent`` carries.
* ``admission``: the deployment's admission settings. ``mode`` is always stated (``off`` when nothing
  is set), so meetings can tell "admission is off" from "an identity too old to say". Every other key
  is present only when the deployment set it; an absent key means meetings uses its built-in default.

ADMISSION SETTINGS come only from the deployment's environment, ``VEXA_BOT_ADMISSION_<FIELD>``. They
decide what every account may run, so they change with a deployment, never through a runtime write;
there is no settings door for them and nothing stored in the database is read. Unset is off, and
setting ``VEXA_BOT_ADMISSION_MODE=off`` switches admission off in one step.

* ``mode``: ``off`` (default; meetings keeps the fixed per-account cap exactly as before),
  ``shadow`` (meetings computes the admission decision and logs it, but enforces the fixed cap), or
  ``on`` (meetings enforces the admission decision instead of the fixed cap).
* ``floor``: the smallest ceiling any account has for bots started now. Unset: the account's own
  ``max_concurrent_bots``, so no account ever starts with less than it has today.
* ``peak_factor``: the ceiling grows to this multiple of the account's peak concurrent bots over
  ``peak_window_days``. The ceiling is ``max(floor, ceil(peak_factor * peak))``.
* ``peak_window_days``: how far back the peak is read.
* ``booking_min_lead_s``: a booked bot whose booking was created at least this long before its start
  is not counted against the ceiling.
* ``max_booked_per_slot``: booked bots of one account that may start in one slot.
* ``bookings_per_hour``: booked bots one account may create per hour.
* ``queue``: ``on`` makes a start over the ceiling wait in a queue with an entry time instead of
  being refused; ``off`` (default) refuses it as before.

An unknown ``mode`` refuses the boot (``boot_problems``). Any other value that does not clean is left out and
logged once per process as ``bot_admission_env_unreadable``.
"""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from vexa_identity import logs as obs
from vexa_identity.bot_limits import raise_
from vexa_identity.declared_settings import settings
from vexa_identity.signin import admin_account

#: The bot-context field.
KEY = "bot_limits"
VERSION = 1

MODES = ("off", "shadow", "on")
SWITCHES = ("off", "on")

#: field -> (kind, lowest, highest). Bounds stop a slip of the keyboard, not a business choice.
_NUMBERS: Dict[str, Tuple[str, Decimal, Decimal]] = {
    "floor": ("int", Decimal(1), Decimal(10000)),
    "peak_factor": ("decimal", Decimal("1"), Decimal("100")),
    "peak_window_days": ("int", Decimal(1), Decimal(365)),
    "booking_min_lead_s": ("int", Decimal(0), Decimal(86400)),
    "max_booked_per_slot": ("int", Decimal(1), Decimal(10000)),
    "bookings_per_hour": ("int", Decimal(1), Decimal(100000)),
}

SETTING_FIELDS: Tuple[str, ...] = ("mode", "queue", *_NUMBERS)


def _number(field: str, raw: str) -> str:
    kind, low, high = _NUMBERS[field]
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite() or not low <= value <= high or (
            kind == "int" and value != value.to_integral_value()):
        shape = "a whole number" if kind == "int" else "a number"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"{field} must be {shape} from {low} to {high}")
    return str(int(value)) if kind == "int" else format(value.normalize(), "f")


def clean_setting(update: dict) -> dict:
    """Clean admission fields given as strings. An empty value is an unset field."""
    cleaned: dict = {}
    for field, raw in update.items():
        value = raw.strip().lower() if isinstance(raw, str) else raw
        if value in (None, ""):
            cleaned[field] = ""
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"{field} must be a string")
        value = str(value)
        if field == "mode":
            if value not in MODES:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"mode must be one of {list(MODES)}")
            cleaned[field] = value
        elif field == "queue":
            if value not in SWITCHES:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"queue must be one of {list(SWITCHES)}")
            cleaned[field] = value
        else:
            cleaned[field] = _number(field, value)
    return cleaned


ENV_PREFIX = "VEXA_BOT_ADMISSION_"


def env_half() -> Tuple[Dict[str, str], List[str]]:
    """The deployment's admission settings from the environment, cleaned, and what did not clean."""
    valid: Dict[str, str] = {}
    problems: List[str] = []
    for field in SETTING_FIELDS:
        raw = os.environ.get(ENV_PREFIX + field.upper(), "").strip()
        if not raw:
            continue
        try:
            valid[field] = clean_setting({field: raw})[field]
        except HTTPException as bad:
            problems.append(f"{ENV_PREFIX}{field.upper()}: {bad.detail}")
    return valid, problems


def boot_problems() -> List[str]:
    """An admission mode that is none of ``MODES``, for the check before the service serves. Never quotes it."""
    mode = os.environ.get(ENV_PREFIX + "MODE", "").strip().lower()
    return [] if not mode or mode in MODES else [f"{ENV_PREFIX}MODE must be one of {', '.join(MODES)}"]


_logged_problems: set = set()


def _admission() -> dict:
    """The admission half, from the environment only: ``mode`` always, every other key when set."""
    stored, problems = env_half()
    for problem in problems:
        if problem not in _logged_problems:
            _logged_problems.add(problem)
            obs.log_event("bot_admission_env_unreadable", audience="system", level="warning",
                          fields={"problem": problem})
    out: Dict[str, Any] = {"mode": stored.get("mode") or "off"}
    if stored.get("queue"):
        out["queue"] = stored["queue"]
    for field, (kind, _, _) in _NUMBERS.items():
        if stored.get(field):
            out[field] = int(stored[field]) if kind == "int" else float(stored[field])
    return out


def cap_of(user) -> int:
    """The account's cap as it is today. The instance admin account launches no bot.

    It does not follow VEXA_BOT_LIMITS: bot-limits.v1 states this as an integer, and meetings reads
    it only while admission is shadow or on, as the floor of the ceiling it computes, and only when the
    caller passed a cap. The cap a start is counted against is bot-context's ``max_concurrent``, which
    follows the switch (`bot_cap`): a pay-as-you-go account with the switch off passes no cap, so
    admission counts none for it either."""
    data = user.data if isinstance(user.data, dict) else {}
    if admin_account.is_admin_account(user.email, data):
        return admin_account.MAX_CONCURRENT_BOTS
    return int(user.max_concurrent_bots or 0)


def resolve(user) -> dict:
    """The ``bot_limits`` object (bot-limits.v1) for one account."""
    return {"version": VERSION, "max_concurrent_bots": cap_of(user), "admission": _admission()}


#: The one subscription tier the bot limit switch can lift: pay-as-you-go, billed per bot-hour.
UNCAPPED_TIER = "bot_service"


def bot_limits_off() -> bool:
    """The bot limit switch (VEXA_BOT_LIMITS, config.v1): "off", in any letter case, lifts the cap of
    pay-as-you-go accounts. Any other value, or unset, enforces every account's cap."""
    return not settings.boolean("VEXA_BOT_LIMITS", True)


def is_pay_as_you_go(data: Any) -> bool:
    """Whether the account's subscription tier is pay-as-you-go (``data["subscription_tier"]``)."""
    return isinstance(data, dict) and data.get("subscription_tier") == UNCAPPED_TIER


def bot_cap(cap: Optional[int], *, is_account: bool = False, data: Any = None) -> Optional[int]:
    """The cap to answer. The admin account's 0 always, and a cap of 0 or below always (no bots: a
    guard, not a limit), whatever the switch says. A pay-as-you-go account answers None (no cap)
    while the switch is off. Every other answer is the user's cap or an operator's live raise above
    it (raise_.py)."""
    if is_account:
        return admin_account.MAX_CONCURRENT_BOTS
    if cap is not None and cap <= 0:
        return 0
    if bot_limits_off() and is_pay_as_you_go(data):
        return None
    return raise_.effective_cap(cap, data)
