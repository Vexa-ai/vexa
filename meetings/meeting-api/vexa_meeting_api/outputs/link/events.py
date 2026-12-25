"""What one link read answers: the person's calls changing state, each new line said in a call
of theirs that is running, and the end of their access to a call they followed.

"Theirs" is every call they may read: owned, shared with them, or bound to a workspace of
theirs. That is the rule finished transcripts are read by, so live and finished answer alike.
The first read, with no cursor, starts each running call's transcript at its end.
"""
from __future__ import annotations

import asyncio
import json
import time
import weakref
from typing import Any, Callable, Optional

from fastapi import HTTPException, Request

from vexa_meeting_api.doors.inbound.regime import shared_meeting_readable
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.sharing.access_list import OWNER
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.outputs.link.cursor import (
    ACCESS_MARKS,
    RECENT_FINALS,
    Following,
    line_key,
    words_hash,
)
from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

#: The longest one read may block; under the gateway's 30 s forward.
LINK_WAIT_MAX_S = 25
#: How often a waiting read looks again.
LINK_POLL_S = 2.0
#: The statuses a call is running in: its transcript is followed and it is marked listened to.
RUNNING = tuple(sorted(BOT_RUNNING_STATUSES))
#: The most events one answer carries; the rest come in the next.
MAX_EVENTS = 200
#: How many reads' database work runs at once in this process. A replica's pool is 5 + 10
#: connections, so link reads leave it at least 9.
LINK_DB_CONCURRENCY = 6

_ACCESS_OF_MARK = {mark: access for access, mark in ACCESS_MARKS.items()}
_gates: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


async def read_events(
    request: Request,
    store: TranscriptStore,
    *,
    cursor: str,
    timeout_sec: int,
    user_id: int,
    member_workspaces: "set[str]",
    log_event: Callable[..., Any],
) -> str:
    """The answer body: a first line `cursor <c>`, then one JSON event per line. Waits up to
    `timeout_sec` for the first event. Logs `link_events`."""
    read = _LinkRead(request, store, Following.from_cursor(cursor), user_id=user_id,
                     member_workspaces=member_workspaces, log_event=log_event)
    deadline = time.monotonic() + timeout_sec
    while True:
        await read.look()
        if read.events or time.monotonic() >= deadline:
            break
        await asyncio.sleep(min(LINK_POLL_S, max(0.0, deadline - time.monotonic())))
    await read.mark_owned_calls_listened()
    read.log()
    return read.body()


class _LinkRead:
    """One read: what the caller follows, the events found so far, and the calls running now."""

    def __init__(self, request: Request, store: TranscriptStore, following: Following, *,
                 user_id: int, member_workspaces: "set[str]", log_event: Callable[..., Any]) -> None:
        self.request, self.store, self.following = request, store, following
        self.user_id, self.member_workspaces = user_id, member_workspaces
        self.log_event = log_event
        self.events: "list[dict]" = []
        self.live: "list[tuple[dict, str]]" = []
        self.read_noted: "set[str]" = set()

    async def look(self) -> None:
        """One look at the person's calls: access lost first, then each call, newest first, its
        status before its new lines."""
        rows = await self._calls_now()
        by_id = {str(row.get("id")): row for row in rows}
        self._end_access_lost(by_id)
        self.live = []
        for row in sorted(rows, key=lambda r: int(r.get("id") or 0), reverse=True):
            access = self._admitted(row)
            if access and self._report_status(row, access):
                await self._read_new_lines(row, access)
        self.following.first = False
        self.following.forget_ended(running=RUNNING, listed=set(by_id),
                                    reported={str(e["meeting"]["id"]) for e in self.events})

    async def _calls_now(self) -> "list[dict]":
        """One narrow read: the person's running calls and the calls the cursor holds, whatever
        their state. Never the transcript or the `data` blob."""
        async with _db_gate():
            return await self.store.listen_calls(
                self.user_id, member_workspaces=self.member_workspaces,
                held_ids=[int(mid) for mid in self.following.held_ids()], statuses=RUNNING)

    def _admitted(self, row: dict) -> Optional[str]:
        """How the person reads this call (`owner`, `viewer`, `workspace`), or `None`. In a turn
        other people read, only a call bound to a workspace inside that turn's ceiling."""
        access = row.get("access")
        if access and bool(getattr(self.request.state, "shared_turn", False)):
            try:
                shared_meeting_readable(self.request, {"data": {"workspace_id": row.get("workspace_id")}})
            except HTTPException:
                return None
        return access

    def _end_access_lost(self, by_id: "dict[str, dict]") -> None:
        """One `access_ended` event for each followed call the person can no longer read, which
        is then dropped."""
        for mid in self.following.held_ids():
            row = by_id.get(mid)
            if row is None or not self._admitted(row):
                self._end(mid)

    def _end(self, mid: str, owner_id: Any = None) -> None:
        self.events.append(_ended(mid))
        self._log_shared_end(mid, "revoked", owner_id)
        self.following.drop(mid)

    def _report_status(self, row: dict, access: str) -> bool:
        """Whether the call is running. A `status` event when its state differs from the one last
        seen. A call that ended before this link started is skipped."""
        mid, status = str(row.get("id")), str(row.get("status") or "")
        seen, running = self.following.seen, status in RUNNING
        if mid not in seen and not running:
            return False
        if seen.get(mid) != status:
            self.events.append(_status_event(row, access, status, seen.get(mid)))
            seen[mid] = status
        if not running:
            self._log_shared_end(mid, "ended", row.get("user_id"))
            self.following.read_to.pop(mid, None)
        return running

    async def _read_new_lines(self, row: dict, access: str) -> None:
        """A `transcript` event per finished line not yet sent, up to `MAX_EVENTS` in the answer. A
        call whose feed did not move since the cursor is not read at all. A call gone between
        the two reads ends like a revoked one."""
        mid, read_to = str(row.get("id")), self.following.read_to
        mark = read_to.get(mid) if isinstance(read_to.get(mid), dict) else None
        if (not self.following.first and mark is not None and row.get("mark") is not None
                and mark.get("c") == row["mark"]):
            await self._note_read(mid)
            self.live.append((row, access))
            return
        async with _db_gate():
            doc = await self.store.get_transcript_by_id(self.user_id, int(row["id"]), self.member_workspaces)
        if doc is None:
            self._end(mid, row.get("user_id"))
            return
        await self._note_read(mid)
        self.live.append((row, access))
        finals = _finals(doc.get("segments") or [])
        if mark is None:
            mark = self._start_following(row, access, finals)
        lines, upto, known = _unsent_lines(finals, mark, MAX_EVENTS - len(self.events))
        self.events += [_transcript_event(row, access, i, finals[i]) for i in lines]
        read_to[mid] = _mark_after(finals, upto, known, access)
        if upto == len(finals) and row.get("mark") is not None:
            read_to[mid]["c"] = row["mark"]       # everything up to this mark is sent

    async def _note_read(self, mid: str) -> None:
        """Write the followed call to the read log, once in this answer."""
        if mid not in self.read_noted:
            async with _db_gate():
                await read_log.note_read(self.request, read_log.LIVE, read_log.What(int(mid)))
            self.read_noted.add(mid)

    def _start_following(self, row: dict, access: str, finals: list) -> dict:
        """The mark a call is followed from: its end on a link's first read (and for a cursor with
        no usable mark), its first line when it starts while the link runs. Logs `listen_shared`
        for a call that is not the person's own."""
        mid = str(row.get("id"))
        skip = finals if (self.following.first or mid in self.following.read_to) else []
        if access != OWNER:
            self.log_event("listen_shared", audience="system", span="link.events", user_id=self.user_id,
                           meeting_id=mid, fields={"access": access, "owner_id": row.get("user_id")})
        return {"n": len(skip),
                "h": {line_key(x): words_hash(x.get("text") or "") for x in skip[-RECENT_FINALS:]}}

    async def mark_owned_calls_listened(self) -> None:
        """Stamp each running call the person owns as listened to (`listener_state`, `listener_ts`,
        `listener_mode: link`). Never a call shared with them. A failed stamp does not fail the read."""
        now_ms = int(time.time() * 1000)
        for row, access in self.live:
            if access != OWNER:
                continue
            try:
                async with _db_gate():
                    await self.store.annotate_meeting(self.user_id, int(row["id"]), metadata={
                        "listener_state": "listening", "listener_ts": now_ms, "listener_mode": "link"})
            except Exception:  # noqa: BLE001 — the events are answered whether or not the stamp lands
                pass

    def body(self) -> str:
        """`cursor <c>` and the events, one per line."""
        lines = [f"cursor {self.following.to_cursor()}"]
        lines += [json.dumps(e, ensure_ascii=False) for e in self.events]
        return "\n".join(lines) + "\n"

    def log(self) -> None:
        """Log `link_events` with how many events, live calls and shared calls the read answered."""
        self.log_event("link_events", audience="user", span="link.events", user_id=self.user_id,
                       fields={"events": len(self.events), "live": len(self.live),
                               "shared": sum(1 for _, a in self.live if a != OWNER)})

    def _log_shared_end(self, mid: str, reason: str, owner_id: Any = None) -> None:
        """Log `listen_shared_end` for a followed call that was shared with the person."""
        mark = self.following.read_to.get(mid)
        if not str(mid).isdigit():
            return
        if isinstance(mark, dict) and mark.get("a") in ("v", "w"):
            self.log_event("listen_shared_end", audience="system", span="link.events",
                           user_id=self.user_id, meeting_id=mid,
                           fields={"reason": reason, "access": _ACCESS_OF_MARK[mark["a"]],
                                   "owner_id": owner_id})


def _unsent_lines(finals: list, mark: dict, room: int) -> "tuple[list[int], int, dict]":
    """The indexes of the finished lines to send (at most `room`), how far the transcript is now
    read, and the hash of the words of every line known.

    A line is known by its segment id and its words, so a line reworded after it went out is
    sent again under the same id. Only the lines the cursor remembers are compared."""
    sent_to, known = int(mark.get("n") or 0), dict(mark.get("h") or {})
    window = max(0, min(RECENT_FINALS, int(mark.get("w", RECENT_FINALS))))
    lines: "list[int]" = []
    for i in range(max(0, sent_to - window), len(finals)):
        key, words = line_key(finals[i]), words_hash(finals[i].get("text") or "")
        if known.get(key) == words:
            continue
        if len(lines) >= room:
            return lines, i, known
        known[key] = words
        if str(finals[i].get("text") or "").strip():
            lines.append(i)
    return lines, len(finals), known


def _mark_after(finals: list, upto: int, known: dict, access: str) -> dict:
    """The cursor's mark for a call read up to `upto`. It vouches for the newest finished lines,
    contiguous back from there, whose words are known: a cursor that had to shrink knows fewer.
    They are in transcript order, so a cursor that shrinks further keeps the newest."""
    recent = [line_key(x) for x in finals[max(0, upto - RECENT_FINALS):upto]]
    width = 0
    for key in reversed(recent):
        if key not in known:
            break
        width += 1
    mark = {"n": upto, "h": {k: known[k] for k in recent[len(recent) - width:]}, "a": ACCESS_MARKS[access]}
    if width < RECENT_FINALS:
        mark["w"] = width
    return mark


def _finals(segments: list) -> list:
    """A call's finished lines, in order. A draft is not yet what was said: it is reworded as
    it settles, and sending it would deliver first drafts instead of the words."""
    return [s for s in segments if s.get("completed") is not False]


def _meeting(row: dict, access: Optional[str] = None) -> dict:
    """What a listener learns of a call: `id`, `platform`, `native_id`, `title`, `access`.
    Nothing else of the owner's."""
    return {"id": row.get("id"), "platform": row.get("platform"),
            "native_id": row.get("native_meeting_id"), "title": row.get("title") or "",
            "access": access}


def _status_event(row: dict, access: str, status: str, previous: Optional[str]) -> dict:
    return {"type": "system", "event": "status", "meeting": _meeting(row, access),
            "status": status, "previous": previous}


def _transcript_event(row: dict, access: str, index: int, segment: dict) -> dict:
    """`index` counts finished lines."""
    return {"type": "transcript", "meeting": _meeting(row, access), "index": index,
            "segment_id": segment.get("segment_id"), "start": segment.get("start"),
            "absolute_start_time": segment.get("absolute_start_time"),
            "speaker": segment.get("speaker"), "text": segment.get("text")}


def _ended(mid: str) -> dict:
    """The call's id and nothing else, the same for a call revoked, deleted, never theirs or never
    there, so a forged cursor learns nothing."""
    return {"type": "system", "event": "access_ended", "meeting": {"id": int(mid) if mid.isdigit() else mid}}


def _db_gate() -> asyncio.Semaphore:
    """This event loop's limit on database work (a semaphore binds to its loop)."""
    loop = asyncio.get_running_loop()
    gate = _gates.get(loop)
    if gate is None:
        gate = _gates[loop] = asyncio.Semaphore(LINK_DB_CONCURRENCY)
    return gate
