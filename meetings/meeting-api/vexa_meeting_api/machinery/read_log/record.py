"""One call that writes a read down: ``record_read(who, how, what, when)``.

A route calls it after it has decided that the caller may read, and before it answers. A row holds numbers and
one word for the way of reading; never what was read, what was searched for, anybody's name, or a credential.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Protocol

from fastapi import HTTPException, Request

from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.machinery.read_log.windows import InMemoryStreams, Streams

#: The longest a read waits for its row. After that the row counts as not written.
WRITE_TIMEOUT_S = 5.0
#: The answer of a read that may only happen with a row, on a deployment that keeps no log.
LOG_IS_OFF = {"code": "read_log_off",
              "message": "This is only shown with a row in the read log, and the log is off. Set READ_LOG_ENABLED=true."}
NOT_RECORDED = {"code": "read_log_unavailable",
                "message": "This read could not be written to the read log, so it was refused. Try again."}


@dataclass(frozen=True)
class Reader:
    """Who reads. ``credential`` is ``session``, ``key`` or ``delegation``, or None when the call came from
    inside the deployment. ``key_id`` is the number of the key's row, never the key."""

    user_id: int
    credential: Optional[str] = None
    key_id: Optional[int] = None
    on_behalf_of: Optional[int] = None      # the person a workspace's own agent answered

    @classmethod
    def of(cls, headers: Mapping[str, str]) -> "Reader":
        """The caller, from the headers the identity check wrote."""
        person = (headers.get(identity_token.DELEGATION_HEADERS["on_behalf_of"]) or "").strip()
        return cls(user_id=resolve_user_id(headers.get("x-user-id")),
                   credential=identity_token.credential_class_of(headers) or None,
                   key_id=identity_token.key_id_of(headers),
                   on_behalf_of=int(person) if person.isascii() and person.isdigit() else None)


@dataclass(frozen=True)
class How:
    """The way of reading. ``in_pieces``: many requests make one read, so they make one row. ``only_with_row``: the
    read is refused when it has no row, also with the log off or not strict."""

    action: str
    in_pieces: bool = False
    only_with_row: bool = False


@dataclass(frozen=True)
class What:
    """What was read: a meeting, or one recording of it."""

    meeting_id: Optional[int]
    recording_id: Optional[int] = None


TRANSCRIPT = How("transcript")
TRANSCRIPT_CHANGES = How("transcript", in_pieces=True)      # a caller that keeps asking what changed
SEARCH = How("search")
SHARE_LINK = How("share_link")
CHAT = How("chat")
MEETING = How("meeting")
PARTICIPANTS = How("participants")
RECORDING = How("recording", in_pieces=True)
EXPORT = How("export")
LIVE = How("live", in_pieces=True)
RAW_COPY = How("raw_copy", only_with_row=True)


class ReadRows(Protocol):
    """Where the rows are. Nothing here changes one."""

    async def add(self, rows: list) -> None:
        """Store the rows, each with the owner and the workspace its meeting has now. A row whose ``id`` is
        already stored is left out."""
        ...

    async def search(self, *, meeting_id: Optional[int] = None, person: Optional[int] = None,
                     workspace_id: Optional[str] = None, since: Optional[datetime] = None,
                     until: Optional[datetime] = None, before: Optional[tuple] = None, limit: int = 100) -> list:
        """The rows, newest first. ``before`` is the ``(read_at, id)`` to go on after."""
        ...

    async def remove_expired(self) -> int:
        """Remove the rows whose age has passed, and say how many."""
        ...


class ReadLog:
    """Writes reads down, or lets them pass when the log is off.

    A read whose row cannot be written is served, and the failure is logged and counted. With ``strict`` it is
    refused, 503."""

    def __init__(self, rows: Optional[ReadRows] = None, *, enabled: bool = False, strict: bool = False,
                 keep_days: Optional[int] = None, streams: Optional[Streams] = None,
                 timeout_s: float = WRITE_TIMEOUT_S,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.rows, self.enabled, self.strict = rows, enabled and rows is not None, strict
        self._keep = timedelta(days=keep_days) if keep_days else None
        self._streams = streams or InMemoryStreams()
        self._timeout_s, self.now = timeout_s, now

    async def record_read(self, who: Reader, how: How, what: "What | list[What]",
                          when: Optional[datetime] = None) -> None:
        """Write one row for each thing read. A read in pieces has one row, written with its first piece."""
        things = what if isinstance(what, list) else [what]
        if not self.enabled and how.only_with_row:
            raise HTTPException(status_code=409, detail=LOG_IS_OFF)
        if not self.enabled or not things:
            return
        refused = self.strict or how.only_with_row
        try:
            await asyncio.wait_for(self._write(who, how, things, when or self.now()), self._timeout_s)
        except Exception as e:  # noqa: BLE001 — whatever failed, the row is not there
            metrics.READ_LOG_FAILURES.inc(how.action)
            log_event("read_log_write_failed", audience="system", level="error", span="read_log.write",
                      user_id=who.user_id,
                      fields={"action": how.action, "error": type(e).__name__, "refused": refused,
                              "meetings": [t.meeting_id for t in things]})
            if refused:
                raise HTTPException(status_code=503, detail=NOT_RECORDED) from None

    async def _write(self, who: Reader, how: How, things: list, when: datetime) -> None:
        ids = {}
        for thing in things:
            ids[thing] = uuid.uuid4().hex
            if how.in_pieces:
                ids[thing] = await self._streams.row_of(_stream(who, how, thing, when), ids[thing])
        rows = [self._row(row_id, who, how, thing, when) for thing, row_id in ids.items() if row_id]
        if rows:
            await self.rows.add(rows)
        if how.in_pieces:
            for thing, row_id in ids.items():
                if row_id:
                    await self._streams.written(_stream(who, how, thing, when), row_id)

    def _row(self, row_id: str, who: Reader, how: How, thing: What, when: datetime) -> dict[str, Any]:
        return {"id": row_id, "read_at": when, "reader_id": who.user_id, "on_behalf_of": who.on_behalf_of,
                "credential": who.credential, "key_id": who.key_id, "action": how.action,
                "meeting_id": thing.meeting_id, "recording_id": thing.recording_id,
                "keep_until": when + self._keep if self._keep else None}


def _stream(who: Reader, how: How, thing: What, when: datetime) -> str:
    """What makes two pieces parts of one read: the same reader, credential, way, thing and day (UTC). The day, so that
    a read that never rests has a row newer than its first when that one's age has passed."""
    parts = (who.user_id, who.credential, who.key_id, who.on_behalf_of, how.action, thing.meeting_id,
             thing.recording_id, when.astimezone(timezone.utc).date())
    return ":".join("-" if p is None else str(p) for p in parts)


async def note_read(request: Request, how: How, *what: What) -> None:
    """``record_read`` for the caller of ``request``, now, in the log of the app that answers it. An app made
    without a log writes nothing, and refuses a read that may only happen with a row."""
    log: ReadLog = getattr(request.app.state, "read_log", None) or ReadLog()
    if log.enabled or how.only_with_row:
        await log.record_read(Reader.of(request.headers), how, list(dict.fromkeys(what)))
