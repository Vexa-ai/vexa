"""The link cursor: what the caller hands back so the next read continues where this one ended.
It holds, per call, the state last seen and how far its transcript was sent.

The cursor is unsigned on purpose (no key to keep), so nothing in it is trusted: every id is
checked again by the access rule on each read.
"""
from __future__ import annotations

import base64
import json
import re
import zlib
from dataclasses import dataclass, field
from typing import Any, Optional

from vexa_meeting_api.meeting.sharing.access_list import OWNER, VIEWER, WORKSPACE

#: How many of a call's newest finished lines the cursor remembers, to send a reworded one again.
RECENT_FINALS = 24
#: The longest cursor handed out; the query cap is 4 KB.
CURSOR_BUDGET = 3800
#: The most calls a cursor may hold. The rest of a forged cursor is dropped, not answered. A person
#: with more running calls than this has the extra ones read from their first line again each time.
MAX_HELD = 32
#: Access as the cursor spells it.
ACCESS_MARKS = {OWNER: "o", VIEWER: "v", WORKSPACE: "w"}
#: A call's id as the cursor holds it: ASCII digits only, as long as a meeting id can be (a Postgres
#: integer has at most ten digits).
_PLAIN_ID = re.compile(r"[0-9]{1,10}")


@dataclass
class Following:
    """The calls one link is following.

    `seen` is `{meeting_id: status}`. `read_to` is, per running call, `{"n": lines sent,
    "h": {line key: hash of its words}, "w": lines remembered, "a": access mark,
    "c": the feed mark everything is sent up to}`."""

    seen: dict = field(default_factory=dict)
    read_to: dict = field(default_factory=dict)
    first: bool = True

    @classmethod
    def from_cursor(cls, cursor: str) -> "Following":
        """The state a cursor carries, keeping only plain ids and at most `MAX_HELD` of them, and only the
        marks of the shape this module writes: a call whose mark is not one keeps its id with no mark, so it
        is followed from its end, as on a first read. An empty or unreadable cursor is a first read."""
        held = decode_cursor(cursor)
        if held is None:
            return cls()
        read_to = held.get("m") if isinstance(held.get("m"), dict) else {}
        seen = held.get("s") if isinstance(held.get("s"), dict) else {}
        ids = sorted({k for k in set(seen) | set(read_to) if _PLAIN_ID.fullmatch(str(k))}, key=int)[:MAX_HELD]
        return cls(seen={k: v for k, v in seen.items() if k in ids},
                   read_to={k: (v if _well_formed(v) else None) for k, v in read_to.items() if k in ids},
                   first=False)

    def held_ids(self) -> "list[str]":
        """Every call the cursor holds."""
        return sorted(set(self.seen) | set(self.read_to))

    def drop(self, meeting_id: str) -> None:
        """Stop following one call."""
        self.seen.pop(meeting_id, None)
        self.read_to.pop(meeting_id, None)

    def forget_ended(self, *, running: "tuple[str, ...]", listed: "set[str]", reported: "set[str]") -> None:
        """Forget each call that ended and was reported, so the cursor stays small: a call is kept
        while its status is one of `running` and the store still lists it, or while this answer
        reports it."""
        self.seen = {k: v for k, v in self.seen.items()
                     if k in reported or (v in running and k in listed)}
        self.read_to = {k: v for k, v in self.read_to.items() if self.seen.get(k) in running}

    def to_cursor(self) -> str:
        """The cursor for the next read, within `CURSOR_BUDGET`."""
        return fit_cursor({"m": self.read_to, "s": self.seen})


def _well_formed(mark: Any) -> bool:
    """A mark as `Following.read_to` describes it: whole numbers for `n` and `w`, and `h` a map of
    strings."""
    if not isinstance(mark, dict):
        return False
    if any(key in mark and not (type(mark[key]) is int and mark[key] >= 0) for key in ("n", "w")):
        return False
    known = mark.get("h", {})
    return isinstance(known, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in known.items())


def fit_cursor(state: dict, budget: int = None) -> str:
    """The cursor for ``state``, no longer than ``budget``: while it is too long, every call remembers
    fewer of its recent lines (its ``h``, newest kept, and its window ``w``), down to none. A shorter
    window only narrows how far back a late-finished or re-worded line is still sent."""
    budget = CURSOR_BUDGET if budget is None else budget
    out = encode_cursor(state)
    marks = [m for m in (state.get("m") or {}).values() if isinstance(m, dict)]
    while len(out) > budget:
        widest = max((int(m.get("w", RECENT_FINALS)) for m in marks), default=0)
        if widest <= 0:
            break
        keep = widest // 2
        for m in marks:
            if int(m.get("w", RECENT_FINALS)) > keep:
                items = list((m.get("h") or {}).items())
                m["h"] = dict(items[-keep:]) if keep else {}
                m["w"] = keep
        out = encode_cursor(state)
    return out


def encode_cursor(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> Optional[dict]:
    if not cursor:
        return None
    try:
        state = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return state if isinstance(state, dict) else None
    except ValueError:
        return None


def words_hash(value: Any) -> str:
    return format(zlib.crc32(str(value).encode()), "08x")


def line_key(seg: dict) -> str:
    return words_hash(seg.get("segment_id") or seg.get("start"))
