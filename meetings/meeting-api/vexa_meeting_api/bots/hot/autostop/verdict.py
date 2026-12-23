"""The judgement on one content's launches: stopped for everyone, passed over for single accounts, or
only said to be failing on a platform."""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.hot.autostop.outcome import outcome
from vexa_meeting_api.bots.hot.autostop.thresholds import (
    ANY_FAILURES,
    MIN_LAUNCHES,
    MIN_Z,
    PER_ACCOUNT,
    SAY_AT,
    TEST_ROOM_FAILURES,
    TRY_AGAIN_AFTER,
    WORSE_BY,
)


def verdict(rows: list, control: list) -> Optional[str]:
    """Why the launches ``rows`` (newest first) stop their variant, against the default's ``control``; or
    None. Three ways, in this order: TEST_ROOM_FAILURES in a row in test rooms; ANY_FAILURES meetings in
    a row with at most PER_ACCOUNT from one account; a joined share clearly under the default's, which
    must hold with any one account's launches left out."""
    rooms = [r for r in rows if (r.get("chosen") or {}).get("reason") == "test_room"]
    row = _streak(rooms, one_per_meeting=False)
    if len(row) >= TEST_ROOM_FAILURES:
        return f"{len(row)} launches in a row did not join in a test room: {_why(row)}"
    row = _streak(rows, one_per_meeting=True)
    if sum(min(of_one, PER_ACCOUNT) for of_one in _by_account(row).values()) >= ANY_FAILURES:
        return f"{len(row)} meetings in a row were not joined: {_why(row)}"
    # rates only between launches that a coin could have put on either side
    mine = [(r["user_id"], r["platform"], ok) for r in rows
            if (r.get("chosen") or {}).get("reason") == "everyone" and (ok := outcome(r)) is not None]
    platforms = {p for _, p, _ in mine}
    a = [(u, ok) for u, _, ok in mine]
    b = [(r["user_id"], ok) for r in control if r["platform"] in platforms and (ok := outcome(r)) is not None]
    why = _worse([ok for _, ok in a], [ok for _, ok in b])
    # every launch counts the same, so an account with many weighs more: the finding must hold without any one of them
    if why and all(_worse([ok for u, ok in a if u != one], [ok for u, ok in b if u != one]) for one in {u for u, _ in a + b}):
        return why
    return None


def accounts(rows: list, now: Optional[datetime] = None) -> dict:
    """``{user_id: why}``: the accounts whose own meetings fill the row of failures alone. The variant
    is passed over for them, and for them alone, until TRY_AGAIN_AFTER their last failure."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)      # as launched_at
    own: dict = {}
    for r in rows:
        own.setdefault(r["user_id"], []).append(r)
    streaks = {user_id: _streak(of_one, one_per_meeting=True) for user_id, of_one in own.items()}
    return {user_id: f"{len(row)} of this account's meetings in a row were not joined: {_why(row)}"
            for user_id, row in streaks.items()
            if len(row) >= ANY_FAILURES and now - row[0]["launched_at"] < TRY_AGAIN_AFTER}


def failing(rows: list) -> dict:
    """``{platform: what}``: where the newest SAY_AT launches all fail. A signal and no stop."""
    out: dict = {}
    for platform in {r["platform"] for r in rows}:
        row = _streak([r for r in rows if r["platform"] == platform], one_per_meeting=True)
        if len(row) >= SAY_AT:
            out[platform] = f"{len(row)} meetings in a row were not joined, of {len(_by_account(row))} account(s): {_why(row)}"
    return out


def _streak(rows: list, one_per_meeting: bool) -> list:
    """The failures since the last join; ``rows`` newest first."""
    meetings: set = set()
    out: list = []
    for r in rows:
        ok = outcome(r)
        if ok is None:
            continue
        if ok:
            break
        meeting = (r["platform"], r["native_meeting_id"])
        if one_per_meeting and meeting in meetings:
            continue
        meetings.add(meeting)
        out.append(r)
    return out


def _worse(a: list, b: list) -> Optional[str]:
    """Whether the launches ``a`` joined clearly less often than ``b``: MIN_LAUNCHES on each side, a gap
    of WORSE_BY, and a two-proportion z of MIN_Z."""
    if len(a) < MIN_LAUNCHES or len(b) < MIN_LAUNCHES:
        return None
    pa, pb = sum(a) / len(a), sum(b) / len(b)
    pooled = (sum(a) + sum(b)) / (len(a) + len(b))
    se = math.sqrt(pooled * (1 - pooled) * (1 / len(a) + 1 / len(b)))
    if pb - pa >= WORSE_BY and se > 0 and (pb - pa) / se >= MIN_Z:
        return f"joined {pa:.0%} of {len(a)} launches against the default's {pb:.0%} of {len(b)}"
    return None


def _by_account(failures: list) -> Counter:
    """How many of the failures each account has."""
    return Counter(r["user_id"] for r in failures)


def _why(failures: list) -> str:
    """What the meetings say they ended by: most failures are a host who lets no bot in, not the bot."""
    return ", ".join(f"{n} {reason}" for reason, n in Counter(r.get("reason") or "unknown" for r in failures).most_common())
