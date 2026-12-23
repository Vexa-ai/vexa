"""``create_app(store, redis, ...) -> FastAPI`` — the PRODUCTION transcription-collector.

This is the single source of the transcript backend the gateway proxies to. Its behavior is the
v0.12 carve of the deployed ``services/meeting-api/meeting_api/collector/endpoints.py``:

  * **GET /transcripts/{platform}/{native_meeting_id}** — the meeting's transcript document,
    conforming to api.v1 ``#/components/schemas/TranscriptionResponse`` (sealed). 404 when the
    caller owns no such meeting.
  * **GET /meetings** — the caller's meetings, conforming to api.v1
    ``#/components/schemas/MeetingListResponse`` (sealed). Optional ``status`` / ``platform`` /
    ``limit`` / ``offset`` filters (parent's ``get_meetings``).
  * **POST /ws/authorize-subscribe** — the gateway's ``/ws`` subscribe-authorization hop: given
    ``{meetings:[{platform, native_meeting_id}]}`` + the identity headers the gateway injects,
    returns ``{authorized:[{platform, native_id, user_id, meeting_id}], errors:[]}`` — the exact
    shape ``gateway.ports.Authorizer.authorize_subscribe`` consumes (``gateway`` adapters POST
    here, ``_run_multiplex`` reads ``authorized[].{platform,native_id,user_id,meeting_id}``).
  * **Writes by (platform, native id)** take the newest owned row; ``?meeting_id=`` names another one
    on the same link (``_selected_row``).
  * **/health** — liveness ``{status:"ok", service:"transcription-collector"}`` (gate:health).

The caller's identity arrives in the ``x-user-id`` header the gateway injects after it resolves
``x-api-key`` (``gateway.app._forward`` / ``AdminApiAuthorizer.authorize_subscribe``) — the
collector trusts it (it sits behind the gateway), exactly as the parent's ``UserProxy`` does.

Collaborators (store, redis) are injected as PORTS (``ports.py``) so the same app runs with real
adapters in prod (``adapters.py``) and in-process fakes in the conformance harness — the
conformance assertions therefore drive SHIPPED code.

The edge threads ``logevent.v1`` trace_id: ``TraceMiddleware`` reads the gateway-forwarded
``X-Trace-Id`` and binds it so this hop's logs join the same trace. The middleware + emitter are
injectable so the in-process conformance chain can bind a collector-emitter that shares the
gateway's contextvars (the cross-hop trace ``test_tracing.py`` asserts).
"""
from __future__ import annotations

from typing import Any, Callable, Literal, Optional

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from vexa_meeting_api.doors.inbound.regime import require_person, shared_meeting_readable
from vexa_meeting_api.doors.inbound.workspace_write import require_writable
from vexa_meeting_api.meeting.sharing import reader_directory as _reader_directory
from vexa_meeting_api.meeting.record import room_plan as _room_plan
from vexa_meeting_api.outputs.chat.segments import chat_messages
from vexa_meeting_api.outputs.transcripts.cursor import Cursor, iso, parse_instant
from vexa_meeting_api.meeting.record.meeting_link import parse_meeting_url
from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens
from vexa_meeting_api.outputs.transcripts.obs import TraceMiddleware as _DefaultTraceMiddleware
from vexa_meeting_api.outputs.transcripts.obs import log_event as _default_log_event
from vexa_meeting_api.outputs.transcripts.ports import BOT_RUNNING_STATUSES, RedisBus, TranscriptStore


#: `wait_for_signal`: a line ADDRESSES Claude when it says its name as a word, either spelling.
ADDRESSED = re.compile(r"(?<!\w)(?:claude|клод)(?!\w)", re.IGNORECASE)
#: `wait_for_signal` with `notes=1`: a line is NOTED when it carries what the meeting page should keep —
#: a decision, a commitment, a price, a date, or a name not heard before in the call. Word rules, no
#: model (a Claude-door account spends none), English and Russian.
_DAYS = (r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
         r"понедельник\w*|вторник\w*|сред[ауые]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|завтра")
NOTED_RULES = (
    ("decision", re.compile(
        r"\b(?:decided|decide on|agreed|agree on|let's go with|we(?:'ll| will) go with|approved|signed off|"
        r"settled on|договорились|решили|решено|согласовали|утвердили|остановимся на|остановились на)\b",
        re.IGNORECASE)),
    ("commitment", re.compile(
        r"\b(?:i(?:'ll| will)|we(?:'ll| will)|i'm going to) (?:send|share|do|prepare|write|draft|check|"
        r"follow|get|set up|book|call|email|review|fix|ship|own|handle|take)\b|\baction items?\b|"
        r"\bnext steps?\b|\bfollow[- ]up\b|\bby (?:" + _DAYS + r"|end of (?:the )?(?:day|week|month))\b|"
        r"\b(?:беру на себя|сделаю|пришлю|отправлю|подготовлю|напишу|проверю|созвонимся)\b|"
        r"\bдо (?:" + _DAYS + r")\b", re.IGNORECASE)),
    ("price", re.compile(
        r"[$€£₽]\s?\d|\b\d[\d,.]*\s?(?:k|dollars?|euros?|bucks|usd|eur|gbp|percent|руб\w*|тыс\w*|"
        r"долл\w*|евро|процент\w*)\b|\d\s?%", re.IGNORECASE)),
    ("date", re.compile(
        r"\b(?:" + _DAYS + r"|january|february|march|april|june|july|august|september|october|"
        r"november|december|next (?:week|month|quarter)|deadline|q[1-4]|январ\w*|феврал\w*|март\w*|"
        r"апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*|"
        r"дедлайн|срок\w*)\b|\b\d{1,2}(?:st|nd|rd|th)\b", re.IGNORECASE)),
)
#: A name: a capitalized word in the middle of a sentence (people, companies, projects).
_MID_SENTENCE_NAME = re.compile(r"(?<=[\w,;:] )([A-ZА-ЯЁ][\w'’-]{2,})")
_NOT_NAMES = frozenset({"claude", "клод", "i'm", "i'll", "i've", "i'd", "okay", "ok", "vexa"})
#: The fewest seconds between two `noted` answers for one meeting: what is noted in between waits and
#: comes in the next answer, so the agent updates the page about once a minute, not on every line.
NOTED_MIN_GAP_S = 60
#: The most noted lines one answer carries (the newest; the first answer may catch up a whole call).
NOTED_MAX_LINES = 40


def _names(text: str) -> set:
    date = NOTED_RULES[-1][1]
    return {m.lower() for m in _MID_SENTENCE_NAME.findall(text)
            if m.lower() not in _NOT_NAMES and not date.fullmatch(m)}


def noted_lines(segments: list, start: int) -> list:
    """The lines from `start` on that carry something for the meeting page, each with its kinds."""
    known: set = set()
    found = []
    for i, seg in enumerate(segments):
        text = str(seg.get("text") or "")
        names = _names(text)
        if i >= start:
            kinds = [kind for kind, rule in NOTED_RULES if rule.search(text)]
            if names - known:
                kinds.append("new")
            if kinds:
                found.append({"index": i, "speaker": seg.get("speaker"), "text": seg.get("text"),
                              "start": seg.get("start"), "kinds": kinds})
        known |= names | {str(seg.get("speaker") or "").lower()}
    return found[-NOTED_MAX_LINES:]


#: The longest one wait may block. Under the gateway's buffered forward (30 s), so the gateway's
#: answer, not its timeout, is what a caller sees.
SIGNAL_WAIT_MAX_S = 25
#: How often a waiting call re-reads the transcript.
SIGNAL_POLL_S = 2.0

def _instant(value: Optional[str], param: str) -> Optional[datetime]:
    """An ISO-8601 query parameter; one that cannot be read is a 422, never silently ignored."""
    if value is None:
        return None
    at = parse_instant(value)
    if at is None:
        raise HTTPException(status_code=422, detail=f"'{param}' must be an ISO-8601 date-time")
    return at


def _cursor_of(since: Optional[str]) -> Optional[Cursor]:
    at = _instant(since, "since")
    return None if at is None else Cursor.of(at)


def _since(cursor: Optional[Cursor]) -> dict:
    """The store argument of an incremental read; none for a whole one."""
    return {"since": cursor.since} if cursor is not None and cursor.since else {}


#: What `DELETE /meetings/...` does while the meeting's bot is still in it or finishing.
DELETE_LIVE_ENV = "VEXA_MEETING_DELETE_LIVE"

#: What a write by (platform, native id) does when several of the caller's meetings share the link.
AMBIGUOUS_WRITES_ENV = "VEXA_NATIVE_WRITES_AMBIGUOUS"


def refuse_ambiguous_writes() -> bool:
    """``newest`` (default): the write takes the newest. ``refuse``: 409 with the candidates."""
    import os

    return (os.environ.get(AMBIGUOUS_WRITES_ENV) or "").strip().lower() == "refuse"



def delete_live_mode() -> str:
    """``refuse`` (default — the 0.12 contract: 409 until the lifecycle is terminal) or ``stop`` (ask the
    bot to leave, answer 202 ``deletion_scheduled``, delete when the meeting ends). Unknown → refuse."""
    import os

    return "stop" if (os.environ.get(DELETE_LIVE_ENV) or "").strip().lower() == "stop" else "refuse"


# The two INTENT states the USER owns (pre-FSM). The user dropdown is the source of truth for
# these; they sit BEFORE `requested` and are NEVER passed to the bot FSM (LifecycleSink.apply_change).
_INTENT_STATUSES = frozenset({"idle", "scheduled"})
# FSM-owned values the intent endpoint MUST reject (422) — the bot lifecycle owns everything from
# `requested` onward (machine.py); the user cannot set these directly.
_FSM_OWNED_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "needs_help",
    "active", "stopping", "completed", "failed",
})

# ── transcript-share mint bounds (`_share_payload`) ────────────────────────────────────────────
# THE MODE SET IS CLOSED AND THAT IS THE SECURITY-RELEVANT ONE. `validate_transcript_grant`
# (collector/adapters.py) applies the email allow-list only when `mode == "restricted"` — every
# other string, including a near-miss typo, is stored verbatim and read back as an OPEN share that
# anyone authenticated can redeem. The failure is silent and it points the wrong way, so the value
# is checked at the door instead of being trusted downstream.
SHARE_MODES = frozenset({"open", "restricted"})
# A workspace invite token handed through for the share mail (agent-api's `secrets.token_urlsafe`).
_ONE_ADDRESS = re.compile(r"[^@\s,;<>()\[\]\\\"\x00-\x1f\x7f]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,253}[A-Za-z0-9])?\.[A-Za-z]{2,63}")
#: Invite emails one owner may have flows send in an hour, across all their meetings.
SHARE_MAILS_PER_OWNER_PER_HOUR = 30
SHARE_DEFAULT_TTL_SEC = 86_400                  # 24h — unchanged default
SHARE_MIN_TTL_SEC = 60                          # a link nobody can redeem in time is not a share
SHARE_MAX_TTL_SEC = 30 * 24 * 60 * 60           # 30d — a capability, not a second front door
# The list lives in the meeting row's JSONB and is walked on every access check, so its length is
# a cost the OWNER pays on every read of that meeting, for ever.
SHARE_MAX_ALLOWED_EMAILS = 200
# The search text is bound as a parameter (never interpolated), so this is a resource bound, not an
# injection one: `websearch_to_tsquery` + `ts_headline` over an unbounded string is CPU an
# unauthenticated-shaped request should not be able to ask for.
SEARCH_QUERY_MAX_CHARS = 512


async def publish_user_meeting_status(
    redis,
    *,
    user_id,
    meeting_id,
    native_id,
    status: str,
    when: Optional[str],
    log_event: Callable[..., dict],
    workspace_id: Optional[str] = None,
) -> None:
    """Best-effort publish of a FLAT ``meeting.status`` frame to the user-scoped channel
    ``u:{user_id}:meetings`` so the terminal's list surface gets every status change over WS
    (the gateway forwards the redis payload verbatim). No-op if redis is down / args missing.

    A meeting BOUND TO A WORKSPACE is additionally published to ``w:{workspace_id}:meetings``. That
    is the second channel every member's socket is subscribed to at connect, and it is why a member
    watching their group's call sees the bot go joining → active in their own terminal instead of a
    row frozen at whatever it said when the page loaded.

    The alternative — resolving the workspace's roster here and publishing once per member — was
    rejected: this service does not hold the roster (it lives in the agent's `policy/members.json`),
    it would add a membership read to a hot best-effort path, and a member added mid-meeting would
    receive nothing until the next publish. One channel per workspace has none of that: the socket
    subscribes from the member's OWN identity at connect, so the fan-out follows membership for free.
    The owner publish is unconditional and unchanged — an owner who is also a member gets the frame
    on both channels, and the terminal keys the list by meeting id, so a duplicate is idempotent."""
    if redis is None or user_id is None or meeting_id is None:
        return
    import json as _json

    frame = {
        "type": "meeting.status",
        "meeting_id": meeting_id,
        "native": native_id,
        "status": status,
        "when": when,
    }
    channels = [f"u:{user_id}:meetings"]
    if workspace_id:
        channels.append(f"w:{workspace_id}:meetings")
    for channel in channels:
        try:
            await redis.publish(channel, _json.dumps(frame))
        except Exception as e:  # noqa: BLE001 — publish is best-effort
            log_event("user_meeting_status_publish_failed", audience="system", level="warning",
                      span="meetings.intent.publish", fields={"error": str(e), "channel": channel})


def _own_row(row: dict) -> dict:
    """A stored row as its owner's write answers with it: every route that echoes a row goes through
    the one response-edge projection (tests/test_stored_rows_as_shown.py walks them)."""
    from vexa_meeting_api.meeting.record.projection import project_response_data

    return {**row, "data": project_response_data(row.get("data"), viewer_is_owner=True)}


def _resolve_user_id(x_user_id: Optional[str]) -> int:
    """The gateway injects ``x-user-id`` after it resolves ``x-api-key`` (anti-spoofing: it
    strips any client-supplied identity header first). Missing → 401 fail-closed."""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def _scheduled_body(meeting_id: int) -> dict:
    """The answer to a delete while the bot is still running: accepted, finished when it ends."""
    return {"status": "deletion_scheduled", "id": meeting_id,
            "detail": "The bot is leaving this meeting; its transcript and recordings are deleted when it ends."}


def build_router(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    log_event: Callable[..., dict] = _default_log_event,
    calendar_sync_now: Optional[Callable] = None,
    calendar_sync_status: Optional[Callable] = None,
    artifact_object_deleter: Optional[Callable] = None,
    artifact_store_check: Optional[Callable] = None,
    fixture_object_deleter: Optional[Callable] = None,
    reader_email: Optional[Callable] = None,
    meeting_stopper: Optional[Callable] = None,
    meeting_deleted: Optional[Callable] = None,
) -> APIRouter:
    """The collector's READ-side + authorizer routes as a mountable ``APIRouter``.

    The same handlers ``create_app`` registers, factored out so the unified meeting-api app
    (``vexa_meeting_api.app.create_app``) can ``include_router`` them onto its ONE FastAPI app
    alongside lifecycle / bot_spawn / recordings — the modular-monolith composition (P2). The
    standalone ``create_app`` below mounts this same router under its own ``/health`` +
    TraceMiddleware so the conformance harness + this module's tests keep driving shipped code.
    """
    router = APIRouter()

    async def _visible_rows(user_id, member_workspaces, *, platform=None, meeting_id=None) -> list:
        """The rows this caller can see — owner, transcript viewer or bound-workspace member, the
        SAME access union ``GET /meetings`` lists — narrowed by platform or exact id. Never raises:
        a failed read narrows to nothing, which keeps the plain 404."""
        try:
            got = await store.list_meetings(user_id, platform=platform, meeting_id=meeting_id,
                                            limit=50, member_workspaces=member_workspaces)
        except Exception:  # noqa: BLE001 — the transcript read already answered; this is the extra
            return []
        return list(got[0] if isinstance(got, tuple) else (got or []))

    def _raise_if_erased(row) -> None:
        """410 when ``row`` — a meeting this caller can SEE — had its transcript deleted.

        THE ROW SURVIVES A DELETE AS HISTORY, so it is still in the caller's list, and a 404 "Meeting
        not found" on the pair that list just returned read as "this id does not resolve" (friction
        2026-10-13, a deleted voice note). Only a caller who can see the meeting is told; anyone else
        gets the same 404 an absent meeting gets, so a delete reveals nothing to a stranger."""
        data = (row or {}).get("data") if isinstance((row or {}).get("data"), dict) else {}
        stamp = data.get("artifact_deletion") or {}
        if not (row and stamp and stamp.get("state", "completed") == "completed"):
            return
        raise HTTPException(status_code=410, detail={
            "error": "transcript_deleted",
            "meeting_id": row.get("id"),
            "deleted_at": stamp.get("completed_at"),
            "message": ("This meeting's transcript and recording were deleted by its owner. The "
                        "meeting stays in the list as history; there are no words to read."),
        })

    # --- GET /transcripts/by-id/{meeting_id} → api.v1 TranscriptionResponse for an EXACT row (P0).
    # Registered BEFORE /transcripts/{platform}/{native_meeting_id} so `by-id` is not swallowed as a
    # platform. Owner-scoped: the row must belong to the caller (X-User-Id) or 404 — so it can neither
    # leak another tenant's transcript NOR (unlike the native path, which resolves to the NEWEST row)
    # hydrate the wrong one of a user's several rows on the same meeting link. The terminal fetches the
    # EXACT row it is displaying by its id. ---
    async def _attach_gaps(doc: dict) -> None:
        """``gaps`` for a reader that asked (prod-cutover R4). The row is already authorized — the
        document was served to this caller — so this only reads its stored report. A store without
        the method (an older fake) answers ``[]``; a read fault never fails the transcript."""
        from vexa_meeting_api.outputs.transcripts.gaps import render_gaps

        reader = getattr(store, "get_transcript_gaps", None)
        raw: list = []
        if reader is not None and doc.get("id") is not None:
            try:
                raw = await reader(doc["id"])
            except Exception:  # noqa: BLE001 — the transcript is served regardless
                raw = []
        doc["gaps"] = render_gaps(raw, doc.get("start_time"))

    async def _stamp_cursor(doc: dict, cursor: "Optional[Cursor]") -> None:
        if cursor is not None:
            cursor.stamp(doc, await store.retracted_segments(doc["id"]) if cursor.since else {})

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
        user_id = _resolve_user_id(x_user_id)
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        cursor = _cursor_of(since)
        doc = await store.get_transcript_by_id(user_id, meeting_id, member_workspaces, **_since(cursor))
        if doc is None:
            rows = await _visible_rows(user_id, member_workspaces, meeting_id=meeting_id)
            _raise_if_erased(rows[0] if rows else None)
            log_event(
                "transcript_not_found", audience="system", level="warning",
                span="transcripts.get_by_id", user_id=user_id, meeting_id=str(meeting_id),
            )
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        shared_meeting_readable(request, doc)
        if include_gaps:
            await _attach_gaps(doc)
        await _stamp_cursor(doc, cursor)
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
        user_id = _resolve_user_id(x_user_id)
        if not (q or "").strip():
            raise HTTPException(status_code=422, detail="'q' must not be blank")
        hits = await store.search_transcripts(
            user_id, q, limit=limit, offset=offset,
            platform=platform, native_meeting_id=native_meeting_id,
            meeting_db_id=meeting_id,
        )
        log_event(
            "transcripts_searched", audience="user", span="transcripts.search",
            user_id=user_id,
            fields={"query_chars": len(q), "hits": len(hits), "platform": platform},
        )
        return JSONResponse(content={"query": q, "hits": hits, "count": len(hits)})

    async def _room_transcript(user_id, platform: str, native_meeting_id: str,
                               x_user_workspaces: Optional[str], span: str,
                               cursor: "Optional[Cursor]" = None) -> dict:
        """The transcript document a room link names for this caller — 404 when there is none."""
        doc, _owned = await _room_transcript_owned(user_id, platform, native_meeting_id,
                                                   x_user_workspaces, span, cursor)
        return doc

    async def _room_transcript_owned(user_id, platform: str, native_meeting_id: str,
                                     x_user_workspaces: Optional[str], span: str,
                                     cursor: "Optional[Cursor]" = None) -> "tuple[dict, bool]":
        """``_room_transcript`` and whether the caller is the meeting's personal OWNER: the
        native-keyed read matches the caller's own rows only (``_owned``), so a document found there
        is theirs; one found through the access union (a share, a workspace) is not."""
        doc = await store.get_transcript(user_id, platform, native_meeting_id, **_since(cursor))
        owned = doc is not None
        if doc is None:
            # A MEETING SENT INTO A WORKSPACE IS ITS MEMBERS' TOO (#1783):
            # a member asking by the meeting link got 404, because the link resolves to the caller's
            # own rows only. The newest row on that link the caller reads as a workspace member (or a
            # transcript viewer) is read through the exact-row door, which decides access again.
            member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
            rows = [r for r in await _visible_rows(user_id, member_workspaces, platform=platform)
                    if str(r.get("native_meeting_id") or "") == native_meeting_id
                    and r.get("id") is not None]
            if rows:
                newest = max(rows, key=lambda r: r["id"])
                doc = await store.get_transcript_by_id(user_id, newest["id"], member_workspaces,
                                                       **_since(cursor))
                if doc is None:
                    _raise_if_erased(newest)
        if doc is None:
            log_event(
                "transcript_not_found",
                audience="system",
                level="warning",
                span=span,
                user_id=user_id,
                meeting_id=f"{platform}/{native_meeting_id}",
            )
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        return doc, owned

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
        user_id = _resolve_user_id(x_user_id)
        cursor = _cursor_of(since)
        doc = await _room_transcript(user_id, platform, native_meeting_id, x_user_workspaces,
                                     "transcripts.get", cursor)
        shared_meeting_readable(request, doc)
        if include_gaps:
            await _attach_gaps(doc)
        await _stamp_cursor(doc, cursor)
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

    # --- GET /transcripts/{platform}/{native_meeting_id}/signal → wait for Claude to be addressed.
    # The connector-only listener (no Claude Code plugin): one call blocks until a line names Claude,
    # the meeting ends, or the wait is over — so an agent wakes a few times a minute, not per poll.
    # Deterministic on purpose: no model reads the lines here (a Claude-door account spends none).
    @router.get("/transcripts/{platform}/{native_meeting_id}/signal")
    async def wait_for_signal(
        platform: str,
        native_meeting_id: str,
        request: Request,
        since_index: int = Query(0, ge=0, description=(
            "The first segment index not yet seen: 0 to start, then the `next_index` of the "
            "previous answer.")),
        timeout_sec: int = Query(SIGNAL_WAIT_MAX_S, ge=1, le=SIGNAL_WAIT_MAX_S, description=(
            f"How long to wait for a line addressed to Claude (1-{SIGNAL_WAIT_MAX_S} s).")),
        listener: bool = Query(False, description=(
            "This call is a listener's (`vexa-listen`): stamp the meeting's `listener_state` / "
            "`listener_ts` so the panel shows it is being listened to.")),
        notes: bool = Query(False, description=(
            "Also wake with `noted` on decisions, commitments, prices, dates and new names, at most "
            f"once per {NOTED_MIN_GAP_S} s per meeting (the meeting's owner only): so the agent "
            "keeps the meeting page and its entities current during the call.")),
        format: Literal["json", "text"] = Query("json", description=(
            "`text`: the first line is `<signal> <next_index>`, then one `speaker: text` line per "
            "addressed line, or `[kinds] speaker: text` per noted line — for a shell script.")),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        """Wait until someone in a live meeting addresses Claude by name, then return those lines.

        Follow a live call without polling: call it in a loop, passing `next_index` back as
        `since_index`, and speak only when `signal` is `addressed`. It blocks up to `timeout_sec`
        and answers with ONE of: `addressed` — `lines` holds only the new lines that say "Claude"
        (or «Клод») as a word; `quiet` — nothing addressed Claude, `new_lines` counts what was said;
        `ended` — the meeting is over (any addressed lines in the last stretch included). With
        `notes`, also `noted` — `noted` holds the new lines worth keeping on the meeting page, each
        with its `kinds` (decision, commitment, price, date, new); at most one such answer a minute,
        the lines in between batched into it. Read the whole transcript with get_meeting_transcript
        when you need the context."""
        # Anyone the call is shared with listens: its owner,
        # a person it was shared with, a member of the workspace it is bound to — the finished-
        # transcript rule, re-checked on every re-read, so a removed person gets 404 within one tick.
        # `listener` and `notes` write onto the meeting, so they act only for its OWNER (`owned`); for
        # anyone else they are ignored. (The docstring is the MCP tool's text: kept as the slice has it.)
        user_id = _resolve_user_id(x_user_id)
        deadline = time.monotonic() + timeout_sec
        # Where noting stands for this meeting lives on the meeting itself (`listener_noted_index`,
        # `listener_noted_ts`), so a restarted script, or another chat, carries on where it left off.
        notes_from: Optional[int] = None
        notes_ready = False
        noted: list = []
        while True:
            doc, owned = await _room_transcript_owned(user_id, platform, native_meeting_id,
                                                      x_user_workspaces, "transcripts.signal")
            shared_meeting_readable(request, doc)
            if notes and owned and notes_from is None and doc.get("id") is not None:
                row = await store.annotate_meeting(user_id, int(doc["id"]), metadata={})
                meta = ((row or {}).get("data") or {}).get("metadata") or {}
                notes_from = int(meta.get("listener_noted_index") or 0)
                notes_ready = row is not None and "error" not in row
                last = int(meta.get("listener_noted_ts") or 0)
            segments = doc.get("segments") or []
            start = min(since_index, len(segments))
            addressed = [{"index": i, "speaker": seg.get("speaker"), "text": seg.get("text"),
                          "start": seg.get("start")}
                         for i, seg in enumerate(segments[start:], start)
                         if ADDRESSED.search(str(seg.get("text") or ""))]
            ended = doc.get("status") in ("completed", "failed")
            if notes_ready and time.time() * 1000 - last >= NOTED_MIN_GAP_S * 1000:
                noted = noted_lines(segments, min(notes_from or 0, len(segments)))
            if addressed or ended or noted or time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(SIGNAL_POLL_S, max(0.0, deadline - time.monotonic())))
        signal = "addressed" if addressed else "ended" if ended else "noted" if noted else "quiet"
        stamp: dict = {}
        if listener and owned:
            # The listener's heartbeat: every call (at most SIGNAL_WAIT_MAX_S apart) restamps it.
            stamp.update({"listener_state": "off" if ended else "listening",
                          "listener_ts": int(time.time() * 1000), "listener_mode": "script"})
        if signal == "noted" and owned:
            stamp.update({"listener_noted_index": len(segments),
                          "listener_noted_ts": int(time.time() * 1000)})
        if stamp and doc.get("id") is not None:
            try:
                await store.annotate_meeting(user_id, int(doc["id"]), metadata=stamp)
            except Exception:  # noqa: BLE001 — the signal is answered whether or not the stamp lands
                pass
        log_event("transcript_signal", audience="user", span="transcripts.signal", user_id=user_id,
                  meeting_id=f"{platform}/{native_meeting_id}",
                  fields={"signal": signal, "new_lines": len(segments) - start})
        if format == "text":
            body = "\n".join([f"{signal} {len(segments)}"]
                              + [f"{a['speaker'] or '?'}: {a['text'] or ''}" for a in addressed]
                              + ([f"[{','.join(n['kinds'])}] {n['speaker'] or '?'}: {n['text'] or ''}"
                                  for n in noted] if signal == "noted" else []))
            return PlainTextResponse(body + "\n")
        return JSONResponse(content={
            "platform": platform, "native_meeting_id": native_meeting_id,
            "status": doc.get("status"), "signal": signal, "lines": addressed,
            "noted": noted if signal == "noted" else [],
            "new_lines": len(segments) - start, "next_index": len(segments)})

    # vexa-link's one stream of the person's calls (`outputs/link`).
    from vexa_meeting_api.outputs.link import build_router as _build_link_router
    # The per-person open-read count lives in the store's Redis (shared by every replica).
    router.include_router(_build_link_router(store, getattr(store, "_redis", None),
                                             resolve_user=_resolve_user_id, log_event=log_event))

    # A planned meeting belongs to schedule/preparation surfaces until a bot run claims it.
    # Keep the set explicit so list pagination can exclude plans in SQL rather than making
    # clients discard rows after a page has already been cut.
    _NON_PLANNED_STATUSES = (
        "requested", "joining", "awaiting_admission", "active", "needs_human_help",
        "stopping", "completed", "failed",
    )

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
        user_id = _resolve_user_id(x_user_id)
        end = _instant(until, "until") or datetime.now(timezone.utc)
        try:
            start = _instant(since, "since") or end - timedelta(days=30)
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
        user_id = _resolve_user_id(x_user_id)
        changed_after = _instant(updated_after, "updated_after")
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        status_filter = status if status is not None else (_NON_PLANNED_STATUSES if exclude_planned else None)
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
        user_id = _resolve_user_id(x_user_id)
        status_filter = status if status is not None else (_NON_PLANNED_STATUSES if exclude_planned else None)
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
        user_id = _resolve_user_id(x_user_id)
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

        user_id = _resolve_user_id(x_user_id)
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        meetings = await store.list_meetings(
            user_id, meeting_id=meeting_id, member_workspaces=member_workspaces)
        meeting = next((m for m in meetings if m.get("id") == meeting_id), None)
        if meeting is None:
            return JSONResponse(status_code=404, content={"detail": "Meeting not found"})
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
        })

    # --- POST /meetings → CREATE a PLANNED meeting (intent status, NO bot spawned). The user plans a
    # meeting ahead of time — with or without a meeting link, with or without a time. Status starts at
    # `scheduled` (time given) or `idle`. A later POST /bots for the same (platform, native) CLAIMS the
    # row in place (bot_spawn.create_meeting_guarded), so the plan, its workspace bind, and the eventual
    # transcript share ONE row. Link-less plans use platform='unknown' + NULL native id and are addressed
    # by ROW id (PATCH/DELETE below). ---
    # ── calendar sync, user-facing: immediate feedback for the "Connect your calendar" panel.
    #    GET  → the last sweep's stamp {last_sync, last_error, counts?} (or {} before any run).
    #    POST → run THIS user's fetch→parse→sync NOW and return the fresh stamp — pasting a feed
    #    answers in seconds ("imported N" / the actual failure), not "wait for the next tick".
    #    Both 503 when the composition root didn't wire the edges (standalone/test app). ──────────
    @router.get("/user/calendar/sync")
    async def calendar_sync_state(x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if calendar_sync_status is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await calendar_sync_status(user_id)
        return stamp or {}

    async def _calendar_sync(user_id: int, *calendar_id: str):
        """Sync now, or 503 when identity cannot say which feeds are connected: that is not the 404
        of a person with no feed."""
        from vexa_meeting_api.schedule.calendar_sync import CalendarConfigsUnavailable
        try:
            return await calendar_sync_now(user_id, *calendar_id)
        except CalendarConfigsUnavailable as exc:
            log_event("calendar_configs_unavailable", audience="system", level="warning",
                      span="calendar.sync", fields={"reason": exc.reason})
            raise HTTPException(status_code=503, headers={"Retry-After": "5"},
                                detail="calendar configuration is temporarily unavailable") from None

    @router.post("/user/calendar/sync")
    async def calendar_sync_run(x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if calendar_sync_now is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await _calendar_sync(user_id)
        if stamp is None:
            raise HTTPException(status_code=404, detail="no calendar feed connected")
        return stamp

    @router.get("/user/calendars/{calendar_id}/sync")
    async def calendar_connection_sync_state(calendar_id: str,
                                             x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if calendar_sync_status is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await calendar_sync_status(user_id, calendar_id)
        return stamp or {}

    @router.post("/user/calendars/{calendar_id}/sync")
    async def calendar_connection_sync_run(calendar_id: str,
                                           x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if calendar_sync_now is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await _calendar_sync(user_id, calendar_id)
        if stamp is None:
            raise HTTPException(status_code=404, detail="calendar not found")
        return stamp

    @router.post("/meetings", status_code=201)
    async def create_planned_meeting(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")

        title = payload.get("title")
        if title is not None and not isinstance(title, str):
            raise HTTPException(status_code=422, detail="'title' must be a string")
        title = (title or "").strip()[:512] or None

        scheduled_at = payload.get("scheduled_at")
        if scheduled_at is not None and not isinstance(scheduled_at, str):
            raise HTTPException(status_code=422, detail="'scheduled_at' must be an ISO8601 string")

        meeting_url = payload.get("meeting_url")
        if meeting_url is not None and not isinstance(meeting_url, str):
            raise HTTPException(status_code=422, detail="'meeting_url' must be a string")
        # a host-only token (Zoom's `zak`) is never stored — the bot joins as a guest
        meeting_url = strip_host_tokens((meeting_url or "").strip()) or None
        platform, native_id = "unknown", None
        if meeting_url:
            parsed = parse_meeting_url(meeting_url)
            if parsed is None:
                raise HTTPException(status_code=422, detail="unrecognized 'meeting_url'")
            platform, native_id = parsed

        workspace_id = payload.get("workspace_id")
        if workspace_id is not None and not isinstance(workspace_id, str):
            raise HTTPException(status_code=422, detail="'workspace_id' must be a string")
        workspace_id = (workspace_id or "").strip() or None
        require_writable(workspace_id, request.headers)

        auto_join = payload.get("auto_join", True)
        if not isinstance(auto_join, bool):
            raise HTTPException(status_code=422, detail="'auto_join' must be a boolean")

        # A ROOM'S PLANNED CALL (rooms, F1): the room, its agenda and calendar event, its invitees.
        plan, err = _room_plan.parse(payload)
        invitees, err2 = _room_plan.attendees(payload)
        if err or err2:
            raise HTTPException(status_code=422, detail=err or err2)
        if (any(v for v in plan.values()) or invitees) and not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        row = await store.create_planned_meeting(
            user_id, platform=platform, native_meeting_id=native_id,
            title=title, scheduled_at=scheduled_at, meeting_url=meeting_url,
            workspace_id=workspace_id, auto_join=auto_join,
            **({"attendees": invitees} if invitees else {}),
            **({"room_plan": {k: v for k, v in plan.items() if v}} if plan else {}),
        )
        if isinstance(row, dict) and row.get("error") == "duplicate":
            raise HTTPException(
                status_code=409,
                detail=f"A meeting already exists for {platform}/{native_id}",
            )
        log_event(
            "meeting_planned", audience="user", span="meetings.plan",
            user_id=user_id, meeting_id=str(row.get("id")),
            fields={"status": row.get("status"), "platform": platform,
                    "scheduled_at": scheduled_at, "has_link": native_id is not None},
        )
        await publish_user_meeting_status(
            redis, user_id=user_id, meeting_id=row.get("id"), native_id=native_id,
            status=row.get("status"), when=scheduled_at, log_event=log_event,
        )
        return JSONResponse(status_code=201, content=_own_row(row))

    # --- PATCH /meetings/{meeting_id} → EDIT a PLANNED meeting by ROW id (title / time / link /
    # workspace / auto_join). Owner-scoped; refused (409) once the row advanced into the bot FSM —
    # the FSM is never fought. `scheduled_at: null` clears the time (status flips to `idle`);
    # `meeting_url: null` detaches the link (row becomes link-less). ---
    # --- native-id → owned ROW resolver (#579 C1). Resolve (platform, native) to the caller's
    # NEWEST OWNED row, exactly the rule the native transcript/authorize paths use (list_meetings is
    # created_at-desc). OWNER-scoped: `shared` rows (a workspace/transcript-share grant) are excluded
    # so a viewer can never mutate/delete someone else's meeting via the native path. None → 404. ---
    async def _resolve_owned_native(user_id: int, platform: str, native_meeting_id: str):
        meetings = await store.list_meetings(user_id, platform=platform)
        for m in meetings:  # newest-first
            if (not m.get("shared")
                    and m.get("platform") == platform
                    and m.get("native_meeting_id") == native_meeting_id):
                return m.get("id")
        return None

    async def _selected_row(user_id: int, platform: str, native_meeting_id: str,
                            meeting_id: Optional[int], *, deleting: bool = False) -> Optional[int]:
        """The exact row a write by (platform, native) is for, when the caller names it or must.

        ``meeting_id`` (the query parameter) names it: another person's, or one on another link, is a
        404. Without it ``None``: the write keeps taking the newest owned row. Under
        ``VEXA_NATIVE_WRITES_AMBIGUOUS=refuse`` a link with several owned meetings answers 409 with the
        candidates, unless one of them alone has not ended yet; a delete asks even then."""
        if meeting_id is None and not refuse_ambiguous_writes():
            return None
        rows = await store.find_owned_native_meetings(user_id, platform, native_meeting_id)
        if meeting_id is not None:
            if all(r["id"] != meeting_id for r in rows):
                raise HTTPException(status_code=404,
                                    detail=f"Meeting {meeting_id} not found for platform {platform} "
                                           f"and ID {native_meeting_id}")
            return meeting_id
        if len(rows) < 2:
            return None
        running = [r for r in rows if r["status"] not in ("completed", "failed")]
        if len(running) == 1 and not deleting:
            return running[0]["id"]
        raise HTTPException(status_code=409, detail={
            "message": "Several of your meetings share this link; name one with ?meeting_id=<id>",
            "candidates": [{k: r.get(k) for k in ("id", "created_at", "status")} for r in rows],
        })

    # --- the ROW-id PATCH/DELETE bodies, factored out so the native-keyed aliases (#579 C1) forward
    # to the SAME owner-scoped, FSM-refusing logic once they have resolved (platform, native) → row. ---
    async def _apply_meeting_patch(user_id: int, meeting_id: int, payload, headers) -> dict:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")

        updates: dict = {}
        if "title" in payload:
            title = payload["title"]
            if title is not None and not isinstance(title, str):
                raise HTTPException(status_code=422, detail="'title' must be a string")
            updates["title"] = (title or "").strip()[:512] or None
        if "scheduled_at" in payload:
            scheduled_at = payload["scheduled_at"]
            if scheduled_at is not None and not isinstance(scheduled_at, str):
                raise HTTPException(status_code=422, detail="'scheduled_at' must be an ISO8601 string")
            updates["scheduled_at"] = scheduled_at
        if "meeting_url" in payload:
            meeting_url = payload["meeting_url"]
            if meeting_url is not None and not isinstance(meeting_url, str):
                raise HTTPException(status_code=422, detail="'meeting_url' must be a string")
            meeting_url = strip_host_tokens((meeting_url or "").strip()) or None
            if meeting_url:
                parsed = parse_meeting_url(meeting_url)
                if parsed is None:
                    raise HTTPException(status_code=422, detail="unrecognized 'meeting_url'")
                updates["platform"], updates["native_meeting_id"] = parsed
                updates["constructed_meeting_url"] = meeting_url
            else:
                updates["platform"] = "unknown"
                updates["native_meeting_id"] = None
                updates["constructed_meeting_url"] = None
        if "workspace_id" in payload:
            workspace_id = payload["workspace_id"]
            if workspace_id is not None and not isinstance(workspace_id, str):
                raise HTTPException(status_code=422, detail="'workspace_id' must be a string")
            updates["workspace_id"] = (workspace_id or "").strip() or None
            require_writable(updates["workspace_id"], headers)
        if "auto_join" in payload:
            if not isinstance(payload["auto_join"], bool):
                raise HTTPException(status_code=422, detail="'auto_join' must be a boolean")
            updates["auto_join"] = payload["auto_join"]
            # A per-meeting choice, marked as the user's: calendar sync derives `auto_join` from
            # the connected calendars' policy on every pass, and stands down on a marked row.
            updates["auto_join_user_set"] = True
        plan, err = _room_plan.parse(payload)
        invitees, err2 = _room_plan.attendees(payload)
        if err or err2:
            raise HTTPException(status_code=422, detail=err or err2)
        if plan or invitees is not None:
            if not _room_plan.switched_on(headers=headers):
                raise HTTPException(status_code=403, detail=_room_plan.refusal())
            updates.update(plan)
            if invitees is not None:
                updates["attendees"] = invitees
        if not updates:
            raise HTTPException(status_code=422, detail="no editable fields in body")

        row = await store.update_planned_meeting(user_id, meeting_id, updates)
        if row is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if row.get("error") == "conflict":
            raise HTTPException(
                status_code=409, detail="Meeting is no longer planned (bot lifecycle owns it)"
            )
        if row.get("error") == "duplicate":
            raise HTTPException(status_code=409, detail="Another active meeting uses that link")
        log_event(
            "meeting_plan_updated", audience="user", span="meetings.plan.update",
            user_id=user_id, meeting_id=str(meeting_id),
            fields={"keys": sorted(updates.keys()), "status": row.get("status")},
        )
        await publish_user_meeting_status(
            redis, user_id=user_id, meeting_id=meeting_id,
            native_id=row.get("native_meeting_id"), status=row.get("status"),
            when=(row.get("data") or {}).get("scheduled_at"), log_event=log_event,
        )
        # The raw ICS event snapshot never rides a response — on ANY read path, and the PATCH's
        # echo of the updated row is one (measured live 2026-08-17: a PATCH reply carried the
        # source's uid + event.resolved_start/calendar/component). Projected HERE, at the response
        # edge, so both the row-id and the native-keyed alias get it and the STORED row — which
        # calendar sync reconciles against — keeps the snapshot.
        #
        # `viewer_is_owner=True` is a property of the write, not an assumption: `update_planned_meeting`
        # selects `WHERE Meeting.id == meeting_id AND Meeting.user_id == user_id` (the fake mirrors it
        # with the same guard) and returns None otherwise, so a non-owner never reaches this line —
        # PATCH has no share or workspace branch. The echo is the owner reading their own row back.
        return _own_row(row)

    async def _delete_when_ended(user_id: int, meeting_id: int) -> Optional[dict]:
        """The bot is still running or finishing: ask it to leave and record the deletion, which
        completes when the lifecycle ends (``complete_deferred_delete``). ``None`` = it ended
        meanwhile, so the caller deletes now."""
        marked = await store.mark_delete_when_ended(
            user_id, meeting_id, check_recording=artifact_store_check)
        if marked is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if marked.get("terminal"):
            return None
        try:
            await meeting_stopper(user_id, marked["platform"], marked["native_meeting_id"])
        except HTTPException as e:
            # 404 = no bot left to ask, or it is already leaving: the end it reaches does the delete.
            if e.status_code != 404:
                raise
        log_event(
            "meeting_delete_scheduled", audience="user", span="meetings.artifacts.delete",
            user_id=user_id, meeting_id=str(meeting_id), fields={},
        )
        return {"kind": "deferred"}

    async def _owned_row(user_id: int, meeting_id: int) -> Optional[dict]:
        """The caller's OWN row by id, read before a delete so its announcement can name the meeting (a
        planned row is gone after). Only when someone listens; None on any failure or a row not theirs."""
        if meeting_deleted is None:
            return None
        try:   # slim: the light projection, never a full meetings.data read on the delete path
            got = await store.list_meetings(user_id, meeting_id=meeting_id, limit=5, slim=True)
        except Exception:  # noqa: BLE001 — the announcement then names the meeting by id and user only
            return None
        for row in list(got[0] if isinstance(got, tuple) else (got or [])):
            if isinstance(row, dict) and row.get("id") == meeting_id and row.get("user_id") == user_id:
                return row
        return None

    def _announce_deleted(row: Optional[dict], user_id: int, meeting_id: int) -> None:
        # A deleted meeting tells the named system targets, so it leaves the owner's list. Only a
        # COMPLETED delete is announced (never a deferred one: that announces when it completes at the end).
        if meeting_deleted is None:
            return
        try:
            meeting_deleted(row, user_id=user_id, meeting_id=meeting_id)
        except Exception as e:  # noqa: BLE001 — the delete already happened; announcing it is best-effort
            log_event("meeting_deleted_announce_failed", audience="system", level="warning",
                      span="meetings.delete", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"error_type": type(e).__name__})

    async def _apply_meeting_delete(user_id: int, meeting_id: int, *, may_defer: bool = True,
                                    account: bool = False) -> dict:
        before = await _owned_row(user_id, meeting_id)
        result = await store.delete_planned_meeting(user_id, meeting_id, account=account)
        if result is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if result is False:
            plan = await store.prepare_completed_artifact_deletion(
                user_id, meeting_id, account=account, check_recording=artifact_store_check)
            if plan is None:
                raise HTTPException(status_code=404, detail="Meeting not found")
            # VEXA_MEETING_DELETE_LIVE: `refuse` (default) keeps the 0.12 answer, 409 while the
            # lifecycle is not terminal; `stop` asks the bot to leave and deletes at the end (202).
            if (plan.get("error") == "conflict" and may_defer and meeting_stopper is not None
                    and delete_live_mode() == "stop"):
                deferred = await _delete_when_ended(user_id, meeting_id)
                if deferred is not None:
                    return deferred
                plan = await store.prepare_completed_artifact_deletion(
                    user_id, meeting_id, account=account, check_recording=artifact_store_check)
                if plan is None:
                    raise HTTPException(status_code=404, detail="Meeting not found")
            if plan.get("error") == "conflict":
                raise HTTPException(
                    status_code=409,
                    detail="Meeting artifacts can only be deleted after the lifecycle is terminal",
                )

            recordings = list(plan.get("recordings") or [])
            if recordings and artifact_object_deleter is None:
                raise HTTPException(status_code=503, detail="Artifact storage deletion unavailable")
            deleted_objects = 0
            for recording in recordings:
                # Storage FIRST. Any exception deliberately aborts before DB paths/transcripts are
                # scrubbed, so the same owner-scoped request can retry with the original keys.
                deleted_objects += len(await artifact_object_deleter(recording))

            if fixture_object_deleter is None:
                raise HTTPException(status_code=503, detail="Fixture storage deletion unavailable")
            deleted_objects += len(await fixture_object_deleter(user_id, meeting_id))

            finalized = await store.finalize_completed_artifact_deletion(user_id, meeting_id, account=account)
            if finalized is None:
                raise HTTPException(status_code=404, detail="Meeting not found")
            if finalized is False:
                raise HTTPException(
                    status_code=409,
                    detail="Meeting artifacts can only be deleted after the lifecycle is terminal",
                )
            log_event(
                "meeting_artifacts_deleted", audience="user", span="meetings.artifacts.delete",
                user_id=user_id, meeting_id=str(meeting_id),
                fields={"recordings": len(recordings), "objects": deleted_objects,
                        "already_deleted": bool(plan.get("already_deleted"))},
            )
            _announce_deleted(before, user_id, meeting_id)
            return {
                "kind": "artifacts", "objects_deleted": deleted_objects,
                "already_deleted": bool(plan.get("already_deleted")),
            }
        log_event(
            "meeting_plan_deleted", audience="user", span="meetings.plan.delete",
            user_id=user_id, meeting_id=str(meeting_id), fields={},
        )
        await publish_user_meeting_status(
            redis, user_id=user_id, meeting_id=meeting_id, native_id=None,
            status="deleted", when=None, log_event=log_event,
        )
        _announce_deleted(before, user_id, meeting_id)
        return {"kind": "plan"}

    # --- The OWNER's side of a share: who can read this meeting, and taking it back.
    #
    # Minting and redeeming existed; seeing who holds the capability and revoking it did not, so a
    # share was a one-way door. These four routes are owner-scoped by ROW id exactly like the mint
    # above — a row that is not the caller's 404s like an unknown one — and the rule they apply is
    # `share_access` (pure, shared with the fake store). Removing someone takes their id out of
    # `transcript_viewers`, the set every read path consults: REST reads refuse them at once, and the
    # two live paths (agent-api's SSE, the gateway `/ws`) re-check access while open and end the
    # stream. REGISTERED BEFORE THE PAIR ROUTES: `PATCH /meetings/{meeting_id}/access` has the same
    # segment count as `PATCH /meetings/{platform}/{native_meeting_id}`, which would otherwise
    # swallow it (platform="7", native="access") and answer 404. ---
    @router.get("/meetings/{meeting_id}/access", dependencies=[Depends(require_person)])
    async def get_share_access(meeting_id: int, x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        view = await store.get_share_access(user_id, meeting_id)
        if view is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        # ONE-TIME BACKFILL. A reader who redeemed before the roster existed has no address here;
        # name them from identity, once, so the owner sees a person, the invite they used stops
        # reading "pending", and removing them withdraws it. A failed lookup leaves the id listed.
        unnamed = [p["user_id"] for p in view.get("people", []) if not p.get("email")]
        lookup = reader_email if reader_email is not None else _reader_directory.from_env()
        if unnamed and lookup is not None:
            emails = {}
            for uid in unnamed[:_reader_directory.MAX_LOOKUPS]:
                email = await lookup(uid)
                if email:
                    emails[uid] = email
            if emails:
                view = await store.backfill_share_roster(user_id, meeting_id, emails) or view
                log_event("meeting_share_roster_backfilled", audience="system",
                          span="meetings.share.backfill", user_id=user_id,
                          meeting_id=str(meeting_id), fields={"named": len(emails),
                                                              "unnamed": len(unnamed)})
        return JSONResponse(content=view)

    @router.patch("/meetings/{meeting_id}/access", dependencies=[Depends(require_person)])
    async def set_share_access(meeting_id: int, request: Request,
                               x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        recording = payload.get("recording") if isinstance(payload, dict) else None
        if not isinstance(recording, bool):
            raise HTTPException(status_code=422, detail="'recording' must be true or false")
        view = await store.set_share_settings(user_id, meeting_id, recording=recording)
        if view is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        log_event("meeting_share_settings_changed", audience="user", span="meetings.share.settings",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"recording": recording})
        return JSONResponse(content=view)

    @router.delete("/meetings/{meeting_id}/share/{grant_id}", dependencies=[Depends(require_person)])
    async def revoke_share_grant(meeting_id: int, grant_id: str,
                                 x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        view = await store.revoke_share_grant(user_id, meeting_id, grant_id)
        if view is None:
            raise HTTPException(status_code=404, detail="No such share on this meeting")
        log_event("transcript_share_revoked", audience="user", span="meetings.share.revoke",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"grant_id": grant_id})
        return JSONResponse(content=view)

    @router.delete("/meetings/{meeting_id}/viewers/{viewer_id}", dependencies=[Depends(require_person)])
    async def remove_share_viewer(meeting_id: int, viewer_id: int,
                                  x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        view = await store.remove_share_viewer(user_id, meeting_id, viewer_id)
        if view is None:
            raise HTTPException(status_code=404, detail="That person does not have access to this meeting")
        log_event("meeting_share_viewer_removed", audience="user", span="meetings.share.remove",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"viewer_id": viewer_id})
        return JSONResponse(content=view)

    # --- POST /meetings/calendar-sync → SYNC BACK (rooms, PLAN-8H 8.4). The flows worker's calendar
    # sensor reports a change to the owner's calendar event (`calendar.event.updated|cancelled`) as
    # that owner; every room call of theirs whose `calendar_event_ref` is that event follows it — its
    # time, or `cancelled_at`. Not on the edge (no gateway row): the internal tier calls it.
    @router.post("/meetings/calendar-sync")
    async def planned_meeting_calendar_sync(request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(body, dict) or not isinstance(body.get("event_id"), str) or body.get("status") not in ("updated", "cancelled"):
            raise HTTPException(status_code=422, detail="event_id and status (updated|cancelled) are required")
        synced, changes = [], []
        for row in await store.list_meetings(user_id):
            updates = _room_plan.sync_updates(row, event_id=body["event_id"], status=body["status"],
                                              start=body.get("start"), end=body.get("end"))
            if not updates:
                continue
            out = await store.update_planned_meeting(user_id, row["id"], updates)
            if out and not out.get("error"):
                synced.append(row["id"])
                d = row.get("data") or {}
                change = {"meeting_id": row["id"], "room": d.get("room"), "title": d.get("title") or "Call",
                          "status": "cancelled" if updates.get("cancelled_at") else "updated"}
                if updates.get("scheduled_at"):
                    change["start"] = updates["scheduled_at"]
                changes.append(change)
        log_event("meeting_calendar_synced", audience="user", span="meetings.plan.calendar_sync",
                  user_id=user_id, fields={"status": body["status"], "rows": len(synced)})
        return {"synced": synced, "changes": changes}

    # --- GET /meetings/{meeting_id}/ics → the planned call as an iCalendar event, for its creator to
    # send from their own calendar when none is connected (rooms, F1). Owner only; never sent here.
    @router.get("/meetings/{meeting_id}/ics")
    async def planned_meeting_ics(meeting_id: int, request: Request,
                                  x_user_id: Optional[str] = Header(default=None)):
        user_id = _resolve_user_id(x_user_id)
        if not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        row = next((m for m in await store.list_meetings(user_id)
                    if m.get("id") == meeting_id and not m.get("shared")), None)
        if row is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        body = _room_plan.ics(row)
        if body is None:
            raise HTTPException(status_code=409, detail="this meeting has no time yet")
        return Response(content=body, media_type="text/calendar; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'})

    @router.patch("/meetings/{meeting_id}")
    async def patch_planned_meeting(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        row = await _apply_meeting_patch(user_id, meeting_id, payload, request.headers)
        return JSONResponse(content=row)

    # --- DELETE /meetings/{meeting_id} → delete a PLANNED row (intent status only; an FSM row is
    # never deletable from here). Owner-scoped, ROW-id addressed. ---
    @router.delete("/meetings/{meeting_id}", status_code=204, dependencies=[Depends(require_person)])
    async def delete_planned_meeting(
        meeting_id: int,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        receipt = await _apply_meeting_delete(user_id, meeting_id)
        if receipt["kind"] == "deferred":
            return JSONResponse(status_code=202, content=_scheduled_body(meeting_id))
        return Response(status_code=204)

    # --- native-keyed PATCH/DELETE /meetings/{platform}/{native_meeting_id} (#579 C1) — the sealed
    # api.v1 mutate routes a 0.10 client (incl. the shipped dashboard) calls. Resolve (platform,
    # native) → the caller's newest OWNED row (or the one ?meeting_id= names), then the SAME row-id logic (which
    # refuses an FSM-owned row with 409). Unknown/unowned native → 404. Additive: the int routes are
    # unchanged. DELETE returns 200 + a small body (the sealed native-delete response), NOT the 204
    # the row-id route returns. ---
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
    # pulled a transcript had nowhere to write what it learned back (fr_b6340167da32b8b6).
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
        user_id = _resolve_user_id(x_user_id)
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
        return JSONResponse(content=_own_row(row))

    @router.post("/meetings/{platform}/{native_meeting_id}/annotate")
    async def annotate_native_meeting(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        title, metadata = _annotation_from(payload)

        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            meeting_id = await _resolve_owned_native(user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        row = await store.annotate_meeting(user_id, meeting_id, title=title, metadata=metadata)
        return _annotate_result(row, user_id, meeting_id, title, metadata)

    @router.patch("/meetings/{platform}/{native_meeting_id}")
    async def patch_native_meeting(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            meeting_id = await _resolve_owned_native(user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        row = await _apply_meeting_patch(user_id, meeting_id, payload, request.headers)
        return JSONResponse(content=row)

    @router.delete("/meetings/{platform}/{native_meeting_id}", dependencies=[Depends(require_person)])
    async def delete_native_meeting(
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id, deleting=True)
        if meeting_id is None:
            meeting_id = await _resolve_owned_native(user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        receipt = await _apply_meeting_delete(user_id, meeting_id)
        if receipt["kind"] == "deferred":
            return JSONResponse(status_code=202, content={
                **_scheduled_body(meeting_id), "platform": platform, "native_meeting_id": native_meeting_id})
        body = {
            "status": "deleted", "id": meeting_id,
            "platform": platform, "native_meeting_id": native_meeting_id,
        }
        if receipt["kind"] == "artifacts":
            body.update({
                "deleted": "completed_meeting_artifacts",
                "objects_deleted": receipt["objects_deleted"],
                "backup_residuals": "expire_under_deployment_retention_policy",
            })
        return JSONResponse(content=body)

    # --- GET /bots/{platform}/{native_meeting_id}/chat → sealed api.v1 ChatMessagesResponse.
    # Captured chat is persisted as transcript segments with `source:'chat'` (the bot publishes each
    # line as a point-in-time segment), so this is a slice of the caller's newest OWNED row's
    # transcript — live hash and durable rows alike — shaped as ChatMessage, oldest first. Owner
    # boundary: unknown/unowned native → 404. A row whose artifacts were erased has no chat left. ---
    @router.get("/bots/{platform}/{native_meeting_id}/chat")
    async def read_meeting_chat(
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        meeting_id = await _resolve_owned_native(user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        doc = await store.get_transcript_by_id(user_id, meeting_id)
        messages = chat_messages((doc or {}).get("segments") or [])
        log_event(
            "chat_served", audience="user", span="bots.chat.read",
            user_id=user_id, meeting_id=str(meeting_id), fields={"messages": len(messages)},
        )
        return JSONResponse(content={"messages": messages})

    # --- GET /meetings/{platform}/{native_meeting_id}/participants → who was in this meeting, as far as
    # the 0.12 core actually KNOWS. Owner-scoped (404 on someone else's meeting — never an empty roster,
    # which would confirm the row exists across a tenant boundary).
    #
    # The honest shape matters more than the convenient one. Two sources are persisted today and they
    # answer DIFFERENT questions, so every row says which one it came from:
    #   `invite`  — the calendar invitation's ATTENDEE lines (meeting.data['attendees']). Who was ASKED.
    #               Includes people who never spoke — but only when the meeting arrived via a connected
    #               calendar feed, and an invitee who no-showed still appears.
    #   `speaker` — DISTINCT transcriptions.speaker. Who was HEARD and named. A silent participant is
    #               absent by construction; so is a speaker whose platform tile never yielded a name.
    #
    # Neither is attendance, and this route does NOT pretend otherwise: `observed_roster` is the flat
    # statement that nobody recorded who was actually present. The 0.12 platform modules observe only
    # tiles emitting a SPEAKING signal (msteams-speakers.ts's `hasRequiredSignal` gate; gmeet-speakers'
    # `t.speaking` filter), and no producer writes a roster to any store — there is no `participants`
    # table and `lifecycle.v1`'s `speaker_events` has had no writer since the 0.12 cutover
    # (Vexa-ai/vexa#861). So an EMPTY `participants` here means "we never recorded this", which is why
    # the field is present and constant rather than absent: a consumer must be able to tell "nobody
    # attended" (never true from this data) from "attendance was never captured" (always true today).
    #
    # NO identity resolution is done. A person who was both invited and heard appears TWICE, once per
    # source, because matching a voice label to an invitee is a guess and the wrong guess silently
    # merges two humans. #861's preparation forbids promoting transcript speakers into a roster; keeping
    # the sources side by side is how this route obeys that while still answering the question. ---
    @router.get("/meetings/{platform}/{native_meeting_id}/participants")
    async def get_meeting_participants(
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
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

        participants: list[dict] = []
        for entry in found.get("invited") or []:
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
            # Constant on 0.12 — see the block above. Becomes meaningful when a roster producer exists.
            "observed_roster": "not_recorded",
        })

    # --- POST /meetings/{platform}/{native_meeting_id}/workspace → BIND the meeting to a shared workspace
    # (meetings.data.workspace_id). Owner-scoped. Members of that workspace can then subscribe to this
    # meeting's live transcript feed (authorize_subscribe branch b). Many meetings → one workspace. ---
    @router.post("/meetings/{platform}/{native_meeting_id}/workspace", dependencies=[Depends(require_person)])
    async def bind_workspace(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        workspace_id = str(payload.get("workspace_id", "")).strip() if isinstance(payload, dict) else ""
        if not workspace_id:
            raise HTTPException(status_code=422, detail="'workspace_id' is required")
        require_writable(workspace_id, request.headers)
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
        bound = await store.bind_workspace(user_id, platform, native_meeting_id, workspace_id, meeting_id=meeting_id)
        if bound is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        log_event(
            "meeting_workspace_bound", audience="user", span="meetings.workspace.bind",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"workspace_id": workspace_id},
        )
        return JSONResponse(content={"workspace_id": bound})

    def _notify_payload(payload, mode: str, emails: list) -> bool:
        """`notify`: mail the invited address its link, through flows.

        ONE RECIPIENT PER MAIL: a share mail goes only to a grant RESTRICTED to exactly one
        address, so a single request can never fan one owner-worded mail out to a list, and "the link
        works only for this address" is true of every mail sent. The dialog mints one grant per
        person; a caller with ten people makes ten requests, each counted against the hourly cap."""
        if not isinstance(payload, dict) or "notify" not in payload or payload.get("notify") is False:
            return False
        if payload.get("notify") is not True:
            raise HTTPException(status_code=422, detail="'notify' must be true or false")
        if mode != "restricted" or len(emails) != 1:
            raise HTTPException(status_code=422,
                                detail="a share mail needs mode 'restricted' and exactly one address")
        return True

    async def _mail_the_invite(user_id, meeting_id, minted: dict, email: str, request: Request) -> dict:
        """Hand ONE `meeting.shared` fact to flows, which mints the recipient's own link at send time
        and mails it. Returns `{address: True|False}` — whether the fact LANDED.

        NO TOKEN TRAVELS. The fact names the meeting, the address and the grant the owner
        just minted — never a secret: meeting-api keeps grants as hashes at rest, and the flows
        event store is not a second place to keep a working credential. The title is the owner's
        words and goes out as bounded plain text (`share_mail_title`)."""
        from vexa_meeting_api.events.bus import publish_meeting_shared, share_mail_title

        title = ""
        try:
            rows = await store.list_meetings(user_id, meeting_id=meeting_id, slim=True)
            row = next((m for m in rows if m.get("id") == meeting_id), None)
            title = share_mail_title(((row or {}).get("data") or {}).get("title"))
        except Exception:  # noqa: BLE001 — the title is a nicety in a subject line
            title = ""
        inviter = request.headers.get("x-user-email") or ""
        landed = await publish_meeting_shared(meeting_id, user_id, email, minted.get("id"),
                                              title=title, inviter=inviter)
        await store.stamp_share_mail(user_id, meeting_id, minted.get("id"))
        log_event("meeting_share_mail_handed_over", audience="user", span="meetings.share.notify",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"landed": bool(landed)})
        return {email: bool(landed)}

    def _share_payload(payload) -> "tuple[str, list, int]":
        """mode | allowed_emails | ttl out of a share-mint body, defaulted and VALIDATED the same
        way for both address shapes.

        `restricted` + allowed_emails is what makes a forwarded mail grant nothing — and that is
        exactly why `mode` has to be checked against the closed set. `validate_transcript_grant`
        gates on `mode == "restricted"` and nothing else, so ANY other string — `"Restricted"`,
        `"restrcted"`, `""` — is stored verbatim and read back as an OPEN share. A typo in a caller
        minted a link anyone authenticated could redeem, silently, while the caller believed they
        had restricted it. Refusing an unknown mode is the whole fix; the caller finds out at mint
        time instead of the recipient finding out later.

        The other two are denial-of-service shaped rather than disclosure shaped, and both used to
        be unbounded: a non-numeric `expires_in_sec` raised inside `int()` and became a 500 (an
        unhandled exception on a public route), and neither the TTL nor `allowed_emails` had a
        ceiling, so one request could plant a share lasting a century or a JSONB grant with a
        million addresses in it — on the meeting row every read of that meeting loads."""
        if not isinstance(payload, dict):
            payload = {}

        mode = str(payload.get("mode", "open")).strip() or "open"
        if mode not in SHARE_MODES:
            raise HTTPException(
                status_code=422,
                detail=f"'mode' must be one of {sorted(SHARE_MODES)} — got {mode!r}",
            )

        emails = payload.get("allowed_emails")
        if emails is None or emails == "":
            emails = []
        if not isinstance(emails, list):
            raise HTTPException(status_code=422, detail="'allowed_emails' must be a list")
        if len(emails) > SHARE_MAX_ALLOWED_EMAILS:
            raise HTTPException(
                status_code=422,
                detail=(f"'allowed_emails' holds {len(emails)} entries; the maximum is "
                        f"{SHARE_MAX_ALLOWED_EMAILS} — the list is stored on the meeting row and "
                        "read back on every access check"),
            )
        emails = [str(e).strip() for e in emails if str(e).strip()]
        # ONE ADDRESS PER ENTRY: an entry is matched against a verified address and may be
        # the recipient of a mail, so a value that could expand into several recipients — a comma,
        # a semicolon, whitespace, angle brackets, a control character — is refused, not stored.
        bad = [e for e in emails if not _ONE_ADDRESS.fullmatch(e)]
        if bad:
            raise HTTPException(status_code=422,
                                detail=f"'allowed_emails' entries must each be one address — refused {bad[0]!r}")

        raw_ttl = payload.get("expires_in_sec", SHARE_DEFAULT_TTL_SEC)
        if raw_ttl in (None, ""):
            raw_ttl = SHARE_DEFAULT_TTL_SEC
        if isinstance(raw_ttl, bool):    # `True` is an int in python and is not a duration
            raise HTTPException(status_code=422, detail="'expires_in_sec' must be a number")
        try:
            ttl = int(raw_ttl)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="'expires_in_sec' must be a number")
        # CLAMPED, not refused: an out-of-range TTL is a caller asking for something we will not
        # give, not a malformed request, and the safe direction is the shorter link. The floor
        # keeps a share usable long enough to be redeemed at all.
        ttl = max(SHARE_MIN_TTL_SEC, min(ttl, SHARE_MAX_TTL_SEC))
        return mode, emails, ttl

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

        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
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

    # --- POST /meetings/{meeting_id}/share → the SAME mint, addressed by the ROW's primary key.
    #
    # Why it exists: the (platform, native) pair is not an identity. A meeting planned from an invite
    # whose url matched no platform lands as platform='unknown' with an EMPTY platform_specific_id —
    # no pair addresses it, so the pair-keyed mint below answers 404 and every attendee mail for that
    # meeting went out with no capability at all. The row id always exists.
    #
    # Route ordering / shadowing: this path is THREE segments (`meetings/{id}/share`) and the pair
    # route is FOUR — Starlette compiles a full-path regex per route, so on segment count alone
    # neither can swallow the other, the same property the gateway's by-row-id notes rely on. The
    # `meeting_id: int` annotation is belt-and-braces: a non-numeric id is refused by validation here
    # rather than being resolved as some other kind of name. Registered BEFORE the pair route anyway,
    # matching the `by-id` precedent at the top of this file.
    #
    # Owner-scoped: a row that is not the caller's 404s exactly like an unknown one. Minting a
    # capability is an owner act, and a share route that distinguished the two would leak existence.
    @router.post("/meetings/{meeting_id}/share", dependencies=[Depends(require_person)])
    async def mint_transcript_share_by_id(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        mode, emails, ttl = _share_payload(payload)
        notify = _notify_payload(payload, mode, emails)
        if notify:
            # THE HOURLY CAP is checked before anything is minted, so a refusal changes nothing.
            since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
            if await store.count_share_mails_since(user_id, since) >= SHARE_MAILS_PER_OWNER_PER_HOUR:
                raise HTTPException(status_code=429, detail=(
                    f"You have sent {SHARE_MAILS_PER_OWNER_PER_HOUR} invite emails in the last hour. "
                    "Copy the link instead, or try again later."))
        minted = await store.mint_transcript_share_by_id(
            user_id, meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
        )
        if minted is None:
            log_event(
                "transcript_share_mint_failed", audience="system", level="warning",
                span="meetings.transcript.share", user_id=user_id, meeting_id=str(meeting_id),
                fields={"mode": mode, "reason": "no such meeting for this owner"},
            )
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        log_event("transcript_share_minted", audience="user", span="meetings.transcript.share",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"mode": mode, "by": "row_id"})
        if notify:
            minted["notified"] = await _mail_the_invite(user_id, meeting_id, minted, emails[0], request)
        return JSONResponse(content=minted)

    # --- POST /meetings/{platform}/{native_meeting_id}/share → mint an INDEPENDENT transcript share link
    # (capability token). Owner-scoped. open|restricted(+allowed_emails), TTL. The token is returned ONCE
    # (only its hash is stored). Redeemed at POST /transcripts/share/accept — NO workspace involved.
    # Kept for 0.10 clients and the /transcripts/{platform}/{native}/share alias; new callers use the
    # by-row-id route above, which can address rows this one cannot. ---
    @router.post("/meetings/{platform}/{native_meeting_id}/share", dependencies=[Depends(require_person)])
    async def mint_transcript_share(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        mode, emails, ttl = _share_payload(payload)
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            minted = await store.mint_transcript_share(
                user_id, platform, native_meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
            )
        else:
            minted = await store.mint_transcript_share_by_id(
                user_id, meeting_id, mode=mode, allowed_emails=emails, expires_in_sec=ttl,
            )
        if minted is None:
            log_event(
                "transcript_share_mint_failed", audience="system", level="warning",
                span="meetings.transcript.share", user_id=user_id,
                meeting_id=f"{platform}/{native_meeting_id}",
                fields={"mode": mode, "reason": "no meeting addressed by this (platform, native) pair"},
            )
            raise HTTPException(status_code=404, detail=f"Meeting not found for {platform}/{native_meeting_id}")
        log_event("transcript_share_minted", audience="user", span="meetings.transcript.share",
                  user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
                  fields={"mode": mode, "by": "pair"})
        return JSONResponse(content=minted)

    # --- POST /transcripts/share/accept → redeem a transcript share token (any authenticated user) →
    # subscribe access to that meeting's live feed. Token carries the meeting; NO workspace. ---
    @router.post("/transcripts/share/accept")
    async def accept_transcript_share(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_email: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        token = str(payload.get("token", "")).strip() if isinstance(payload, dict) else ""
        if not token:
            raise HTTPException(status_code=422, detail="'token' is required")
        result = await store.redeem_transcript_share(user_id, x_user_email, token)
        if result is None:
            raise HTTPException(status_code=404, detail="invalid or unknown share token")
        if result.get("error"):
            code = 403 if result["error"] in ("not_allowed", "revoked", "expired") else 400
            raise HTTPException(status_code=code, detail=result["error"])
        log_event("transcript_share_accepted", audience="user", span="meetings.transcript.accept",
                  user_id=user_id, meeting_id=str(result.get("meeting_id")), fields={})
        return JSONResponse(content=result)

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
        user_id = _resolve_user_id(x_user_id)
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
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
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
        user_id = _resolve_user_id(x_user_id)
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
        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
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

    # --- PUT /meetings/{platform}/{native_meeting_id}/intent → set the USER-owned INTENT status.
    # The user dropdown is the source of truth for the pre-FSM states `idle` / `scheduled`. Writes
    # meetings.status to `idle`|`scheduled` ONLY; rejects (422) any FSM-owned value. For `scheduled`
    # with `at`, the ISO8601 time is stamped into meeting.data['scheduled_at'] (scheduler wiring is a
    # later track). A meeting that is not a plan (a bot owns it, or it ended) is 409. Owner-scoped. On a genuine change, publishes the flat frame to u:{user_id}:meetings.
    @router.put("/meetings/{platform}/{native_meeting_id}/intent")
    async def set_intent(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")
        intent = payload.get("intent")
        if not isinstance(intent, str) or not intent.strip():
            raise HTTPException(status_code=422, detail="'intent' is required")
        intent = intent.strip()
        if intent in _FSM_OWNED_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=f"'{intent}' is FSM-owned and cannot be set as an intent",
            )
        if intent not in _INTENT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail="'intent' must be one of: idle, scheduled",
            )
        scheduled_at = payload.get("at")
        if scheduled_at is not None and not isinstance(scheduled_at, str):
            raise HTTPException(status_code=422, detail="'at' must be an ISO8601 string")
        if intent == "scheduled" and not scheduled_at:
            raise HTTPException(status_code=422, detail="'at' is required when intent is 'scheduled'")

        meeting_id = await _selected_row(user_id, platform, native_meeting_id, meeting_id)
        result = await store.set_intent(
            user_id, platform, native_meeting_id, intent, scheduled_at=scheduled_at, meeting_id=meeting_id
        )
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        if result.get("error") == "conflict":
            ended = result.get("status") in ("completed", "failed")
            raise HTTPException(
                status_code=409,
                detail=("This meeting has ended. Plan a new one with POST /meetings." if ended else
                        "The bot is leaving this meeting." if result.get("status") == "stopping" else
                        "A bot is on this meeting. Stop it with "
                        f"DELETE /bots/{platform}/{native_meeting_id}."),
            )
        log_event(
            "meeting_intent_set", audience="user", span="meetings.intent.set",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"intent": intent, "scheduled_at": result.get("scheduled_at"),
                    "changed": result.get("changed")},
        )
        # Echo over WS — but ONLY on a genuine change (idempotent PUT to the current state does NOT
        # re-publish, mirroring the FSM's no_op discipline so reconnect storms don't fan out).
        if result.get("changed"):
            await publish_user_meeting_status(
                redis,
                user_id=user_id,
                meeting_id=result.get("id"),
                native_id=native_meeting_id,
                status=intent,
                when=result.get("scheduled_at"),
                log_event=log_event,
            )
        return JSONResponse(content={
            "meeting_id": result.get("id"),
            "status": intent,
            "scheduled_at": result.get("scheduled_at"),
        })

    # --- POST /ws/authorize-subscribe → the gateway /ws authorizer hop ---
    @router.post("/ws/authorize-subscribe")
    async def ws_authorize_subscribe(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        user_id = _resolve_user_id(x_user_id)
        # Lane A: the gateway-injected set of shared workspaces the caller is a member of — authorizes a
        # subscribe to any meeting BOUND to one of them (not just meetings they own). Comma-separated ids.
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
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
            meeting_id = await store.authorize_subscribe(user_id, platform_value, native_id, member_workspaces)
            if meeting_id is None:
                errors.append(f"meetings[{idx}] not authorized or not found for user")
                continue
            authorized.append({
                "platform": platform_value,
                "native_id": native_id,
                "user_id": str(user_id),
                "meeting_id": str(meeting_id),
            })

        log_event(
            "ws_subscribe_authorized",
            audience="system",
            span="ws.authorize_subscribe",
            user_id=user_id,
            fields={"authorized": len(authorized), "errors": len(errors)},
        )
        return JSONResponse(content={"authorized": authorized, "errors": errors, "user_id": user_id})

    async def complete_deferred_delete(user_id: int, meeting_id: int) -> Optional[dict]:
        """Called when a meeting's lifecycle ends: finish a deletion the person asked for while its
        bot was still running. Nothing happens for a meeting nobody asked to delete."""
        if not await store.delete_when_ended_requested(user_id, meeting_id):
            return None
        return await _apply_meeting_delete(user_id, meeting_id, may_defer=False)

    router.erase_meeting = _apply_meeting_delete
    router.complete_deferred_delete = complete_deferred_delete   # type: ignore[attr-defined]
    return router


def create_app(
    store: TranscriptStore,
    redis: RedisBus,
    *,
    log_event: Callable[..., dict] = _default_log_event,
    trace_middleware: type = _DefaultTraceMiddleware,
    calendar_sync_now: Optional[Callable] = None,
    calendar_sync_status: Optional[Callable] = None,
    reader_email: Optional[Callable] = None,
) -> FastAPI:
    """Build the STANDALONE collector FastAPI app over the injected ports.

    Used by the gateway conformance harness + this module's own tests (it is no longer a
    separately-deployed service — the unified ``vexa_meeting_api.app.create_app`` mounts
    ``build_router`` instead, and exposes the one shared ``/health``). Keeping ``create_app``
    means those harnesses keep driving the SAME shipped handlers.

    ``store`` — read transcripts / list meetings / authorize subscribe / append segments.
    ``redis`` — the segment-ingestion bus (consumed by ``ingest`` / ``consume_segments``).
    ``log_event`` / ``trace_middleware`` — the lane's logevent.v1 emitter (injectable so the
    in-process conformance chain binds the gateway's shared contextvars).
    """
    app = FastAPI(title="Vexa Transcription Collector")
    # The hop: read the gateway-forwarded X-Trace-Id and bind it (logevent.v1 trace_id).
    app.add_middleware(trace_middleware)

    # --- liveness probe (gate:health): the collector process is up. No auth, no store call. ---
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "transcription-collector"}

    app.include_router(build_router(store, redis, log_event=log_event,
                                    calendar_sync_now=calendar_sync_now,
                                    calendar_sync_status=calendar_sync_status, reader_email=reader_email))
    return app
