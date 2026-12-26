"""HotLaunches, the Postgres side. The database narrows the rows; the answer itself is `hot_launches`, shared with the stand-in."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, cast, or_, select

from vexa_meeting_api.bots.spawn.hot_launches import hot_launches, HOT_LAUNCHES_WINDOW
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession


class SqlHotLaunches:
    """Implements `ports.hot_launches.HotLaunches`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def bot_hot_launches(
        self,
        fingerprint: str,
        *,
        content: Optional[str] = None,
        limit: int,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> list:
        oldest = datetime.now(timezone.utc).replace(tzinfo=None) - HOT_LAUNCHES_WINDOW
        since = max(since, oldest) if since is not None else oldest
        epoch = lambda t: int(t.replace(tzinfo=timezone.utc).timestamp())
        # Each launch has a session, so the sessions say which meetings were launched lately, whenever they were created. Read
        # first: the index on data finds every launch there ever was, and checking one takes reading its data.
        recent = (select(MeetingSession.meeting_id).distinct()
                  .where(MeetingSession.session_start_time >= since.replace(tzinfo=timezone.utc))
                  .cte("recent").prefix_with("MATERIALIZED"))
        data = Meeting.data
        keys = ("bot_hot", "bot_hot_ran", "bot_hot_before", "status_transition", "stop_requested", "completion_reason")
        launched = cast(data["bot_hot"]["launched"].as_string(), BigInteger)
        # by its fingerprint, or by its content under any name
        of_it = [{"bot_hot": {"fingerprint": fingerprint}}, *([{"bot_hot": {"content": content}}] if content else [])]
        stmt = (
            select(Meeting.user_id, Meeting.platform, Meeting.platform_specific_id.label("native_meeting_id"), Meeting.status,
                   *(data[k].label(k) for k in keys))
            .join(recent, recent.c.meeting_id == Meeting.id)
            .where(or_(*(data.contains(one) for one in of_it),
                       *(data.contains({"bot_hot_before": [one]}) for one in of_it)))
            .order_by(launched.desc().nulls_last()).limit(limit)
        )
        if until is not None:
            stmt = stmt.where(or_(launched <= epoch(until), data.has_key("bot_hot_before")))
        async with self._session_factory() as db:
            rows = [{"user_id": r["user_id"], "platform": r["platform"], "native_meeting_id": r["native_meeting_id"],
                     "status": r["status"], "data": {k: r[k] for k in keys}}
                    for r in (await db.execute(stmt)).mappings()]
        return hot_launches(rows, fingerprint, content=content, limit=limit, since=since, until=until)

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        # Meeting rows are the only place this is remembered: a cleanup or retention of them must keep the newest row with
        # bot_hot_used, or first move what it holds to a row of its own (bots/hot/README.md).
        # Read once, as a process takes its first rollout, through ix_meeting_data_gin. Few rows have the key: a process writes it
        # to five accounts' rows per rollout and to one an hour after that (HotBots.to_remember).
        newest_used = Meeting.data["bot_hot_used"]
        rev = cast(newest_used["rev"].as_string(), BigInteger)          # a revision goes up to 2**53 - 1
        sha256 = newest_used["sha256"].as_string()
        async with self._session_factory() as db:
            found = (await db.execute(select(rev, sha256).where(Meeting.data.has_key("bot_hot_used"))
                                      .order_by(rev.desc(), sha256.is_(None)).limit(1))).first()
            return tuple(found) if found is not None else None
