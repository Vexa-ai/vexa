"""The transcript routes: read by id or by link, search, import, and who may follow a meeting live."""
from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Header, Query, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import json_body, member_workspaces_of, resolve_user_id
from vexa_meeting_api.doors.inbound.regime import shared_meeting_readable
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status
from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore
from vexa_meeting_api.outputs.transcripts.read import TranscriptReads, cursor_of, since_arg

# The search text is bound as a parameter (never interpolated), so this is a resource bound, not an
# injection one: `websearch_to_tsquery` + `ts_headline` over an unbounded string is CPU an
# unauthenticated-shaped request should not be able to ask for.
SEARCH_QUERY_MAX_CHARS = 512

#: The largest id a meeting can have: the column is a 32-bit integer.
MAX_MEETING_ID = 2**31 - 1


def _transcript_read(cursor) -> read_log.How:
    """A caller that asks what changed follows one transcript: one read, however often it asks. A cursor too old
    to answer sends the whole transcript, which is a read of its own."""
    return read_log.TRANSCRIPT if cursor is None or cursor.since is None else read_log.TRANSCRIPT_CHANGES


def build_router(store: TranscriptStore, redis: RedisBus, reads: TranscriptReads, *, log_event: Callable[..., dict]) -> APIRouter:
    """The routes, in the order they are matched: by-id and search before the pair."""
    router = APIRouter()

    # --- GET /transcripts/by-id/{meeting_id} → api.v1 TranscriptionResponse for an EXACT row (P0).
    # Registered BEFORE /transcripts/{platform}/{native_meeting_id} so `by-id` is not swallowed as a
    # platform. Owner-scoped: the row must belong to the caller (X-User-Id) or 404 — so it can neither
    # leak another tenant's transcript NOR (unlike the native path, which resolves to the NEWEST row)
    # hydrate the wrong one of a user's several rows on the same meeting link. The terminal fetches the
    # EXACT row it is displaying by its id. ---
    @router.get("/transcripts/by-id/{meeting_id}")
    async def get_transcript_by_id(
        meeting_id: int,
        request: Request,
        include_gaps: bool = Query(False, description=(
            "Add a top-level `gaps` list: stretches of captured audio that were never transcribed, "
            "with their place on the meeting's clock. Off by default, so the document is unchanged.")),
        since: Optional[str] = Query(default=None, description=(
            "ISO-8601 instant. Returns only the segments that changed at or after it, and adds "
            "`next_since`, `retracted_segment_ids` and `resynced`.")),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        member_workspaces = member_workspaces_of(x_user_workspaces)
        cursor = cursor_of(since)
        doc = await store.get_transcript_by_id(user_id, meeting_id, member_workspaces, **since_arg(cursor))
        if doc is None:
            rows = await reads.visible_rows(user_id, member_workspaces, meeting_id=meeting_id)
            reads.raise_if_erased(rows[0] if rows else None)
            log_event(
                "transcript_not_found", audience="system", level="warning",
                span="transcripts.get_by_id", user_id=user_id, meeting_id=str(meeting_id),
            )
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        shared_meeting_readable(request, doc)
        if include_gaps:
            await reads.attach_gaps(doc)
        await reads.stamp_cursor(doc, cursor)
        await read_log.note_read(request, _transcript_read(cursor), read_log.What(meeting_id))
        log_event(
            "transcript_served", audience="user", span="transcripts.get_by_id",
            user_id=user_id, meeting_id=str(meeting_id),
            fields={"segments": len(doc.get("segments", []))},
        )
        return JSONResponse(content=doc)

    # --- GET /transcripts/search?q= → ranked, snippeted hits across the caller's OWN transcripts.
    # Registered BEFORE /transcripts/{platform}/{native_meeting_id} so `search` is not swallowed
    # as a platform — the same ordering `by-id` above depends on.
    #
    # This answers what metadata cannot: not "meetings I tagged X" but "meetings where someone
    # SAID X". Owner-scoped only, deliberately narrower than GET /meetings (which also surfaces
    # share-recipient and workspace rows) — a search that over-returns is a disclosure, so it
    # fails closed until widening it has had its own review.
    @router.get("/transcripts/search")
    async def search_transcripts(
        request: Request,
        q: str = Query(..., min_length=1, max_length=SEARCH_QUERY_MAX_CHARS, description=(
            "Search text. Supports \"quoted phrases\", `or`, and `-excluded` terms "
            "(websearch syntax). Malformed input never errors."
        )),
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0),
        platform: Optional[str] = Query(None, description="Restrict to one platform."),
        native_meeting_id: Optional[str] = Query(
            None, description="Restrict to one ROOM — every session held on that link."),
        meeting_id: Optional[int] = Query(
            None, description=(
                "Restrict to one exact meeting ROW (the `meeting_db_id` every hit carries). "
                "Wins over native_meeting_id, which names a room and not a meeting."
            )),
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        if not (q or "").strip():
            raise HTTPException(status_code=422, detail="'q' must not be blank")
        hits = await store.search_transcripts(
            user_id, q, limit=limit, offset=offset,
            platform=platform, native_meeting_id=native_meeting_id,
            meeting_db_id=meeting_id,
        )
        # A hit shows words of its meeting, so each meeting found was read. The query is not written down.
        await read_log.note_read(request, read_log.SEARCH, *(read_log.What(h.get("meeting_db_id")) for h in hits))
        log_event(
            "transcripts_searched", audience="user", span="transcripts.search",
            user_id=user_id,
            fields={"query_chars": len(q), "hits": len(hits), "platform": platform},
        )
        return JSONResponse(content={"query": q, "hits": hits, "count": len(hits)})

    # --- GET /transcripts/{platform}/{native_meeting_id} → api.v1 TranscriptionResponse ---
    @router.get("/transcripts/{platform}/{native_meeting_id}")
    async def get_transcript(
        platform: str,
        native_meeting_id: str,
        request: Request,
        include_gaps: bool = Query(False, description=(
            "Add a top-level `gaps` list: stretches of captured audio that were never transcribed, "
            "with their place on the meeting's clock. Off by default, so the document is unchanged.")),
        since: Optional[str] = Query(default=None, description=(
            "ISO-8601 instant. Returns only the segments that changed at or after it, and adds "
            "`next_since`, `retracted_segment_ids` and `resynced`.")),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        cursor = cursor_of(since)
        doc = await reads.room_transcript(user_id, platform, native_meeting_id, x_user_workspaces,
                                     "transcripts.get", cursor)
        shared_meeting_readable(request, doc)
        if include_gaps:
            await reads.attach_gaps(doc)
        await reads.stamp_cursor(doc, cursor)
        await read_log.note_read(request, _transcript_read(cursor), read_log.What(doc.get("id")))
        # USER-facing: this user read their transcript.
        log_event(
            "transcript_served",
            audience="user",
            span="transcripts.get",
            user_id=user_id,
            meeting_id=f"{platform}/{native_meeting_id}",
            fields={"segments": len(doc.get("segments", []))},
        )
        return JSONResponse(content=doc)

    # --- POST /meetings/{meeting_id}/transcript-import → complete a meeting FROM A TRANSCRIPT.
    #
    # The product feature is "import a transcript": a meeting that already happened somewhere we did
    # not record — a Zoom export, a TSC recording, minutes from a call nobody sent a bot to — becomes
    # a first-class Vexa meeting. Everything downstream then treats it as one: the canvas, the by-id
    # transcript read, search, the post-meeting flows.
    #
    # It is ALSO the honest capture double. The rehearsal rig used to build this row by hand —
    # `docker exec … psql` INSERTing `transcriptions` and UPDATEing `meetings` with the DB password
    # it read out of another container — because meeting-api owned the two things the double needed
    # and exposed neither: a way to put words on a row, and a way to say WHEN the meeting was (a bot
    # run stamps start/end from `now()`, so a call that happened last Tuesday was inexpressible).
    # That shell-out is the audit's V4/N5 — a second writer on a table this service owns, building
    # SQL by string-interpolating speaker names, and it produced rows the product never makes
    # (`scheduled`, NULL start/end) which read as "UPCOMING" over a finished meeting. One route
    # closes the feature gap and the ownership hole at once, which is why `source` is declared
    # rather than inferred: a reader can always tell a double from a real import.
    #
    # ROW ID, not the (platform, native) pair — the same lesson the by-id share mint above records:
    # the pair is not an identity, and the rows most likely to be imported into are exactly the ones
    # no pair addresses. Three segments against the pair routes' four, so neither can shadow the
    # other; registered before them anyway, matching the `by-id` precedent.
    #
    # Owner-scoped, and refused (409) while a bot is in flight on the row — the FSM is never fought.
    @router.post("/meetings/{meeting_id}/transcript-import")
    async def import_transcript(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        from vexa_meeting_api.outputs.transcripts.import_ import (SOURCES, normalize_segments, occurrence_window,
                                        session_uid_for)

        user_id = resolve_user_id(x_user_id)
        payload = await json_body(request)
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")

        source = str(payload.get("source") or "import").strip()
        if source not in SOURCES:
            raise HTTPException(
                status_code=422,
                detail=f"'source' must be one of {sorted(SOURCES)} — say where the transcript came from",
            )
        session_uid = session_uid_for(source, meeting_id)
        segments, reason = normalize_segments(payload.get("segments"), session_uid)
        if reason:
            raise HTTPException(status_code=422, detail=reason)
        started_at, ended_at, reason = occurrence_window(
            segments, payload.get("started_at"), payload.get("ended_at"),
        )
        if reason:
            raise HTTPException(status_code=422, detail=reason)

        result = await store.complete_transcript_import(
            user_id, meeting_id, segments=segments, started_at=started_at, ended_at=ended_at,
            source=source, session_uid=session_uid,
        )
        if result is None:
            log_event(
                "transcript_import_failed", audience="system", level="warning",
                span="meetings.transcript.import", user_id=user_id, meeting_id=str(meeting_id),
                fields={"source": source, "reason": "no such meeting for this owner"},
            )
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        if result.get("error") == "conflict":
            raise HTTPException(
                status_code=409,
                detail=(f"Meeting {meeting_id} is {result.get('status')} — a bot is in flight on it. "
                        "A live meeting is completed by its bot, not by an import."),
            )
        if result.get("error") == "speaker_erased":
            raise HTTPException(
                status_code=409,
                detail=(f"One person's words were taken out of the transcript of meeting {meeting_id}; an import "
                        "could bring them back. Import into a new meeting."),
            )

        if result.get("imported"):
            # What a real completion emits, emitted here for the same reason: the terminal learns a
            # meeting's status from the `u:{user}:meetings` frame the gateway `/ws` forwards
            # (surfaces/gatewayWS.ts), and its live view of a meeting ends on the `session_end`
            # marker the collector appends to `tc:meeting:{id}` (ingest._transcript_stream). Both are
            # best-effort, like every other publish on this path — the durable row is the truth.
            #
            # What is deliberately NOT emitted: the segments themselves, into the live stream. They
            # went through it during a real call because the call was happening. Replaying an
            # already-finished transcript as live frames would be a fake liveness, and the canvas
            # reads a completed meeting from `GET /transcripts/by-id/{id}` anyway.
            await publish_user_meeting_status(
                redis, user_id=user_id, meeting_id=result.get("meeting_id"),
                native_id=result.get("native_meeting_id"), status="completed",
                when=result.get("end_time"), log_event=log_event,
            )
            if redis is not None:
                try:
                    await redis.xadd(f"tc:meeting:{result['meeting_id']}",
                                     {"type": "session_end", "session_uid": session_uid})
                except Exception as e:  # noqa: BLE001 — best-effort marker; never fail the import
                    log_event("transcript_import_marker_failed", audience="system", level="warning",
                              span="meetings.transcript.import", user_id=user_id,
                              meeting_id=str(meeting_id), fields={"error": str(e)})

        log_event(
            "transcript_imported", audience="user", span="meetings.transcript.import",
            user_id=user_id, meeting_id=str(meeting_id),
            fields={"source": source, "segments": result.get("segments_imported"),
                    "imported": bool(result.get("imported")),
                    "start_time": result.get("start_time"), "end_time": result.get("end_time")},
        )
        return JSONResponse(content=result)

    # --- POST /ws/authorize-subscribe → the gateway /ws authorizer hop ---
    @router.post("/ws/authorize-subscribe")
    async def ws_authorize_subscribe(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        # Lane A: the gateway-injected set of shared workspaces the caller is a member of — authorizes a
        # subscribe to any meeting BOUND to one of them (not just meetings they own). Comma-separated ids.
        member_workspaces = member_workspaces_of(x_user_workspaces)
        payload = await json_body(request)
        meetings = payload.get("meetings") if isinstance(payload, dict) else None
        if not isinstance(meetings, list) or not meetings:
            raise HTTPException(status_code=422, detail="'meetings' must be a non-empty list")

        authorized: list[dict[str, Any]] = []
        errors: list[str] = []
        for idx, ref in enumerate(meetings):
            if not isinstance(ref, dict):
                errors.append(f"meetings[{idx}] must be an object")
                continue
            platform_value = str(ref.get("platform", "")).strip()
            native_id = str(ref.get("native_meeting_id", "")).strip()
            # URL-constructibility is advisory only — the DB ownership check below is the actual
            # authorization boundary (parent ws_authorize_subscribe). Bound the id length.
            if not native_id or len(native_id) > 255:
                errors.append(
                    f"meetings[{idx}] invalid native_meeting_id for platform '{platform_value}'"
                )
                continue
            # Named by its id: that meeting or none. An id that cannot be read never falls back to the link.
            wanted = ref.get("meeting_id")
            if "meeting_id" in ref and not (type(wanted) is int and 0 < wanted <= MAX_MEETING_ID):
                errors.append(f"meetings[{idx}] invalid meeting_id")
                continue
            meeting_id = await store.authorize_subscribe(
                user_id, platform_value, native_id, member_workspaces, meeting_id=wanted)
            if meeting_id is None:
                errors.append(f"meetings[{idx}] not authorized or not found for user")
                continue
            authorized.append({
                "platform": platform_value,
                "native_id": native_id,
                "user_id": str(user_id),
                "meeting_id": str(meeting_id),
            })
        # The gateway asks again while a subscription is open; that is still one read.
        await read_log.note_read(request, read_log.LIVE, *(read_log.What(int(a["meeting_id"])) for a in authorized))

        log_event(
            "ws_subscribe_authorized",
            audience="system",
            span="ws.authorize_subscribe",
            user_id=user_id,
            fields={"authorized": len(authorized), "errors": len(errors)},
        )
        return JSONResponse(content={"authorized": authorized, "errors": errors, "user_id": user_id})

    return router
