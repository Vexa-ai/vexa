"""A person's meetings: the lists, one meeting, what is noted on it, who was there and its documents."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Callable, Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Header, Query, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import instant_param, resolve_user_id
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.record.projection import own_row
from vexa_meeting_api.meeting.record.row_selection import resolve_owned_native, selected_row
from vexa_meeting_api.machinery.infra.instants import iso
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

# A planned meeting belongs to schedule/preparation surfaces until a bot run claims it.
# Every status a bot run can be in, so list pagination can exclude plans in SQL rather than
# making clients discard rows after a page has already been cut.
NOT_PLANNED_STATUSES = tuple(sorted(BOT_RUNNING_STATUSES | {"completed", "failed"}))


def build_router(store: TranscriptStore, *, log_event: Callable[..., dict]) -> APIRouter:
    """The routes, in the order they are matched: the summary before one meeting by id."""
    router = APIRouter()

    # --- GET /meetings/completion-summary → how the caller's own meetings of a window ended, as counts.
    # Declared before GET /meetings/{meeting_id}, whose int segment would answer this path with a 422.
    @router.get("/meetings/completion-summary")
    async def get_completion_summary(
        since: Optional[str] = Query(default=None, description=(
            "ISO-8601. Meetings created at or after it. Default: 30 days before `until`.")),
        until: Optional[str] = Query(default=None, description=(
            "ISO-8601. Meetings created before it. Default: now.")),
        platform: Optional[str] = Query(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        end = instant_param(until, "until") or datetime.now(timezone.utc)
        try:
            start = instant_param(since, "since") or end - timedelta(days=30)
        except OverflowError:
            raise HTTPException(status_code=422, detail="'until' is too early to count 30 days back; give 'since'")
        counts = await store.completion_summary(user_id, since=start, until=end, platform=platform)
        log_event("meetings_completion_summarized", audience="user", span="meetings.completion_summary",
                  user_id=user_id, fields={"total": counts["total"]})
        return JSONResponse(content={"window": {"since": iso(start), "until": iso(end)}, **counts})

    # --- GET /meetings → api.v1 MeetingListResponse ---
    @router.get("/meetings")
    async def get_meetings(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
        limit: Optional[int] = Query(default=None, ge=1, le=100),
        offset: Optional[int] = Query(default=None, ge=0),
        status: Optional[str] = Query(default=None),
        platform: Optional[str] = Query(default=None),
        exclude_planned: bool = Query(default=False),
        metadata: Optional[str] = Query(
            default=None,
            description=(
                'JSON object. Returns only meetings whose caller-set metadata CONTAINS it — e.g. '
                '{"crm_deal":"acme-42"}. Containment, so extra keys on the row still match. '
                "Filtered in SQL against the data GIN index, not on the fetched page."
            ),
        ),
        updated_after: Optional[str] = Query(
            default=None,
            description="ISO-8601 instant. Returns only meetings whose `updated_at` is later.",
        ),
    ):
        user_id = resolve_user_id(x_user_id)
        changed_after = instant_param(updated_after, "updated_after")
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        status_filter = status if status is not None else (NOT_PLANNED_STATUSES if exclude_planned else None)
        metadata_filter = None
        if metadata:
            try:
                metadata_filter = json.loads(metadata)
            except Exception:
                raise HTTPException(status_code=422, detail="'metadata' must be a JSON object")
            if not isinstance(metadata_filter, dict):
                raise HTTPException(status_code=422, detail="'metadata' must be a JSON object")
        meetings, _has_more = await store.list_meetings(
            user_id, status=status_filter, platform=platform, limit=limit, offset=offset,
            member_workspaces=member_workspaces, list_view=True, metadata_filter=metadata_filter,
            **({"updated_after": changed_after} if changed_after else {}),
        )
        log_event(
            "meetings_listed",
            audience="user",
            span="meetings.list",
            user_id=user_id,
            fields={"count": len(meetings)},
        )
        return JSONResponse(content={"meetings": meetings})

    # --- GET /bots → the dashboard's primary meetings-list source (api.v1). Same DB query + shape as
    # GET /meetings, plus `has_more` for the proxy's pagination. ---
    @router.get("/bots")
    async def list_bots(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        limit: Optional[int] = Query(default=None, ge=1, le=100),
        offset: Optional[int] = Query(default=None, ge=0),
        status: Optional[str] = Query(default=None),
        platform: Optional[str] = Query(default=None),
        exclude_planned: bool = Query(default=False),
    ):
        user_id = resolve_user_id(x_user_id)
        status_filter = status if status is not None else (NOT_PLANNED_STATUSES if exclude_planned else None)
        meetings, has_more = await store.list_meetings(
            user_id, status=status_filter, platform=platform, limit=limit, offset=offset,
            list_view=True,
        )
        log_event(
            "bots_listed", audience="user", span="bots.list",
            user_id=user_id, fields={"count": len(meetings)},
        )
        return JSONResponse(content={"meetings": meetings, "has_more": has_more})

    # --- GET /bots/status → the caller's currently-running bots (api/meetings.mdx "Running bots").
    # Running == BOT_RUNNING_STATUSES, every status in which a bot runs the meeting, a bot that waits
    # for a person's help included; terminal rows are excluded. Owner-scoped via X-User-Id. ---
    @router.get("/bots/status")
    async def bots_status(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        platform: Optional[str] = Query(default=None),
    ):
        """Get the status of currently running bots under your API key."""
        user_id = resolve_user_id(x_user_id)
        # Filtered + projected IN SQL (#803). Reading the caller's whole history and filtering here
        # meant a running-bots badge materialized every meeting they ever had, with full `data` —
        # hundreds of MB for a heavy account, and an OOM under concurrent polls.
        running = await store.list_meetings(
            user_id, status=BOT_RUNNING_STATUSES, platform=platform, slim=True, live=True,
        )
        log_event(
            "bots_status", audience="user", span="bots.status",
            user_id=user_id, fields={"running": len(running)},
        )
        # `running_bots` is the sealed api.v1 field (golden BotStatusResponse.example.json) a 0.10
        # client reads for the bot-running badge; `running`/`count` are the 0.12 names. All three are
        # emitted (additive back-compat, #579 C2) — the same list under both keys.
        return JSONResponse(content={
            "running": running, "running_bots": running, "count": len(running),
        })

    # --- GET /meetings/{meeting_id} → the single meeting (api.v1; the meeting-detail page fetches it).
    # Constrained by id IN SQL under the same access union, so a non-owner still cannot read another's
    # meeting — but one row is read instead of the caller's entire history (#803). Full `data` is
    # retained: this IS the detail view.
    #
    # `x-user-workspaces` is read here for the SAME reason `GET /meetings` reads it: without it this
    # route ran the access union with its third branch missing, so a member of the meeting's bound
    # workspace got a 404 on a meeting their own LIST had just shown them — the row is in the list
    # (that route passes membership) and absent from its own detail page. Every consumer of the
    # owner-lookup seam inherited that hole: the meeting page, the live SSE, `/api/meeting/note` and
    # `/api/meeting/terms` all decide access by calling this route. ---
    @router.get("/meetings/{meeting_id}")
    async def get_meeting(
        request: Request,
        meeting_id: int,
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        from vexa_meeting_api.meeting.record.projection import project_response_data
        from vexa_meeting_api.meeting.record.retained_context import detail_fields

        user_id = resolve_user_id(x_user_id)
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        meetings = await store.list_meetings(
            user_id, meeting_id=meeting_id, member_workspaces=member_workspaces)
        meeting = next((m for m in meetings if m.get("id") == meeting_id), None)
        if meeting is None:
            return JSONResponse(status_code=404, content={"detail": "Meeting not found"})
        await read_log.note_read(request, read_log.MEETING, read_log.What(meeting_id))
        # Full `data` minus the raw ICS event snapshot: the projection happens HERE, at the
        # response edge, because the same store call feeds calendar sync — which reads the
        # snapshot and writes it back, so a strip inside the store would erase it.
        #
        # The projection is viewer-aware, and the viewer decision is READ BACK from the row rather
        # than re-derived: `list_meetings` already evaluated its access union and stamped `shared`
        # (`m.user_id != user_id`) on every row it returns. `is False` and not `not ...` on purpose —
        # an absent or unknown `shared` must fall to the STRICT view, not the permissive one.
        viewer_is_owner = meeting.get("shared") is False
        return JSONResponse(content={
            **meeting,
            "data": project_response_data(meeting.get("data"), viewer_is_owner=viewer_is_owner),
            **detail_fields(meeting.get("data")),
        })

    def _annotation_from(payload) -> tuple:
        """``(title, metadata)`` off an annotate body, or the 422 that says what to send."""
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")
        title = payload.get("title")
        if title is not None and not isinstance(title, str):
            raise HTTPException(status_code=422, detail="'title' must be a string")
        metadata = payload.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            raise HTTPException(status_code=422, detail="'metadata' must be an object")
        if title is None and metadata is None:
            raise HTTPException(
                status_code=422,
                detail="nothing to annotate: send 'title' and/or 'metadata'",
            )
        return title, metadata

    # --- POST /meetings/{meeting_id}/annotate → the SAME write, addressed by the identity a
    # meeting always has. The (platform, native) pair is not one: a Google Meet room code is
    # reused across sessions, and `_resolve_owned_native` resolves it to the caller's NEWEST row,
    # so an older meeting on a recurring link could be read but never annotated — an agent that
    # pulled a transcript had nowhere to write what it learned back.
    #
    # Three segments against the pair route's four, so on segment count alone neither shadows the
    # other — the same property `POST /meetings/{meeting_id}/share` already relies on. Owner-scoped
    # in the store (`annotate_meeting` matches user_id), so an id belonging to someone else is a
    # 404 exactly as an unowned native pair is.
    @router.post("/meetings/{meeting_id}/annotate")
    async def annotate_meeting_by_id(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        title, metadata = _annotation_from(payload)
        row = await store.annotate_meeting(user_id, meeting_id, title=title, metadata=metadata)
        return _annotate_result(row, user_id, meeting_id, title, metadata)

    def _annotate_result(row, user_id, meeting_id, title, metadata):
        """The shared tail of both annotate routes: the not-found / too-large refusals, the log
        line, and the row. One copy, so the two addressings cannot answer differently."""
        if row is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if isinstance(row, dict) and row.get("error") == "metadata_too_large":
            # 413, not 422: the request is well-formed, it is the SIZE that is refused. Nothing is
            # written — a partial store would be worse than the refusal.
            raise HTTPException(status_code=413, detail=row.get("detail", "metadata too large"))
        log_event(
            "meeting_annotated", audience="user", span="meetings.annotate",
            user_id=user_id, meeting_id=str(meeting_id),
            fields={"title": title is not None,
                    "metadata_keys": sorted(metadata.keys()) if metadata else [],
                    "status": row.get("status")},
        )
        return JSONResponse(content=own_row(row))

    # --- POST /meetings/{platform}/{native_meeting_id}/annotate → the caller's OWN description of
    # a meeting: `title` and arbitrary `metadata`. Works in ANY status, unlike the PATCH below.
    #
    # The split is by WHAT is written, not when. PATCH edits the INSTRUCTIONS for a meeting (url,
    # schedule, auto-join) and is refused once the FSM owns the row, because changing dispatch
    # parameters under a running bot fights it. Annotations are the caller's DESCRIPTION: nothing
    # in the pipeline reads them, so writing them can never re-arm, re-dispatch or re-route
    # anything — and the moments a description is most worth writing are exactly the ones the FSM
    # owns. Mid-meeting ("this is the Acme renewal call") and after it ends (the agent's own
    # summary) were both previously impossible: PATCH answered 409 for the entire useful life of
    # a meeting.
    #
    # `metadata` ALWAYS merges key-wise; an explicit null deletes exactly one key. There is
    # deliberately NO whole-object replace: every writer on an account shares one API key, so a
    # replace would let any caller destroy annotations written by another agent — or by the human
    # — that it never saw and could not have known about. Merge plus explicit nulls expresses
    # every legitimate edit while making "corrupt what you did not write" unrepresentable.
    @router.post("/meetings/{platform}/{native_meeting_id}/annotate")
    async def annotate_native_meeting(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        title, metadata = _annotation_from(payload)

        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            meeting_id = await resolve_owned_native(store, user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        row = await store.annotate_meeting(user_id, meeting_id, title=title, metadata=metadata)
        return _annotate_result(row, user_id, meeting_id, title, metadata)

    # --- GET /meetings/{platform}/{native_meeting_id}/participants → who was in this meeting, as far as
    # the 0.12 core actually KNOWS. Owner-scoped (404 on someone else's meeting — never an empty roster,
    # which would confirm the row exists across a tenant boundary).
    #
    # The honest shape matters more than the convenient one. Four sources are persisted and they
    # answer DIFFERENT questions, so every row says which one it came from:
    #   `invite`  — the calendar invitation's ATTENDEE lines (meeting.data['attendees']). Who was ASKED.
    #               Includes people who never spoke — but only when the meeting arrived via a connected
    #               calendar feed, and an invitee who no-showed still appears.
    #   `speaker` — DISTINCT transcriptions.speaker. Who was HEARD and named. A silent participant is
    #               absent by construction; so is a speaker whose platform tile never yielded a name.
    #
    #   `observed` — the participants the bot saw in the meeting (meeting.data['retained_context']).
    #               Silent people are included.
    #   `upload`  — the names a person gave with a recording they uploaded (meeting.data['participants']).
    #
    # `observed_roster` says whether that third source exists for this meeting. A bot that never got
    # in, or that died before its terminal report, leaves none, and then an EMPTY `participants` means
    # "we never recorded this": a consumer must be able to tell that from "nobody attended".
    #
    # NO identity resolution is done. A person who was both invited and heard appears once per
    # source, because matching a voice label to an invitee is a guess and the wrong guess silently
    # merges two humans. Transcript speakers are never promoted into the
    # observed roster (#861); the sources stay side by side. ---
    @router.get("/meetings/{platform}/{native_meeting_id}/participants")
    async def get_meeting_participants(
        request: Request,
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        found = await store.get_meeting_participants(user_id, platform, native_meeting_id)
        if found is None:
            log_event(
                "participants_not_found", audience="system", level="warning",
                span="meetings.participants", user_id=user_id,
                meeting_id=f"{platform}/{native_meeting_id}",
            )
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )

        await read_log.note_read(request, read_log.PARTICIPANTS, read_log.What(found["meeting_id"]))
        participants: list[dict] = []
        for entry in found.get("invited") or []:
            # An invitee given through the API is stored as its address alone.
            if isinstance(entry, str):
                entry = {"email": entry}
            if not isinstance(entry, dict):
                continue
            email = entry.get("email")
            row = {
                "name": entry.get("name") or None,
                "email": email if isinstance(email, str) and email else None,
                "source": "invite",
            }
            # PARTSTAT rides through as the invitee's own answer; absent when the feed carried none.
            partstat = entry.get("partstat")
            if isinstance(partstat, str) and partstat.strip():
                row["response_status"] = partstat.strip().lower()
            participants.append(row)
        for name in found.get("speakers") or []:
            participants.append({"name": name, "email": None, "source": "speaker"})
        observed = found.get("observed")
        for name in observed or []:
            participants.append({"name": name, "email": None, "source": "observed"})
        for name in found.get("stated") or []:
            participants.append({"name": name, "email": None, "source": "upload"})

        sources = sorted({p["source"] for p in participants})
        log_event(
            "participants_served", audience="user", span="meetings.participants",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"count": len(participants), "sources": ",".join(sources)},
        )
        return JSONResponse(content={
            "meeting_id": found["meeting_id"],
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            "participants": participants,
            "sources": sources,
            "observed_roster": "not_recorded" if observed is None else "recorded",
        })

    # --- POST /meetings/{platform}/{native_meeting_id}/docs → connect a workspace doc to a meeting.
    # Appends {workspace, path, title?, kind?} to meeting.data['docs'], deduped by path (idempotent).
    # Owner-scoped. Returns the updated docs array. Doc bodies live in the agent workspace — only the
    # ref lands here. ---
    @router.post("/meetings/{platform}/{native_meeting_id}/docs")
    async def connect_doc(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")
        path = str(payload.get("path", "")).strip()
        workspace = str(payload.get("workspace", "")).strip()
        if not path:
            raise HTTPException(status_code=422, detail="'path' is required")
        if not workspace:
            raise HTTPException(status_code=422, detail="'workspace' is required")
        doc = {"workspace": workspace, "path": path}
        for k in ("title", "kind"):
            if payload.get(k) is not None:
                doc[k] = payload[k]
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        docs = await store.connect_doc(user_id, platform, native_meeting_id, doc, meeting_id=meeting_id)
        if docs is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        log_event(
            "meeting_doc_connected", audience="user", span="meetings.docs.connect",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"path": path, "docs": len(docs)},
        )
        return JSONResponse(content={"docs": docs})

    # --- DELETE /meetings/{platform}/{native_meeting_id}/docs → disconnect a doc by path (body or
    # query ?path=). Owner-scoped, idempotent. Returns the updated docs array. ---
    @router.delete("/meetings/{platform}/{native_meeting_id}/docs")
    async def disconnect_doc(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
        path: Optional[str] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        resolved = (path or "").strip()
        if not resolved:
            try:
                payload = await request.json()
            except Exception:
                payload = None
            if isinstance(payload, dict):
                resolved = str(payload.get("path", "")).strip()
        if not resolved:
            raise HTTPException(status_code=422, detail="'path' is required")
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        docs = await store.disconnect_doc(user_id, platform, native_meeting_id, resolved, meeting_id=meeting_id)
        if docs is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        log_event(
            "meeting_doc_disconnected", audience="user", span="meetings.docs.disconnect",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"path": resolved, "docs": len(docs)},
        )
        return JSONResponse(content={"docs": docs})

    return router
