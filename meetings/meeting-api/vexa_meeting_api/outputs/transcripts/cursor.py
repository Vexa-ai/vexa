"""``?since=`` on the transcript reads: only what changed at or after an instant.

A reader that polls a live transcript downloads the whole of it every time; with ``since`` it gets the
segments that changed. The filter is on when a segment last CHANGED, not on its position: a draft is
rewritten in place as its confirmation, so a cursor by position would leave the reader the draft.

A segment's change time is ``updated_at`` in the live Redis hash and ``created_at`` in Postgres, which
the upsert sets again on every flush. A segment moves to Postgres after its last live write, so the
time never goes back. In doubt a segment is sent again: a reader stores by ``segment_id``, so a repeat
costs nothing and a gap would go unseen.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

# ``next_since`` is this far before the read began, so a write that overlaps the read, or a clock a
# little behind this one, is sent again on the next poll instead of being missed.
LAG_SEC = 5.0

# How long a withdrawn segment id is remembered. A cursor older than this gets the whole transcript.
RETRACTED_TTL_SEC = 3600


def retracted_key(meeting_id) -> str:
    """The Redis hash of withdrawn segments: ``{segment_id: when}``."""
    return f"meeting:{meeting_id}:retracted"


def parse_instant(raw) -> Optional[datetime]:
    """An ISO-8601 instant as an aware UTC datetime (one without an offset is UTC), or None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    # A "+" in a query string that was not percent-encoded arrives as a space.
    text = raw.strip().replace(" ", "+") if "T" in raw else raw.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
        return (parsed.astimezone(timezone.utc) if parsed.tzinfo
                else parsed.replace(tzinfo=timezone.utc))
    except (ValueError, OverflowError):
        return None


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def changed_since(stamp, since: Optional[datetime]) -> bool:
    """Whether a change time is at or after ``since``; one that is missing or unreadable counts as so."""
    at = parse_instant(stamp)
    return since is None or at is None or at >= since


@dataclass(frozen=True)
class Cursor:
    """One incremental read. ``since`` is None when the whole transcript has to be sent."""
    since: Optional[datetime]
    next_since: datetime

    @classmethod
    def of(cls, asked: datetime, now: Optional[datetime] = None) -> "Cursor":
        now = now or datetime.now(timezone.utc)
        # The margin keeps a cursor from outliving the withdrawals it would have to report.
        oldest = now - timedelta(seconds=RETRACTED_TTL_SEC - 60)
        return cls(since=asked if asked >= oldest else None,
                   next_since=now - timedelta(seconds=LAG_SEC))

    def stamp(self, doc: dict, retracted: "dict[str, str]") -> None:
        """Add the cursor's own fields to a transcript document."""
        present = {s.get("segment_id") for s in doc.get("segments", [])}
        doc["next_since"] = iso(self.next_since)
        doc["resynced"] = self.since is None
        doc["retracted_segment_ids"] = [] if self.since is None else sorted(
            sid for sid, at in retracted.items() if sid not in present and changed_since(at, self.since))


def changed_after(live: dict, withdrawn: dict, segment_ids: list, moment: datetime) -> set:
    """The ids whose finished form entered the live rows, or that were withdrawn, after ``moment``."""
    def later(stamp) -> bool:
        try:
            return datetime.fromisoformat(stamp) > moment
        except (TypeError, ValueError):
            return False

    return {i for i in segment_ids
            if later(withdrawn.get(i)) or (live.get(i, {}).get("completed") and later(live[i].get("updated_at")))}
