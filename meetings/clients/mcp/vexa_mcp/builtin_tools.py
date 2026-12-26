"""The built-in tools: each a thin route whose operation id is the tool's name.

Every tool is one or two calls to the gateway with the caller's own key. The tools of a domain are not here:
its manifest declares them (`register.py`)."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Query

from .gateway import Gateway
from .link_parser import ParseMeetingLinkResponse, parse_meeting_url
from .paths import path_segment
from .tool_models import (_DB_ID_DESC, _DELETE_ASKED_DESC, _DELETE_REFUSED, _ID_DESC, _LEGACY_ID_DESC,
                          _LEGACY_PLATFORM_DESC, _PLATFORM_DESC, _PLATFORM_FILTER_DESC, VALID_PLATFORMS, AnnotateMeeting,
                          OpenBrowserSession, ParseMeetingLinkRequest, RequestMeetingBot, SpeakInMeeting,
                          UpdateBotConfig, VerifyBotAccount)

#: The most segments one transcript answer carries (see the paging note in the tool).
TRANSCRIPT_PAGE = 200


#: How long the lookup after a refused request waits: the tool answers at most this long after the
#: request itself has answered.
LOOKUP_TIMEOUT_S = 10.0

#: The meeting statuses in which a bot is in the meeting or on its way in (meeting-api's running statuses,
#: without ``stopping``: that bot is leaving).
BOT_IN_MEETING_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "needs_help", "needs_human_help", "active",
})

#: A bot the person asked for that waits for a free place: meeting-api refuses a second request for
#: its meeting as it does for a running one.
BOT_WAITING_STATUSES = frozenset({"queued"})


def first_unfinished(segments: list) -> int:
    """The index of the first line still being spoken, or the count when every line is finished. Several
    unfinished lines can become one, so what stands after the first of them still moves. One without words, or
    one whose finished line is there already, counts too: it leaves the list, and a position after it would
    skip a line."""
    return next((i for i, seg in enumerate(segments)
                 if isinstance(seg, dict) and seg.get("completed") is False and seg.get("source") != "chat"),
                len(segments))


def with_meeting_refs(result: Any) -> Any:
    """Each meeting carries its FULL REFERENCE, ``ref: [[meeting:<id>]]``: many meetings
    share a title, so every meeting is named by a full reference. The agent copies it into
    its reply, where it renders as a badge with the meeting's time; the id is never read out."""
    rows = result.get("meetings") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        return result
    for m in rows:
        if isinstance(m, dict) and m.get("id") is not None and "ref" not in m:
            # ONE FORMAT, NO NAME INSIDE: the badge resolves the title for whoever reads it
            m["ref"] = f"[[meeting:{m['id']}]]"
    return result


def _validate_platform(tool: str, platform: Optional[str], *,
                       omitted: str = "Omit `platform` to search every platform.") -> Optional[str]:
    """Reject an unknown platform loudly rather than filtering everything away."""
    if platform is None or platform in VALID_PLATFORMS:
        return platform
    raise HTTPException(
        status_code=422,
        detail=(
            f"{tool}: unknown platform {platform!r}. Valid values: "
            f"{', '.join(VALID_PLATFORMS)}. {omitted}"
        ),
    )


def _resolve_identity(
    tool: str,
    platform: Optional[str],
    native_meeting_id: Optional[str],
    legacy_platform: Optional[str],
    legacy_id: Optional[str],
    *,
    accepts_db_id: bool = False,
) -> tuple[str, str]:
    """Accept the canonical names or the deprecated aliases; fail with a message you can act on.

    Only reached when no `meeting_db_id` was supplied, so on the tools that take one the refusal
    names it too — a caller looking at a row they already hold should be told the shortest way in.

    The pair is returned AS SENT (it is echoed back to the caller); every URL that carries it puts
    each half through `path_segment`. The platform is one of `VALID_PLATFORMS` or a refusal.
    """
    mid = (native_meeting_id or legacy_id or "").strip()
    plat = (platform or legacy_platform or "google_meet").strip()
    if not mid:
        also = (" Or pass `meeting_db_id` — the exact row id every tool returns, which addresses "
                "ONE meeting rather than the newest one in a room." if accepts_db_id else "")
        raise HTTPException(
            status_code=422,
            detail=(
                f"{tool}: missing the meeting id. Pass `native_meeting_id` (the field "
                f"request_meeting_bot / list_meetings / parse_meeting_link return), optionally "
                f"with `platform`.{also} Received: native_meeting_id=None, meeting_id=None."
            ),
        )
    _validate_platform(tool, plat, omitted="Omit `platform` for google_meet.")
    return plat, mid


def _room(platform: str, native_meeting_id: str) -> str:
    """The `{platform}/{native_meeting_id}` part of a gateway path — each half ONE segment."""
    return f"{path_segment(platform)}/{path_segment(native_meeting_id)}"


def register(app: FastAPI, gateway: Gateway, get_api_key) -> None:
    """Register the built-in tools on `app`."""
    make_request, base_url = gateway.request, gateway.base_url

    @app.post("/parse-meeting-link", operation_id="parse_meeting_link", response_model=ParseMeetingLinkResponse)
    async def parse_meeting_link(
        data: ParseMeetingLinkRequest,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Parse a meeting URL into platform/native_meeting_id/passcode.

        This is useful for agents: users can paste the full meeting URL, and Vexa will extract the
        exact fields needed by the REST API.
        """
        _ = api_key  # Auth required for MCP usage, even though parsing doesn't call the gateway.
        return parse_meeting_url(data.meeting_url).model_dump()

    @app.post("/request-meeting-bot", operation_id="request_meeting_bot")
    async def request_meeting_bot(
        data: RequestMeetingBot,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Request a Vexa bot to join a meeting for transcription.

        Provide meeting_url OR native_meeting_id (+ platform, + passcode for Teams).
        Note: after a successful request, it typically takes about 10 seconds for the bot to join.
        Sent from a chat, that chat is the meeting's chat: its live transcript, the post-meeting
        notes and proposals come there, not to a separate meeting chat.
        """
        url = f"{base_url}/bots"
        payload = data.model_dump(exclude_none=True)
        meeting_url = payload.pop("meeting_url", None)
        if meeting_url:
            parsed = parse_meeting_url(meeting_url)
            payload["platform"] = parsed.platform
            payload["native_meeting_id"] = parsed.native_meeting_id
            # Only set passcode from URL if caller didn't explicitly pass one.
            payload.setdefault("passcode", parsed.passcode)
            # Forward raw URL for long Teams legacy links.
            if parsed.meeting_url:
                payload["meeting_url"] = parsed.meeting_url
            elif parsed.platform == "zoom":
                # A Zoom join URL carries its host (us05web.zoom.us, a hosted front door such as
                # zoom-lfx…), so meeting-api cannot construct one from the id and REFUSES a zoom
                # request without meeting_url (bots/spawn/request_target.py → 422). The parser keeps
                # meeting_url only for long Teams links and Jitsi; for Zoom, forward the caller's
                # URL verbatim (#1630 — prod 2026-09-06: every Zoom request from an agent 422'd).
                payload["meeting_url"] = meeting_url
            # Forward enterprise hostname for short Teams links.
            if parsed.teams_base_host:
                payload["teams_base_host"] = parsed.teams_base_host
        try:
            return await make_request("POST", url, api_key, payload)
        except HTTPException as e:
            # A 409 is a bot already in this meeting or waiting for it, or another refusal (a stop
            # that wins, a stored sign-in busy elsewhere). Its detail always goes back;
            # `already_exists` and the meeting only when a bot runs in it or waits for it, `refused`
            # otherwise.
            if e.status_code == 409:
                platform = payload.get("platform")
                native = payload.get("native_meeting_id")
                detail = getattr(e, "detail", None)
                meetings = await make_request("GET", f"{base_url}/meetings", api_key, params={"platform": platform},
                                              timeout=LOOKUP_TIMEOUT_S)
                rows = meetings.get("meetings") if isinstance(meetings, dict) else None
                for m in rows if isinstance(rows, list) else []:
                    if (isinstance(m, dict) and m.get("platform") == platform and m.get("native_meeting_id") == native
                            and m.get("status") in BOT_IN_MEETING_STATUSES | BOT_WAITING_STATUSES):
                        return {"status": "already_exists", "detail": detail, "meeting": m}
                return {"status": "refused", "detail": detail}
            raise

    # `get_bot_status` and `get_recording` are meetings' own tools now (meetings/meeting-api/mcp.tools.v1.json,
    # assembled below): each is exactly one meeting-api route.

    @app.put("/bot-config", operation_id="update_bot_config")
    async def update_bot_config(
        data: UpdateBotConfig,
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        meeting_id: Optional[str] = Query(None, deprecated=True, description=_LEGACY_ID_DESC),
        meeting_platform: Optional[str] = Query(None, deprecated=True, description=_LEGACY_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Change the transcription language of a running bot, from its next few seconds of speech.
        The body replaces the current setting (both fields null = auto-detect). Allowed for the
        meeting's owner and for an owner or contributor of its workspace; 409 means the bot is not
        in the meeting yet — retry once it is.
        Identify the meeting with `platform` + `native_meeting_id` — the exact field names
        request_meeting_bot, list_meetings and parse_meeting_link hand back.
        """
        plat, mid = _resolve_identity(
            "update_bot_config", platform, native_meeting_id, meeting_platform, meeting_id
        )
        return await make_request("PUT", f"{base_url}/bots/{_room(plat, mid)}/config", api_key,
                                  data.model_dump())

    @app.delete("/bot", operation_id="stop_bot")
    async def stop_bot(
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        meeting_id: Optional[str] = Query(None, deprecated=True, description=_LEGACY_ID_DESC),
        meeting_platform: Optional[str] = Query(None, deprecated=True, description=_LEGACY_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Remove an active bot from a meeting.
        Identify the meeting with `platform` + `native_meeting_id` — the exact field names
        request_meeting_bot, list_meetings and parse_meeting_link hand back.
        """
        plat, mid = _resolve_identity("stop_bot", platform, native_meeting_id, meeting_platform, meeting_id)
        return await make_request("DELETE", f"{base_url}/bots/{_room(plat, mid)}", api_key)

    @app.get("/meetings", operation_id="list_meetings")
    async def list_meetings(
        limit: Optional[int] = Query(20, ge=1, le=100, description="Max meetings to return (default 20)"),
        offset: Optional[int] = Query(0, ge=0, description="Number of meetings to skip"),
        status: Optional[str] = Query(None, description="Filter by status: active, completed, failed"),
        platform: Optional[str] = Query(None, description=_PLATFORM_FILTER_DESC),
        metadata_filter: Optional[str] = Query(
            None,
            description=(
                'JSON object — return only meetings whose metadata (set via annotate_meeting) '
                'CONTAINS it, e.g. {"crm_deal":"acme-42"}. Extra keys on the meeting still match. '
                "Filtered in the database, so this searches your whole history, not just one page."
            ),
        ),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        List meetings associated with your API key (pagination + status/platform/metadata filters).

        `metadata_filter` is what makes this a query rather than a log: meetings you annotated with
        annotate_meeting can be found again by the values you put on them.
        """
        _validate_platform("list_meetings", platform)
        params: Dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset
        if status:
            params["status"] = status
        if platform:
            params["platform"] = platform
        if metadata_filter:
            # Validate here so a malformed filter is a clear tool error rather than a gateway 422
            # the agent has to decode. A filter that silently failed to apply would be worse than
            # an error: the agent would read a full unfiltered list as "these all match".
            try:
                parsed = json.loads(metadata_filter)
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=422,
                    detail="list_meetings: 'metadata_filter' must be a JSON object string, e.g. {\"crm_deal\":\"acme-42\"}",
                )
            if not isinstance(parsed, dict):
                raise HTTPException(
                    status_code=422,
                    detail="list_meetings: 'metadata_filter' must be a JSON OBJECT, not a bare value or array.",
                )
            params["metadata"] = metadata_filter
        return with_meeting_refs(await make_request("GET", f"{base_url}/meetings", api_key, params=params or None))

    @app.get("/meeting-transcript", operation_id="get_meeting_transcript")
    async def get_meeting_transcript(
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        meeting_db_id: Optional[int] = Query(None, description=_DB_ID_DESC),
        since_index: Optional[int] = Query(
            None,
            ge=0,
            description=(
                "Return only segments at or after this index. Pass the `next_index` from your "
                "previous call to follow a live meeting without re-reading what you already have. "
                "It never passes a line still being spoken, so it can stand still or be lower than before."
            ),
        ),
        limit: Optional[int] = Query(
            None,
            ge=1,
            le=TRANSCRIPT_PAGE,
            description=(
                f"Most segments to return in this page (1-{TRANSCRIPT_PAGE}, default "
                f"{TRANSCRIPT_PAGE}). Ask for a small page when you only need part of a long "
                "meeting; `has_more` and `next_index` tell you how to get the rest."
            ),
        ),
        until_index: Optional[int] = Query(
            None,
            ge=0,
            description=(
                "Stop before this segment index (exclusive upper bound). With `since_index` it "
                "reads one fixed range, e.g. since_index=100&until_index=150."
            ),
        ),
        meeting_id: Optional[str] = Query(None, deprecated=True, description=_LEGACY_ID_DESC),
        meeting_platform: Optional[str] = Query(None, deprecated=True, description=_LEGACY_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Get the transcript for a meeting (segments with speaker, timestamp, text). Works DURING the
        meeting as well as after — poll it to follow a live one.

        Identify the meeting with `platform` + `native_meeting_id` — the exact field names
        request_meeting_bot, list_meetings and parse_meeting_link hand back — or with
        `meeting_db_id` for ONE exact past meeting. The pair names the ROOM, so on a recurring
        link it returns the session a bot is in now, or else the NEWEST one held there;
        `meeting_db_id` never moves.

        To follow a live meeting cheaply, pass `since_index` = the `next_index` from your previous
        call; you get only what has been said since, instead of the whole transcript every time.
        A line with `completed: false` is still being spoken: its words change, and several such
        lines can become one. `next_index` stops at the first of them, so that line and what follows
        it come again in the next answer; take their words from there.

        Paging: one answer carries at most `limit` segments (default and maximum 200) from
        `since_index` up to, not including, `until_index`. `has_more` is true when the range you
        asked for continues past this page; call again with since_index=`next_index` (same
        `until_index`) to get the rest. `complete` is true only when you have reached the end of
        the whole transcript. Never summarise from a page while `has_more` or `complete` says
        there is more.
        """
        if since_index is not None and until_index is not None and until_index < since_index:
            raise HTTPException(
                status_code=422,
                detail=(f"get_meeting_transcript: until_index ({until_index}) is before "
                        f"since_index ({since_index}); until_index is an exclusive upper bound."),
            )
        if meeting_db_id is not None:
            url = f"{base_url}/transcripts/by-id/{path_segment(meeting_db_id)}"
        else:
            plat, mid = _resolve_identity(
                "get_meeting_transcript", platform, native_meeting_id, meeting_platform,
                meeting_id, accepts_db_id=True,
            )
            url = f"{base_url}/transcripts/{_room(plat, mid)}"
        result = await make_request("GET", url, api_key)

        # The cursor is applied here rather than at the gateway: the scarce resource is the
        # CALLER's context window, not the hop to meeting-api. `total_segments`/`next_index` are
        # always reported against the full transcript so a caller can tell "nothing new" from
        # "nothing at all", and can resume after dropping its own state.
        if isinstance(result, dict):
            key = "segments" if isinstance(result.get("segments"), list) else (
                "transcripts" if isinstance(result.get("transcripts"), list) else None
            )
            if key:
                segments = result[key]
                total = len(segments)
                start = min(since_index, total) if since_index is not None else 0
                stop = min(until_index, total) if until_index is not None else total
                page = limit if limit is not None else TRANSCRIPT_PAGE
                # ONE PAGE AT A TIME (a real call, 2026-10-14): a 538-segment transcript in one
                # answer was cut by the caller's harness, and the notes written from it stopped
                # half way and said "not discussed" about what was said after the cut. A page is
                # at most `limit` (default TRANSCRIPT_PAGE) segments, ending no later than
                # `until_index`; `next_index` is where the next page starts.
                # A line still being spoken is given but not passed: when several of them become one
                # finished line the list gets shorter, and a position after them would skip lines. The
                # same right after the meeting: its last lines can change until they are stored.
                end = min(stop, start + page)
                has_more = end < stop
                next_index = min(end, first_unfinished(segments))
                if has_more and next_index <= start:
                    next_index = end      # paging goes on; the last page leads back to that line
                result = {**result, key: segments[start:end], "total_segments": total,
                          "next_index": next_index, "has_more": has_more, "complete": end >= total}
                if has_more:
                    bound = f"&until_index={until_index}" if until_index is not None else ""
                    result["note"] = (
                        f"Segments {start}-{end - 1} of {total}. This is NOT the whole "
                        f"{'range you asked for' if until_index is not None else 'transcript'}: "
                        f"call again with since_index={next_index}{bound} until has_more is false before "
                        "you summarise it, and never say something was not discussed from a part "
                        "of it.")
                if since_index is not None:
                    result["since_index"] = start
                if until_index is not None:
                    result["until_index"] = stop
                if limit is not None or has_more:
                    result["limit"] = page
        return result

    @app.get("/transcript-search", operation_id="search_transcripts")
    async def search_transcripts(
        q: str = Query(..., min_length=1, description=(
            'What was said. Supports "quoted phrases", `or`, and `-excluded` terms. '
            "Malformed input never errors, so you can pass a user's words through as-is."
        )),
        limit: int = Query(20, ge=1, le=100, description="Max hits (default 20)."),
        offset: int = Query(0, ge=0),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        native_meeting_id: Optional[str] = Query(
            None, description="Restrict the search to ONE ROOM — every session held on that "
                              "link. " + _ID_DESC
        ),
        meeting_db_id: Optional[int] = Query(
            None, description="Restrict the search to ONE exact meeting. " + _DB_ID_DESC
        ),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Search what was SAID across your meetings. Use this instead of pulling transcripts and
        reading them — it returns ranked snippets, not whole transcripts.

        Each hit carries the meeting's `platform` + `native_meeting_id`, the speaker, the
        timestamp, and a snippet with the match wrapped in <mark> tags. Feed those identity fields
        straight into get_meeting_transcript when you need the full context around a hit.

        This is lexical search with stemming, not semantic: "renewal" finds "renewals" but will
        NOT find "extend the contract". Search the words people actually said.

        Related but different: list_meetings(metadata_filter=...) finds meetings you TAGGED;
        this finds meetings where something was SAID.
        """
        _validate_platform("search_transcripts", platform)
        params: Dict[str, Any] = {"q": q, "limit": limit, "offset": offset}
        if platform:
            params["platform"] = platform
        if native_meeting_id:
            params["native_meeting_id"] = native_meeting_id
        if meeting_db_id is not None:
            # Sent under the REST spelling. The row id travels as `meeting_db_id` on every tool
            # surface precisely so it can never be confused with the platform's string id.
            params["meeting_id"] = meeting_db_id
        return await make_request("GET", f"{base_url}/transcripts/search", api_key, params=params)

    # --- annotations: the caller's OWN description of a meeting -----------------------------
    # This is the join key between a Vexa meeting and everything else the agent knows. Without it
    # an agent can read a transcript and can do nothing with the fact afterwards: there is nowhere
    # to record that this meeting is the Acme renewal, nowhere to keep its own summary, and so no
    # way to find the meeting again by anything other than its platform id.
    @app.post("/meeting-annotate", operation_id="annotate_meeting")
    async def annotate_meeting(
        data: AnnotateMeeting,
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        meeting_db_id: Optional[int] = Query(None, description=_DB_ID_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Set the meeting's title and/or attach arbitrary metadata to it. Works DURING a live meeting
        and after it has ended.

        To annotate ONE PAST meeting, pass `meeting_db_id`. `platform` + `native_meeting_id` name
        the ROOM, and a recurring link is the same room every week, so the pair always writes to
        the NEWEST meeting held there — which is not the one you just read if you read an older
        one.

        `metadata` is your own JSON — a CRM id, a ticket, tags, your own summary, anything.
        It always MERGES key-wise, and sending a key as null deletes exactly that key. You can
        only ever affect keys you name: other agents and the human may have written annotations
        here that you cannot see, and nothing you send can destroy them.

        Find these meetings again with
        `list_meetings(metadata_filter='{"your_key":"your_value"}')` — note the filter is a JSON
        STRING, not an object.
        """
        plat = mid = None
        if meeting_db_id is not None:
            url = f"{base_url}/meetings/{path_segment(meeting_db_id)}/annotate"
        else:
            plat, mid = _resolve_identity("annotate_meeting", platform, native_meeting_id,
                                          None, None, accepts_db_id=True)
            url = f"{base_url}/meetings/{_room(plat, mid)}/annotate"
        body: Dict[str, Any] = {}
        if data.title is not None:
            body["title"] = data.title
        if data.metadata is not None:
            body["metadata"] = data.metadata
        row = await make_request("POST", url, api_key, body)

        # Return WHAT WAS WRITTEN, not the whole meeting row. Annotating is a small write to one
        # field; the full row carries object-storage paths, a playback URL and a reference to a
        # ~69 MB audio artifact, none of which the caller asked for and all of which land in a
        # calling model's context. Read paths still serve the full row — this trims the WRITE's
        # echo, which is the one place nobody requested any of it.
        if not isinstance(row, dict):
            return row
        row_data = row.get("data") if isinstance(row.get("data"), dict) else {}
        return {
            # The row's own identity, falling back to what was asked for. When the caller
            # addressed by db id there is no pair to fall back TO, so the row is the only source —
            # which is the right way round: it is what was actually written.
            "platform": row.get("platform", plat),
            "native_meeting_id": row.get("native_meeting_id", mid),
            "meeting_db_id": row.get("id", meeting_db_id),
            "status": row.get("status"),
            "title": row_data.get("title"),
            "metadata": row_data.get("metadata", {}),
        }

    # --- the interactive bot: our bot TALKS and reads the room ------------------------------
    # No notetaker MCP exposes this, because no notetaker has it: their bot is a recorder. Ours is
    # a participant, so an agent connected here can answer a question out loud in the meeting it is
    # listening to. These wrap gateway routes that already exist and were simply unreachable.
    @app.post("/meeting-speak", operation_id="speak_in_meeting")
    async def speak_in_meeting(
        data: SpeakInMeeting,
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        SPEAK OUT LOUD in a live meeting through the Vexa bot. Everyone in the meeting hears it.

        This is an irreversible, human-visible action in a real conversation — never call it to
        test, to acknowledge, or on your own initiative. Say something only when the person you are
        working for has asked you to say that thing.
        """
        plat, mid = _resolve_identity("speak_in_meeting", platform, native_meeting_id, None, None)
        return await make_request(
            "POST", f"{base_url}/bots/{_room(plat, mid)}/speak", api_key, data.model_dump(exclude_none=True)
        )

    @app.get("/meeting-chat", operation_id="get_meeting_chat")
    async def get_meeting_chat(
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Read the meeting's in-call chat messages. Complements the transcript: links, spellings and
        side comments land in chat and are never spoken aloud.
        """
        plat, mid = _resolve_identity("get_meeting_chat", platform, native_meeting_id, None, None)
        return await make_request("GET", f"{base_url}/bots/{_room(plat, mid)}/chat", api_key)

    @app.get("/meeting", operation_id="get_meeting")
    async def get_meeting(
        meeting_db_id: int = Query(
            ..., ge=1,
            description="The meeting's row id — `id` on a list_meetings row, `meeting_db_id` elsewhere.",
        ),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Everything known about ONE meeting: status, start and end times, title, how it ended
        (`completion_reason`), its link and the metadata annotate_meeting put on it.
        Wraps: GET /meetings/{meeting_id}
        """
        return await make_request("GET", f"{base_url}/meetings/{path_segment(meeting_db_id)}", api_key)

    @app.delete("/meeting", operation_id="delete_meeting")
    async def delete_meeting(
        meeting_db_id: int = Query(
            ..., ge=1,
            description="The meeting's row id — `id` on a list_meetings row, `meeting_db_id` elsewhere.",
        ),
        asked_by_a_human: bool = Query(..., description=_DELETE_ASKED_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        DELETE ONE meeting — its transcript and recordings with it. Irreversible: call it only when
        the person you work for asked you to delete THIS meeting, never to tidy up on your own.
        A worker running without its person present is refused by the meeting service itself.
        If its bot is still in the meeting or finishing, the bot is asked to leave and the meeting is
        deleted when it ends: the answer then says scheduled, not deleted.
        Wraps: DELETE /meetings/{meeting_id}
        """
        if asked_by_a_human is not True:
            raise HTTPException(status_code=422, detail=_DELETE_REFUSED)
        r = await make_request("DELETE", f"{base_url}/meetings/{path_segment(meeting_db_id)}", api_key)
        if isinstance(r, dict) and r.get("status") == "deletion_scheduled":
            return {"deleted": False, "scheduled": True, "meeting_db_id": meeting_db_id, "detail": r.get("detail")}
        return {"deleted": True, "meeting_db_id": meeting_db_id}

    @app.get("/meeting-participants", operation_id="get_meeting_participants")
    async def get_meeting_participants(
        native_meeting_id: Optional[str] = Query(None, description=_ID_DESC),
        platform: Optional[str] = Query(None, description=_PLATFORM_DESC),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Who was in the meeting, as the bot saw them.
        Wraps: GET /meetings/{platform}/{native_meeting_id}/participants
        """
        plat, mid = _resolve_identity("get_meeting_participants", platform, native_meeting_id, None, None)
        return await make_request("GET", f"{base_url}/meetings/{_room(plat, mid)}/participants", api_key)

    @app.get("/recordings", operation_id="list_recordings")
    async def list_recordings(
        limit: int = Query(50, ge=1, le=200, description="Max recordings to return (default 50)."),
        offset: int = Query(0, ge=0, description="Number of recordings to skip."),
        meeting_db_id: Optional[int] = Query(
            None, description="Only this meeting's recordings (the `meeting_db_id` other tools return)."
        ),
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        List the authenticated user's recordings, NEWEST FIRST, one page at a time.
        Wraps: GET /recordings

        Rows are summaries — id, meeting_id, status, timestamps, duration and the playback URL.
        Call get_recording(recording_id) for one recording's full media-file detail.
        """
        params: Dict[str, Any] = {"limit": limit, "offset": offset}
        if meeting_db_id is not None:
            params["meeting_id"] = meeting_db_id
        return await make_request("GET", f"{base_url}/recordings", api_key, params=params)

    # --- bot accounts (ADR-0049): a meeting bot that joins signed in, as a saved account -------
    # The person signs in THEMSELVES, in a live browser view the client opens from the session this
    # returns; no tool here ever takes or types a password.
    @app.post("/browser-session", operation_id="browser_session_open")
    async def browser_session_open(
        data: OpenBrowserSession,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Open a live browser in which the person signs a bot account in to Google, Microsoft or Zoom.

        Use it when a meeting only admits signed-in users, when the person asks to set up a
        signed-in bot, or when bot_accounts_list shows an account as 'signed_out' (pass its
        `account_id` to sign it in again). The person types their own credentials in the live view;
        you never ask for, receive or type a password, and you never try to drive the sign-in.

        Call it only when the client you run in shows the live view itself. Otherwise do not call
        it: send the person to the "Bot accounts" page of the Vexa dashboard, which starts the
        sign-in and shows the browser. A person has one open browser at a time, so a session
        opened here and not shown would make the dashboard refuse theirs until it ends.

        The result carries `ui_action: "open_browser_session"` and the session fields
        (`session_id`, `vnc_password`, `platform`, `view_path`, `ws_path`, `expires_at`): the
        client opens the live view from them. Tell the person a browser window has opened for them
        to sign in. When they are done the account is saved; call bot_accounts_list to see it, then
        pass its `id` as `bot_account` to request_meeting_bot.
        """
        result = await make_request("POST", f"{base_url}/bot-accounts/sessions", api_key,
                                    data.model_dump(exclude_none=True))
        out = dict(result) if isinstance(result, dict) else {"session": result}
        out["ui_action"] = "open_browser_session"
        return out

    @app.get("/bot-accounts", operation_id="bot_accounts_list")
    async def bot_accounts_list(api_key: str = Depends(get_api_key)) -> Dict[str, Any]:
        """
        List the signed-in bot accounts this person can send to meetings: their own and the
        company's. Wraps: GET /bot-accounts

        Each account has `id`, `platform` (google | microsoft | zoom), `display_name`, `owner`,
        `state` ('ok' or 'signed_out'), `verified_at`, `usable` (whether this person may send it)
        and `mine`. Pass a usable account's `id` as `bot_account` to request_meeting_bot. A
        'signed_out' account needs the person to sign in again: browser_session_open with its
        `account_id`.
        """
        return await make_request("GET", f"{base_url}/bot-accounts", api_key)

    @app.post("/bot-account-verify", operation_id="bot_account_verify")
    async def bot_account_verify(
        data: VerifyBotAccount,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Check that a saved bot account is still signed in. Wraps: POST /bot-accounts/{account_id}/verify

        The check runs in the background and answers `{account_id, check_id, status: "checking"}`
        at once; call bot_accounts_list after a minute or so to read the account's new `state` and
        `verified_at`. Use it before relying on an account that has not been verified recently.
        """
        return await make_request(
            "POST", f"{base_url}/bot-accounts/{path_segment(data.account_id)}/verify", api_key)
