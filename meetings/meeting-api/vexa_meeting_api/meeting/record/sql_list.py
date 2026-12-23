"""The list of meetings a person can see, over the tables."""
from __future__ import annotations

import json

from vexa_meeting_api.meeting.record.retained_context import list_fields
from vexa_meeting_api.meeting.sharing import access_list as share_access
from vexa_meeting_api.meeting.sharing.sql import owned_by
from vexa_meeting_api.outputs.transcripts.segment_time import iso_utc


class SqlMeetingList:
    """The list part of the store. Uses the session factory of the class it is mixed into."""

    async def listen_calls(self, user_id, *, member_workspaces=None, held_ids=(),
                           statuses=()) -> "list[dict]":
        """ONE narrow read per listening tick: the caller's RUNNING
        calls (``status`` in ``statuses``) on each access branch — owner, transcript viewer, member of
        the bound workspace — plus every call in ``held_ids`` (the listener's cursor) whatever its
        status or access now. Each row carries what the access rule reads and nothing else: owner,
        room mark, ``transcript_viewers @> uid``, ``workspace_id``, deletion state, status, title; no
        blob crosses the wire, no transcript is read. ``access`` is ``share_access.access_of`` on
        those facts (None: this caller may no longer read it). ``mark`` is where the call's transcript
        feed (``tc:meeting:{id}``, every segment write appends there, a draft settling included) last
        moved, or None when unknown: a reader re-reads the transcript only when it changed.

        Each branch is its own index-served select (owner: the active partial unique index; viewer:
        ix_meeting_transcript_viewers_gin; workspace: ix_meeting_workspace_*), joined by UNION ALL with
        no ORDER BY, so a tick never sorts or detoasts an account's history (#800)."""
        from sqlalchemy import Integer, String, any_, bindparam, func, literal_column, select, text, union_all
        from sqlalchemy.dialects.postgresql import ARRAY, JSONB

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        viewers_expr = Meeting.data.op("->", return_type=JSONB)(literal_column("'transcript_viewers'"))
        is_viewer = viewers_expr.op("@>")(func.to_jsonb(user_id))
        workspace_expr = Meeting.data.op("->>", return_type=String)(literal_column("'workspace_id'"))
        cols = [
            Meeting.id, Meeting.user_id, Meeting.status, Meeting.platform, Meeting.platform_specific_id,
            Meeting.data.op("->>", return_type=String)(literal_column("'title'")).label("title"),
            workspace_expr.label("workspace_id"),
            Meeting.data.op("->>", return_type=String)(
                literal_column("'{}'".format(share_access.ROOM_PRINCIPAL))).label("room"),
            Meeting.data.op("->", return_type=JSONB)(literal_column("'artifact_deletion'")).label("deletion"),
            is_viewer.label("is_viewer"),
        ]
        running = tuple(sorted(statuses or ()))
        branches = []
        if running:
            branches.append(select(*cols).where(
                Meeting.user_id == user_id, text("status NOT IN ('completed', 'failed')"),
                Meeting.status.in_(running)))
            branches.append(select(*cols).where(is_viewer, Meeting.status.in_(running)))
            if member_workspaces:
                branches.append(select(*cols).where(
                    workspace_expr.in_(sorted(member_workspaces)), Meeting.status.in_(running)))
        held = sorted({int(i) for i in (held_ids or ())})
        if held:
            branches.append(select(*cols).where(
                Meeting.id == any_(bindparam("held_ids", held, type_=ARRAY(Integer)))))
        if not branches:
            return []
        stmt = branches[0] if len(branches) == 1 else union_all(*branches)
        async with self._session_factory() as db:
            got = (await db.execute(stmt)).all()
        rows: dict = {}
        for r in got:
            if r.id in rows:
                continue
            access = None if share_access.deleted({"artifact_deletion": r.deletion}) else share_access.access_of(
                r.user_id, None, user_id, member_workspaces, room=r.room, is_viewer=bool(r.is_viewer),
                workspace_id=r.workspace_id)
            if access is None:
                # Not this caller's to read: a room's row on the owner branch or a deleted one is not
                # followed at all; a HELD one (a cursor names it, perhaps forged) answers its id alone,
                # no column of it.
                if r.id in held:
                    rows[r.id] = {"id": r.id, "access": None}
                continue
            rows[r.id] = {"id": r.id, "user_id": r.user_id, "status": r.status, "platform": r.platform,
                          "native_meeting_id": r.platform_specific_id, "title": r.title or "",
                          "workspace_id": r.workspace_id, "access": access, "mark": None}
        # The feed marks, one pipelined round trip, for the calls a reader may follow. A failed read
        # leaves the mark unknown, which only means "read the transcript" (never more access).
        follow = [i for i, row in rows.items() if row["access"] and row.get("status") in running]
        if follow and self._redis is not None:
            try:
                async with self._redis.pipeline(transaction=False) as pipe:
                    for i in follow:
                        pipe.xrevrange(f"tc:meeting:{i}", count=1)
                    tails = await pipe.execute()
                for i, tail in zip(follow, tails):
                    last = tail[0][0] if tail else ""
                    rows[i]["mark"] = last.decode() if isinstance(last, (bytes, bytearray)) else str(last)
            except Exception:  # noqa: BLE001 — unknown mark → the reader reads
                pass
        return list(rows.values())

    async def find_owned_native_meetings(self, user_id, platform, native_meeting_id):
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.status, Meeting.created_at).where(
                    owned_by(Meeting, user_id), Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(Meeting.created_at.desc(), Meeting.id.desc()))).all()
        return [{"id": r.id, "status": r.status,
                 "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]

    async def list_meetings(self, user_id, *, status=None, platform=None, limit=None, offset=None,
                            member_workspaces=None, list_view=False, meeting_id=None, slim=False,
                            metadata_filter=None, live=False, updated_after=None):
        from sqlalchemy import (Boolean, Integer, String, any_, bindparam, cast, func, literal,
                                literal_column, select)
        from sqlalchemy.dialects.postgresql import ARRAY, JSONB

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.doors.outbound.stored_text import Budget
        from vexa_meeting_api.meeting.tables.stale_requested import stale_requested
        from vexa_meeting_api.meeting.record.projection import DEFAULT_LIST_LIMIT, LIST_PIN_STATUSES, has_capture, project_list_data

        async with self._session_factory() as db:
            # ACCESS = owner OR transcript-share viewer OR member of the bound workspace. Shared meetings
            # (owned by someone else) surface in the caller's list so a share recipient can find + open them.
            #
            # #800, #1968: each access branch is its OWN index-served statement returning only
            # (id, sort keys); the ids are merged and paged HERE, then the page's rows are read with ONE
            # `id = ANY(:ids)`. Never one `UNION` under `id IN (…) ORDER BY` (that shape made every list
            # call seq-scanned and detoasted `meetings`, ~2.4 s each, and drained the pool):
            #  * viewer → ix_meeting_transcript_viewers_gin, written `data -> 'transcript_viewers'` with a
            #    LITERAL key — the index's exact expression. SQLAlchemy 2.0.54 renders `data["k"]` as the
            #    PG14 subscript `data['k']`, which no index matches; `.op("->")` never renders that way.
            #  * owner → ix_meeting_user_event_order / ix_meeting_user_created_at, with NO room predicate
            #    in SQL: `(data ->> 'room_principal') IS NULL` made the planner bitmap-scan and sort the
            #    whole account. A room row is not owned (share_access.owns), so it is dropped from rows in
            #    hand: bounded calls read `room` beside the top-N; unbounded ones check the fetched row.
            #  * workspace → ix_meeting_workspace_event_order / ix_meeting_workspace_created_at.
            viewers_expr = Meeting.data.op("->", return_type=JSONB)(literal_column("'transcript_viewers'"))
            workspace_expr = Meeting.data.op("->>", return_type=String)(literal_column("'workspace_id'"))
            room_expr = Meeting.data.op("->>", return_type=String)(
                literal_column("'{}'".format(share_access.ROOM_PRINCIPAL)))
            branches = [
                ("owner", Meeting.user_id == user_id),
                ("viewer", viewers_expr.op("@>")(func.to_jsonb(user_id))),
            ]
            if member_workspaces:
                branches.append(("workspace", workspace_expr.in_(sorted(member_workspaces))))

            if list_view:
                fetch_bound = (offset or 0) + (limit if limit is not None else DEFAULT_LIST_LIMIT) + 1
            else:
                fetch_bound = ((offset or 0) + limit) if limit else None

            # #1222: the USER-FACING list orders by (non-terminal pin, MEETING EVENT time, id), not
            # row-creation time. The expressions are verbatim the ones in ix_meeting_user_event_order /
            # ix_meeting_workspace_event_order (sessions/models.py), so each branch's top-N is an index
            # walk and the key is read from the index expression, never by detoasting `data`.
            # `meeting_event_time()` is the IMMUTABLE SQL wrapper for COALESCE(data.scheduled_at,
            # start_time, created_at) (MIGRATION-0005); the fake mirrors it via projection.list_order_key.
            # Internal enumeration (get-by-id filter, /bots/status, calendar sync) keeps created_at DESC
            # (id DESC breaks ties) — _resolve_owned_native's "newest owned row" is that order.
            _pin_sql = "status IN ({})".format(
                ", ".join(f"'{s}'" for s in sorted(LIST_PIN_STATUSES)))
            pin_col = literal_column(f"({_pin_sql})", Boolean)
            evt_col = literal_column("meeting_event_time(data, start_time, created_at)")
            branch_order = ((pin_col.desc(), evt_col.desc(), Meeting.id.desc()) if list_view
                            else (Meeting.created_at.desc(), Meeting.id.desc()))
            statuses = (frozenset(status) if isinstance(status, (list, tuple, set, frozenset))
                        else frozenset([status]) if status else frozenset())
            # A status set inside the pinned ones makes the pin a no-op predicate that lets the
            # owner/workspace branch range-scan the (key, pin) prefix of the event-order index instead
            # of visiting every row the account owns. /bots/status also asks for `needs_help`, which is
            # not pinned: that read goes through the status index, which holds the live rows only.
            pin_prefix = bool(statuses) and statuses <= LIST_PIN_STATUSES

            def _branch(name, cond, with_room):
                cols = [Meeting.id]
                cols += ([pin_col.label("pin"), evt_col.label("evt")] if list_view
                         else [Meeting.created_at])
                if with_room:
                    cols.append(room_expr.label("room"))
                s = select(*cols).where(cond)
                if status:
                    # A sequence selects a SET of statuses in SQL (`/bots/status` wants the
                    # running ones) — a caller's handful of live meetings, not their history (#803).
                    s = s.where(
                        Meeting.status.in_(tuple(status))
                        if isinstance(status, (list, tuple, set, frozenset))
                        else Meeting.status == status
                    )
                    if pin_prefix and name != "viewer":
                        s = s.where(pin_col)
                if live:
                    s = s.where(~stale_requested())
                if meeting_id is not None:
                    # Detail-by-id: `id = :mid` in EVERY branch, so it never enumerates the account
                    # (#803); the branches still decide WHETHER the caller may see it.
                    s = s.where(Meeting.id == meeting_id)
                if platform:
                    s = s.where(Meeting.platform == platform)
                if updated_after is not None:
                    s = s.where(Meeting.updated_at > updated_after.replace(tzinfo=None))
                if metadata_filter:
                    # JSONB containment on the whole `data` blob (`data @> '{"metadata": {...}}'`), the
                    # shape ix_meeting_data_gin indexes — filtered in SQL, not on a fetched page.
                    s = s.where(
                        cast(Meeting.data, JSONB).op("@>")(
                            cast(literal(json.dumps({"metadata": metadata_filter})), JSONB)
                        )
                    )
                return s.order_by(*branch_order)

            async def _collect(db, name, cond):
                """One branch's (id, key) rows: its top `fetch_bound` non-room rows, or all of them."""
                with_room = name == "owner" and fetch_bound is not None
                base = _branch(name, cond, with_room)
                if fetch_bound is None:
                    return (await db.execute(base)).all()
                out, skip = [], 0
                while True:
                    stmt_b = base.limit(fetch_bound)
                    if skip:
                        stmt_b = stmt_b.offset(skip)
                    got = (await db.execute(stmt_b)).all()
                    out += [r for r in got if not with_room or r.room is None]
                    # Short only because room rows were dropped: read on from where this batch ended,
                    # so a page is never short and has_more never wrong.
                    if len(out) >= fetch_bound or len(got) < fetch_bound:
                        return out[:fetch_bound]
                    skip += len(got)

            def _desc(v):
                # PostgreSQL `DESC` puts NULL first: under reverse=True, (True, …) outranks (False, …).
                return (True, 0) if v is None else (False, v)

            def _key(r):
                if list_view:
                    return (_desc(r.pin), _desc(r.evt), r.id)
                return (_desc(r.created_at), r.id)

            keyed: dict = {}
            not_owner_only: set = set()
            for name, cond in branches:
                for r in await _collect(db, name, cond):
                    keyed[r.id] = _key(r)
                    if name != "owner":
                        not_owner_only.add(r.id)
            ordered = sorted(keyed, key=keyed.__getitem__, reverse=True)

            async def _fetch(db, ids):
                if not ids:
                    return []
                found = (await db.execute(
                    select(Meeting).where(
                        Meeting.id == any_(bindparam("page_ids", list(ids), type_=ARRAY(Integer))))
                )).scalars().all()
                by_id = {m.id: m for m in found}
                return [by_id[i] for i in ids if i in by_id]

            if list_view:
                # #584: the paginated, slim list-view path (GET /bots, GET /meetings). A default page
                # size (an explicit `limit` still wins), one row over-fetched for `has_more`.
                effective_limit = limit if limit is not None else DEFAULT_LIST_LIMIT
                page = ordered[(offset or 0):(offset or 0) + effective_limit + 1]
                has_more = len(page) > effective_limit
                rows = await _fetch(db, page[:effective_limit])
            elif fetch_bound is not None:
                # Internal enumeration with a limit: room rows already dropped by _collect.
                rows = await _fetch(db, ordered[(offset or 0):fetch_bound])
                has_more = False
            else:
                # Unbounded internal enumeration: NO default cap, full `data`. A row reached ONLY
                # through the owner branch is dropped if it is a room's (the `owned_by()` rule, applied
                # to the row in hand), BEFORE `offset` counts it.
                rows = [m for m in await _fetch(db, ordered)
                        if m.id in not_owner_only
                        or not (isinstance(m.data, dict)
                                and m.data.get(share_access.ROOM_PRINCIPAL) is not None)]
                rows = rows[(offset or 0):]
                has_more = False

            budget = Budget.of_a_list()

            def _row(m):
                # The ONE ownership decision this row makes. `shared` (the api.v1 field) and the
                # response projection's viewer tier both read it, so a row can never claim to be the
                # caller's while being projected as a stranger's, or the reverse.
                is_owner = share_access.owns(m.user_id, m.data, user_id)
                row = {
                    "id": m.id,
                    "user_id": m.user_id,
                    "platform": m.platform,
                    "native_meeting_id": m.platform_specific_id,
                    "constructed_meeting_url": (m.data or {}).get("constructed_meeting_url")
                    if isinstance(m.data, dict) else None,
                    "status": m.status,
                    "bot_container_id": m.bot_container_id,
                    "start_time": iso_utc(m.start_time),
                    "end_time": iso_utc(m.end_time),
                    # api.v1 MeetingResponse declares these at top level; the values live in `data`
                    # (hoisted the same way as `_meeting_projection_from_row` in app.py).
                    "completion_reason": (m.data or {}).get("completion_reason") if isinstance(m.data, dict) else None,
                    "failure_stage": (m.data or {}).get("failure_stage") if isinstance(m.data, dict) else None,
                    "has_capture": has_capture(m.data, viewer_is_owner=is_owner),
                    "shared": not is_owner,   # surfaced via a share/membership, not owned by the caller
                    "created_at": iso_utc(m.created_at),
                    "updated_at": iso_utc(m.updated_at),
                    # #584: the LIST drops the heavy detail keys (speaker_events/bot_logs/recordings/… —
                    # the 4.6 MB / event-loop-wedge cause) but keeps the light metadata it renders
                    # (title/docs/flags).
                    # #803: `slim` extends the SAME projection to a non-list caller that renders none
                    # of the heavy keys either. `/bots/status` powers a running-bots badge, yet it
                    # materialized every byte of `data` — 180 MB for one production account, 144 MB of
                    # it `bot_logs` that no endpoint renders. Four concurrent polls demanded ~740 MB
                    # transiently and OOM-killed the pod. Only callers that genuinely need full `data`
                    # (the detail view, calendar sync, reconciliation) leave both flags off — and
                    # those callers project at their own response edge (app.py) or are internal.
                    #
                    # #1243 follow-up: the projection is VIEWER-AWARE. The owner keeps their own
                    # webhook config here, which is where a 0.10 client reads it back
                    # (`test_10_user_webhook_config_flow`); a share/workspace reader does not.
                    "data": project_list_data(m.data, viewer_is_owner=is_owner, budget=budget) if (list_view or slim)
                    else (m.data if isinstance(m.data, dict) else {}),
                    **(list_fields(m.data) if (list_view or slim) else {}),
                }
                return row

            result = [_row(m) for m in rows]
            return (result, has_more) if list_view else result

    async def completion_summary(self, user_id, *, since, until, platform=None) -> dict:
        """How the caller's OWN meetings of a window ended, counted in one GROUP BY. A meeting shared
        with the caller is another account's run and is not in it. The reason is read out of ``data``
        row by row, so the window is what bounds the work (ix_meeting_user_created_at)."""
        from sqlalchemy import String, func, literal_column, select

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.meeting.record.projection import completion_counts

        reason = Meeting.data.op("->>", return_type=String)(literal_column("'completion_reason'"))
        stmt = select(Meeting.status, reason, func.count()).where(
            owned_by(Meeting, user_id),
            Meeting.created_at >= since.replace(tzinfo=None),
            Meeting.created_at < until.replace(tzinfo=None),
        ).group_by(Meeting.status, reason)
        if platform:
            stmt = stmt.where(Meeting.platform == platform)
        async with self._session_factory() as db:
            return completion_counts((await db.execute(stmt)).all())
