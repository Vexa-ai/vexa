"""The rows in Postgres. Identity's schema step makes the table and the triggers that keep it."""
from __future__ import annotations

from sqlalchemy import text

_COLUMNS = ("id", "read_at", "reader_id", "on_behalf_of", "credential", "key_id", "action", "meeting_id",
            "recording_id", "owner_id", "workspace_id", "keep_until")
_OWNERS = text("SELECT id, user_id, data ->> 'workspace_id' FROM meetings WHERE id = ANY(:ids)")
# It names no conflict target and returns nothing, so the right to add rows is the only one it needs.
_ADD = text(f"INSERT INTO read_log ({', '.join(_COLUMNS)}) VALUES ({', '.join(':' + c for c in _COLUMNS)}) "
            "ON CONFLICT DO NOTHING")
#: How many rows one statement of the expiry removes.
EXPIRY_BATCH = 5000
_REMOVE = text("DELETE FROM read_log WHERE id IN "
               f"(SELECT id FROM read_log WHERE keep_until <= now() ORDER BY keep_until LIMIT {EXPIRY_BATCH})")


class SqlReadRows:
    """``session_factory`` is the service's own login: it finds a meeting's owner, searches and expires.
    ``add_with`` is the login that adds rows, which may be one that can do nothing else."""

    def __init__(self, session_factory, *, add_with=None) -> None:
        self._sessions, self._adding = session_factory, add_with or session_factory

    async def add(self, rows: list) -> None:
        ids = sorted({r["meeting_id"] for r in rows if r["meeting_id"] is not None})
        async with self._sessions() as db:
            owners = {mid: (owner, workspace)
                      for mid, owner, workspace in (await db.execute(_OWNERS, {"ids": ids})).all()}
        full = []
        for row in rows:
            owner, workspace = owners.get(row["meeting_id"], (None, None))
            full.append({**row, "owner_id": owner, "workspace_id": workspace})
        async with self._adding() as db:
            await db.execute(_ADD, full)
            await db.commit()

    async def search(self, *, meeting_id=None, person=None, workspace_id=None, since=None, until=None,
                     before=None, limit=100) -> list:
        read_before, id_before = before or (None, None)
        wanted = (("meeting_id = :meeting_id", "meeting_id", meeting_id),
                  ("(reader_id = :person OR on_behalf_of = :person)", "person", person),
                  ("workspace_id = :workspace_id", "workspace_id", workspace_id),
                  ("read_at >= :since", "since", since),
                  ("read_at < :until", "until", until),
                  ("(read_at, id) < (:read_before, :id_before)", "read_before", read_before))
        conditions = [sql for sql, _, value in wanted if value is not None]
        values = {name: value for _, name, value in wanted if value is not None}
        if before:
            values["id_before"] = id_before
        where = f"WHERE {' AND '.join(conditions)} " if conditions else ""
        async with self._sessions() as db:
            found = await db.execute(text(f"SELECT {', '.join(_COLUMNS)} FROM read_log {where}"
                                          "ORDER BY read_at DESC, id DESC LIMIT :limit"), {**values, "limit": limit})
            return [dict(row) for row in found.mappings()]

    async def remove_expired(self) -> int:
        removed = 0
        while True:
            async with self._sessions() as db:
                done = (await db.execute(_REMOVE)).rowcount
                await db.commit()
            removed += done
            if done < EXPIRY_BATCH:
                return removed
