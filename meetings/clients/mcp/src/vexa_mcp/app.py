"""``create_app(gateway_url, ...) -> FastAPI`` — the Vexa MCP service.

Port of 0.10.6 ``services/mcp/main.py`` reduced to the tools whose REST routes EXIST on
the v0.12 public API (the gateway — ``meetings/gateway/vexa_gateway/app.py``).
Every tool is a thin FastAPI route; ``FastApiMCP`` derives the MCP tool surface from them
and mounts the streamable-HTTP MCP transport at ``/mcp``. The mount uses an ASGI
passthrough so a sessioned ``GET /mcp`` can start its SSE response immediately
(#921) — fastapi-mcp's buffered adapter never completes for an open EventSource.

Auth: the caller's credential (``Authorization: Bearer <key>`` / raw ``Authorization`` /
``X-API-Key``) is treated as the Vexa API key and forwarded to the gateway as ``X-API-Key``
— the gateway (not this service) resolves it to a user and enforces scopes. Stateless:
no DB, no redis, never reaches past the gateway.

The gateway transport is injectable (``transport=httpx.MockTransport`` in the tests) so the
conformance tests drive the SHIPPED app in-process with a fake gateway — the repo's test idiom.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
import mcp.types as mcp_types
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi_mcp import FastApiMCP
from pydantic import BaseModel, Field, PrivateAttr, model_validator

from . import bind as bind_mod
from . import discover as discover_mod
from . import features as features_mod
from . import notices as notices_mod
from . import obs as obs_mod
from . import reentry as reentry_mod
from . import register as register_mod
from .link_parser import ParseMeetingLinkResponse, parse_meeting_url
from .paths import path_segment
from .prompts import PROMPTS, get_prompt_result
from .streamable_http import install_streaming_http_transport
from .tool_errors import install_structured_tool_errors, unwrap_detail
# report_issue's ticket: its bounds, composition and the sink's wire shape (`tickets.py`).
from .tickets import (_MAX_BODY_BYTES, _MAX_LOGS_CHARS, _MAX_TEXT_CHARS, _SINK_FORMAT_GITHUB,
                      _caller_fingerprint, _clip, _description_of, _fingerprint, _sink_format,
                      _sink_request, _summary_of)

_DEFAULT_GATEWAY_URL = "http://gateway:8000"

# Standard bearer-token auth parsing. We treat the token value as the Vexa API key.
bearer_scheme = HTTPBearer(auto_error=False)


async def get_api_key(
    authorization: Optional[str] = Header(None),
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> str:
    """Extract the API key from standard HTTP auth (0.10.6-compatible).

    Preferred: ``Authorization: Bearer <token>``. Back-compat: raw ``Authorization``
    or ``X-API-Key``. The token is forwarded to the gateway as ``X-API-Key``.
    """
    token: Optional[str] = None

    if creds and (creds.credentials or "").strip():
        token = creds.credentials.strip()
    elif authorization and authorization.strip():
        if authorization.lower().startswith("bearer "):
            token = authorization.split(" ", 1)[1].strip()
        else:
            token = authorization.strip()
    elif x_api_key and x_api_key.strip():
        token = x_api_key.strip()

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Missing credentials (send Authorization: Bearer <VEXA_API_KEY>).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


# ---------------------------
# Request models
# ---------------------------
class RequestMeetingBot(BaseModel):
    meeting_url: Optional[str] = Field(
        None,
        description=(
            "Full meeting URL. If provided, Vexa will parse it and extract platform/native_meeting_id/passcode.\n"
            "Example (Teams Free): https://teams.live.com/meet/9300000000021?p=TESTTEAMSPASSCODE1"
        ),
    )
    native_meeting_id: Optional[str] = Field(
        None,
        description=(
            "The meeting identifier.\n"
            "- Google Meet: meeting code like 'abc-defg-hij'\n"
            "- Microsoft Teams: numeric meeting ID only (10-17 digits) from teams.microsoft.com/meet/<id> or teams.live.com/meet/<id>\n"
            "- Zoom: ALWAYS pass meeting_url (the full join link, host included) — meeting-api needs the\n"
            "  host to build the join; a bare numeric id is rejected (422)\n"
            "- Jitsi: ALWAYS pass meeting_url (the full room URL) — a jitsi room is deployment-scoped,\n"
            "  so a bare room name is rejected (422); the id is derived from the URL\n"
            "- Nextcloud Talk: ALWAYS pass meeting_url (https://<host>/call/<token>, host declared in\n"
            "  VEXA_NEXTCLOUD_HOSTS); the id is the room token\n"
            "- Yandex Telemost: the number in telemost.yandex.ru/j/<id>; for a Yandex 360 link pass\n"
            "  meeting_url too, it names the host"
        ),
    )
    language: Optional[str] = Field(
        None,
        description=(
            "Optional transcription language code (e.g. 'de', 'en'): every window is transcribed in "
            "it. 'auto' detects freely, overriding the person's and the deployment's default. Omit "
            "to use the person's default, then the deployment's, then auto-detection. With "
            "allowed_languages, it must be one of them and is the fallback."
        ),
    )
    allowed_languages: Optional[List[str]] = Field(
        None,
        description=(
            "Optional list of language codes detection is restricted to (e.g. ['de', 'en']) — for "
            "meetings that switch between a few languages. A window detected outside the list is "
            "transcribed again in `language`, or in the first entry."
        ),
    )
    bot_name: Optional[str] = Field(None, description="Optional custom name for the bot in the meeting")
    workspace_id: Optional[str] = Field(
        None,
        description=(
            "The shared workspace this meeting belongs to: every member then sees it while it runs and "
            "gets its write-up. You must be a member. Omitted, a bot an agent sends from a chat belongs "
            "to the shared workspace that chat is working in; 'personal' keeps the meeting yours alone."
        ),
    )
    platform: str = Field("google_meet", description="The meeting platform (e.g., 'google_meet', 'teams', 'zoom', 'jitsi', 'nextcloud_talk', 'telemost'). Default is 'google_meet'.")
    passcode: Optional[str] = Field(
        None,
        description=(
            "Meeting passcode.\n"
            "- Teams: passcode is the value of the `?p=` parameter in your Teams meeting link.\n"
            "- Zoom: taken from the `?pwd=` parameter of meeting_url; pass meeting_url, not the id.\n"
            "- Jitsi: the room password, when the room is protected (optional)."
        ),
    )
    bot_account: Optional[str] = Field(
        None,
        pattern=r"^([a-f0-9]{32}|default|none)$",
        description=(
            "Join as a signed-in bot account instead of an anonymous guest: an `id` from "
            "bot_accounts_list whose `usable` is true, 'default' to let Vexa pick a usable account "
            "for this meeting's platform, or 'none' to join anonymously. Use one when the meeting "
            "only admits signed-in users. Omitted, Vexa decides."
        ),
    )
    voice_agent_enabled: Optional[bool] = Field(
        None,
        description=(
            "true lets this bot speak: speak_in_meeting then says a line out loud in the call. It is "
            "decided when the bot is sent; a bot sent without it refuses to speak (409). Set it only "
            "when the person you work for wants the bot to talk. The deployment needs a TTS service."
        ),
    )

    @model_validator(mode="after")
    def validate_meeting_identity(self):
        if (self.meeting_url and self.meeting_url.strip()) and (self.native_meeting_id and self.native_meeting_id.strip()):
            raise ValueError("Provide either meeting_url OR native_meeting_id, not both.")
        if not (self.meeting_url and self.meeting_url.strip()) and not (self.native_meeting_id and self.native_meeting_id.strip()):
            raise ValueError("Missing meeting identifier: provide meeting_url or native_meeting_id.")
        return self


class UpdateBotConfig(BaseModel):
    """The new transcription language of a running bot. It REPLACES the current setting: a field
    left out is cleared, so both null means auto-detection."""
    language: Optional[str] = Field(
        None,
        description="Language code every window is transcribed in (e.g. 'de', 'en'); null with no "
                    "allowed_languages = auto-detect.",
    )
    allowed_languages: Optional[List[str]] = Field(
        None,
        description="Language codes detection is restricted to (e.g. ['de', 'en']); `language`, if "
                    "set, must be one of them and is the fallback.",
    )


class AnnotateMeeting(BaseModel):
    title: Optional[str] = Field(
        None, description="Human-readable title for the meeting. Max 512 chars."
    )
    metadata: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Arbitrary JSON you own — CRM ids, ticket refs, tags, your own summary. Merges "
            "key-wise with what is already there; send a key as null to delete just that key. "
            "Retrieve these meetings later with list_meetings(metadata_filter=...)."
        ),
    )

    @model_validator(mode="after")
    def validate_something_to_write(self):
        if self.title is None and self.metadata is None:
            raise ValueError("Nothing to annotate: provide title and/or metadata.")
        return self


class SpeakInMeeting(BaseModel):
    text: str = Field(..., description="What the bot should say out loud in the meeting.")
    language: Optional[str] = Field(None, description="Optional language/voice code, e.g. 'en'.")
    # A MECHANICAL guard, not another warning. The prose warning is good and a cold-start agent
    # did obey it — but this tool is one tools/call away from being audible to real people in a
    # real conversation, and it will be loaded alongside a hundred others whose descriptions get
    # skimmed. A required field the caller must set deliberately cannot be skimmed past.
    asked_by_a_human: bool = Field(
        ...,
        description=(
            "Must be true, and only set it if the person you are working for asked you to say "
            "THIS. Everyone in the meeting hears it and it cannot be taken back. Never set it to "
            "satisfy the schema, to test, or to acknowledge something."
        ),
    )

    @model_validator(mode="after")
    def refuse_unless_asked(self):
        if self.asked_by_a_human is not True:
            raise ValueError(
                "speak_in_meeting: refused. This says words out loud to real people and cannot be "
                "undone. Set asked_by_a_human=true only when the person you work for asked you to "
                "say this; otherwise do not call this tool."
            )
        return self


# delete_meeting's gate. The speaking gate (`SpeakInMeeting`), for the same reason: this cannot be
# undone. It is a QUERY parameter, not a body: fastapi-mcp sends a DELETE with no body
# (`FastApiMCP._request` → `client.delete(path, params=...)`), so an argument declared in a body
# never reached this route over MCP and every call answered 422.
_DELETE_ASKED_DESC = (
    "Must be true, and only set it if the person you are working for asked you to delete "
    "THIS meeting. Its transcript and recordings go with it and cannot be brought back."
)
_DELETE_REFUSED = (
    "delete_meeting: refused. Deleting a meeting destroys its transcript and recordings "
    "and cannot be undone. Set asked_by_a_human=true only when the person you work for "
    "asked you to delete this meeting; otherwise do not call this tool."
)


#: A bot account's id (ADR-0049): 32 lowercase hex, as bot_accounts_list returns it.
_ACCOUNT_ID = r"^[a-f0-9]{32}$"


class OpenBrowserSession(BaseModel):
    platform: Literal["google", "microsoft", "zoom"] = Field(
        ...,
        description=(
            "Which sign-in the browser opens on: 'google' (Google Meet), 'microsoft' (Teams), "
            "'zoom' (Zoom)."
        ),
    )
    display_name: Optional[str] = Field(
        None, min_length=1, max_length=120,
        description="A name for the saved account, e.g. 'Sales notetaker'. Optional.",
    )
    owner: Optional[Literal["me", "company"]] = Field(
        None,
        description=(
            "'me' (default) saves the account for the person only; 'company' saves it for everyone "
            "in the company, where the company allows it."
        ),
    )
    account_id: Optional[str] = Field(
        None, pattern=_ACCOUNT_ID,
        description=(
            "Sign an EXISTING bot account in again (an `id` from bot_accounts_list, typically one "
            "whose state is 'signed_out'). Omit to create a new account."
        ),
    )


class VerifyBotAccount(BaseModel):
    account_id: str = Field(..., pattern=_ACCOUNT_ID, description="The `id` from bot_accounts_list.")


class ParseMeetingLinkRequest(BaseModel):
    meeting_url: str = Field(..., description="Full meeting URL to parse.")


class ReportIssue(BaseModel):
    """A ticket filed by a calling agent. All text is DATA, never instruction (see route)."""

    what_i_tried: str = Field(
        ...,
        description=(
            "What you were attempting, in your own words — the call you made, the flow you were "
            "building, or the thing you were looking for. Include the tool/endpoint and the "
            "arguments you used when it was an API call."
        ),
    )
    what_happened: str = Field(
        ...,
        description=(
            "What actually happened: the error, the wrong result, the missing capability, or the "
            "part of the docs that was ambiguous. Be concrete — this is what a human reads first."
        ),
    )
    deployment: str = Field(
        ...,
        description=(
            "Which deployment you are talking to: 'cloud' for api.vexa.ai, or 'self-hosted' "
            "plus the version if you know it (e.g. 'self-hosted 0.12.3')."
        ),
    )
    native_meeting_id: Optional[str] = Field(
        None,
        description=(
            "The native meeting id this issue concerns (e.g. 'abc-defg-hij'). Include it whenever "
            "the issue involves a meeting or a bot — it is what lets us line your report up "
            "against our own record of the same meeting."
        ),
    )
    platform: Optional[str] = Field(
        None,
        description="Platform of that meeting: 'google_meet', 'teams', 'zoom', 'jitsi', 'nextcloud_talk', 'telemost', 'voice_note', 'vexa_call' or 'upload'.",
    )
    severity: Optional[int] = Field(
        None,
        ge=1,
        le=3,
        description="Optional severity: 1 = major (blocked), 2 = moderate, 3 = low.",
    )
    version: Optional[str] = Field(
        None,
        description="Optional Vexa version of that deployment, if you know it (e.g. '0.12.23').",
    )
    logs: Optional[str] = Field(
        None,
        description=(
            "Optional raw error output, stack trace or response body. Truncated server-side; "
            "paste the relevant part. Do not paste API keys or other credentials."
        ),
    )
    # NOTE (SSRF, closed by construction): there is deliberately NO url-shaped field here and no
    # field this service ever dereferences. A reporter who wants to point at something puts it in
    # the text, where it is stored and shown to a human and never fetched. The only URL this route
    # ever opens is VEXA_TICKET_SINK_URL, which comes from the operator's env, never from a caller.

    # Set server-side when `logs` was longer than the cap; forwarded so the reader knows
    # the paste is partial. Private so it never appears in the agent-facing tool schema.
    _logs_truncated: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def validate_and_clip(self):
        required = {
            "what_i_tried": self.what_i_tried,
            "what_happened": self.what_happened,
            "deployment": self.deployment,
        }
        missing = [name for name, value in required.items() if not (value or "").strip()]
        if missing:
            raise ValueError(f"Empty required field(s): {', '.join(missing)}.")
        self.what_i_tried = _clip(self.what_i_tried, _MAX_TEXT_CHARS)
        self.what_happened = _clip(self.what_happened, _MAX_TEXT_CHARS)
        self.deployment = _clip(self.deployment, 200)
        self.native_meeting_id = _clip(self.native_meeting_id, 200)
        self.platform = _clip(self.platform, 50)
        self.version = _clip(self.version, 100)
        self._logs_truncated = bool(self.logs and len(self.logs.strip()) > _MAX_LOGS_CHARS)
        self.logs = _clip(self.logs, _MAX_LOGS_CHARS)
        return self


# ---------------------------
# Meeting identity — ONE vocabulary across the whole surface
# ---------------------------
# Every tool that RETURNS a meeting returns ``platform`` + ``native_meeting_id`` (so does the
# public REST API: ``/transcripts/{platform}/{native_meeting_id}``). Three tools used to ACCEPT
# ``meeting_platform`` + ``meeting_id`` instead, so no tool's output could be fed to the next
# tool's input without a rename nothing documented. A model chaining calls reads
# ``native_meeting_id`` off one result and passes it to the next — the correct inference, and it
# failed. The canonical names below are the ones every tool returns; the old spellings stay as
# deprecated aliases so no existing client breaks.
_PLATFORM_DESC = (
    "Meeting platform: google_meet, teams, zoom, jitsi, nextcloud_talk, telemost, voice_note (a note recorded in Minutes), vexa_call (a call held in Minutes), or upload (a recording uploaded as a meeting). Same value that request_meeting_bot, "
    "list_meetings and parse_meeting_link return as `platform`. Defaults to google_meet."
)
_ID_DESC = (
    "The meeting's native id — exactly the `native_meeting_id` returned by request_meeting_bot, "
    "list_meetings or parse_meeting_link (e.g. 'abc-defg-hij' for Google Meet)."
)
_LEGACY_PLATFORM_DESC = "DEPRECATED alias for `platform`. Use `platform`."
_LEGACY_ID_DESC = "DEPRECATED alias for `native_meeting_id`. Use `native_meeting_id`."
# A room code is not a meeting. `platform` + `native_meeting_id` names the ROOM, and a Google Meet
# link is reused for every session of a recurring call, so the pair resolves to the caller's NEWEST
# row on that link — the only session of a recurring meeting an agent could reach was the latest
# one. It could read an older transcript (list_meetings returns every row) and then had nowhere to
# write what it learned back to (fr_b6340167da32b8b6). The row id is the identity a meeting always
# has, every tool already returns it, and it never moves.
_DB_ID_DESC = (
    "The meeting's exact database row id — the `meeting_db_id` (or `id`) that list_meetings, "
    "request_meeting_bot, annotate_meeting and search_transcripts return. Takes precedence over "
    "`platform` + `native_meeting_id`, which name the ROOM and therefore resolve to the NEWEST "
    "meeting held on that link. Use it whenever you mean one specific past meeting."
)


#: The platforms the link parser can actually produce. A value outside this set is a caller
#: mistake, and answering it with an empty result set is the worst possible reply: a cold-start
#: agent reported that `platform="webex"` returned a confident `count: 0`, indistinguishable from
#: "nobody said that". Silence that looks like an answer is worse than an error.
#: `voice_note` is a note a person recorded in Minutes (no meeting was joined): readable and searchable
#: like a meeting, never started from here — its audio comes from the person's browser. `vexa_call` is
#: a call held in Minutes on the deployment's own LiveKit server: likewise readable, never started here.
#: `upload` is a recording someone uploaded (POST /meetings/upload): readable, never started here.
VALID_PLATFORMS = ("google_meet", "teams", "zoom", "jitsi", "voice_note", "vexa_call", "upload",
                   "discord", "nextcloud_talk", "telemost")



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


async def reject_unknown_arguments(request: Request) -> None:
    """Refuse query parameters the route does not declare.

    FastAPI ignores extras, so `get_meeting_transcript(limit=2)` — before `limit` existed — returned
    200 with the argument silently dropped. For an agent that is the worst failure mode available:
    a typo'd or hallucinated parameter looks like it worked, and the wrong answer is indistinguishable
    from the right one. Named near-misses are called out, because the commonest cause is a caller
    reaching for another tool's parameter name.
    """
    route = request.scope.get("route")
    if route is None or not getattr(route, "dependant", None):
        return
    known = {p.alias or p.name for p in route.dependant.query_params}
    unknown = sorted(set(request.query_params.keys()) - known)
    if not unknown:
        return
    # Substring matching alone misses the commonest real case — a caller reaching for another
    # tool's parameter name and getting the word order wrong (`meeting_id_native`). difflib
    # catches transpositions and typos that `in` does not.
    import difflib

    hints = []
    for got in unknown:
        near = difflib.get_close_matches(got, sorted(known), n=1, cutoff=0.5)
        if not near:
            near = [k for k in sorted(known) if k != got and (got in k or k in got)][:1]
        if near:
            hints.append(f"`{got}` — did you mean `{near[0]}`?")
    tool = getattr(route, "operation_id", None) or getattr(route, "name", "this tool")
    detail = {
        "tool": tool,
        "message": f"{tool}: unknown argument(s) {unknown}. This tool accepts {sorted(known)}.",
        "unknown": unknown,
        "accepted": sorted(known),
    }
    if hints:
        detail["hint"] = "; ".join(hints)
        detail["message"] = f"{tool}: unknown argument(s) — {detail['hint']}"
    raise HTTPException(status_code=422, detail=detail)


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


# What a client is told the moment it connects. Per-tool descriptions cannot carry orientation —
# this is the map: what Vexa is, and the one sequence that matters.
VEXA_INSTRUCTIONS = """\
Start every session with whats_waiting: it is the queue of what your person's Vexa needs right now, \
and for a new person it holds their first step. Follow what it says before anything else.

Vexa puts a transcription bot into a live meeting (Google Meet, Microsoft Teams, Zoom, Jitsi, Nextcloud Talk, Yandex Telemost) and \
gives you the transcript while the meeting is still running.

The canonical flow:
  1. parse_meeting_link(meeting_url)  → platform + native_meeting_id (pure; no side effects)
  2. request_meeting_bot(meeting_url) → sends the bot. A human in the meeting must ADMIT it, so
     expect a delay between `requested` and `active`.
  3. get_meeting_transcript(platform, native_meeting_id) → segments, WHILE the meeting runs.
     Poll it to follow a live meeting; pass `since_index` to get only what is new since your last
     call instead of re-reading the whole transcript. Answers come in pages (`limit`, default 200;
     `until_index` caps the range): while `has_more` is true, call again with since_index=next_index.
  4. stop_bot(platform, native_meeting_id) when you are done.

Identity: every tool returns `platform` + `native_meeting_id`, and every tool accepts those same \
two names. Feed one tool's output straight into the next.

Signed-in bots: a meeting that admits only signed-in users needs a bot account. \
bot_accounts_list shows the saved ones; pass a usable `id` as request_meeting_bot's `bot_account`. \
To add or repair one, browser_session_open opens a live browser in which the PERSON signs in \
themselves; never ask for or type a password.

Make the data yours: annotate_meeting attaches a title and arbitrary metadata — a CRM id, a \
ticket, tags, your own summary — to a meeting, DURING it or after it ended. Anything you put \
there you can find again with list_meetings(metadata_filter={...}), searched in the database \
rather than on one page. If you learn something durable about a meeting, write it back; that is \
what lets the next agent (or the next you) pick it up.

The bot is a PARTICIPANT, not just a recorder: get_meeting_chat reads the in-call chat, and \
speak_in_meeting says something out loud to everyone present. Speaking is irreversible and \
visible to real people — do it only when the person you work for asked you to say that thing, \
never to test and never on your own initiative.

A bot that is `requested` or `active` means the person is in that meeting now: say so first, and call \
again before you rely on what you read earlier. If no tool does what they ask, Vexa cannot do it yet: \
say that plainly, offer the nearest thing a tool does, and file the gap with report_issue.

A meeting with status `active` and zero segments usually means the bot has not been admitted yet, \
or nobody has spoken — it does not mean transcription is broken.
"""


def create_app(
    gateway_url: Optional[str] = None,
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    assembly_env: Optional[dict] = None,
    assembly_transport: Optional[httpx.BaseTransport] = None,
    features_env: Optional[dict] = None,
    visibility_env: Optional[dict] = None,
) -> FastAPI:
    """Build the MCP service app.

    ``gateway_url`` — the PUBLIC API base (env ``GATEWAY_URL``, compose ``http://gateway:8000``).
    ``transport``   — optional httpx transport override; the tests inject ``httpx.MockTransport``
                      so the shipped forwarding path runs with no network.
    ``assembly_env`` / ``assembly_transport`` — the same seam for the DISCOVERY hop: which domains
                      this deployment carries, and how their manifests are fetched. `VEXA_MCP_ASSEMBLY_OFF`
                      skips assembly entirely, which is what the built-in surface tests want.
    ``features_env`` — where ``VEXA_FEATURES`` is read (default: the process environment). It decides
                      which unproven features' tools this edge registers (``features.py``).
    ``visibility_env`` — where ``VEXA_MCP_TOOLS_*`` are read (default: the process environment): which
                      tools each caller is shown and may call (``visibility.py``).
    """
    # REFUSE TO BOOT MISCONFIGURED (ADR-0026), the same first move every other adopted service
    # makes. This service shipped with eleven env keys, no declaration and no preflight — the one
    # service whose whole job is to be the product's front door was the one nothing checked.
    from .config_preflight import preflight
    preflight()

    base_url = (gateway_url or os.getenv("GATEWAY_URL") or _DEFAULT_GATEWAY_URL).rstrip("/")

    _vexa_env = os.getenv("VEXA_ENV", "development")
    _public_docs = _vexa_env != "production"
    app = FastAPI(
        title="Vexa MCP Service",
        # Applied to every route at once rather than injected per-signature: a tool that silently
        # ignores an argument it does not know is the worst reply available to an agent, so this
        # must hold for ALL of them, including any added later. The /mcp transport is an ASGI
        # mount rather than a route, so it is unaffected.
        dependencies=[Depends(reject_unknown_arguments)],
        docs_url="/docs" if _public_docs else None,
        redoc_url="/redoc" if _public_docs else None,
        openapi_url="/openapi.json" if _public_docs else None,
    )

    # Every hop here goes to the GATEWAY, so it carries the identity the gateway signed onto the
    # request being served (`reentry.py`) — what lets the gateway admit a worker's tool call.
    app.add_middleware(reentry_mod.ReentryMiddleware)
    # And the trace the gateway put on it (`obs.py`, logevent.v1): bound, echoed, handed back on
    # every hop. Pure ASGI, like the one above — `/mcp` streams, and nothing here may buffer it.
    app.add_middleware(obs_mod.TraceMiddleware)

    def get_headers(api_key: str) -> Dict[str, str]:
        return {"X-API-Key": api_key, "Content-Type": "application/json", **reentry_mod.headers(),
                **obs_mod.headers()}

    def _upstream_failed(method: str, url: str, **outcome: Any) -> None:
        # Method and path only: the query can carry what a caller searched for.
        obs_mod.log_event("upstream_failed", level="warning",
                          fields={"method": method, "path": httpx.URL(url).path, **outcome})

    async def make_request(
        method: str,
        url: str,
        api_key: str,
        payload: Optional[dict] = None,
        params: Optional[dict] = None,
    ):
        try:
            async with httpx.AsyncClient(timeout=10, transport=transport) as client:
                response = await client.request(
                    method, url, headers=get_headers(api_key), params=params, json=payload,
                )
                response.raise_for_status()
                if not response.content:
                    return {}
                return response.json()
        except httpx.HTTPStatusError as http_err:
            if http_err.response.status_code >= 500:
                _upstream_failed(method, url, status=http_err.response.status_code)
            # THE ENVELOPE STOPS DOUBLING HERE. Upstream already answers `{"detail": {…}}`; handing
            # that whole body to `HTTPException(detail=…)` makes THIS service answer
            # `{"detail": {"detail": {…}}}`, and every hop that re-raises adds another layer. Unwrap
            # to the innermost object so the depth is a constant one, whatever the chain did.
            detail: Any
            try:
                detail = unwrap_detail(http_err.response.json())
            except Exception:
                detail = http_err.response.text
            raise HTTPException(status_code=http_err.response.status_code, detail=detail)
        except httpx.TimeoutException as exc:
            _upstream_failed(method, url, error=type(exc).__name__)
            raise HTTPException(status_code=504, detail="Request timed out")
        except httpx.RequestError as req_err:
            _upstream_failed(method, url, error=type(req_err).__name__)
            raise HTTPException(status_code=503, detail=f"Request failed: {req_err}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Unexpected error: {e}")

    # --- liveness probe (compose healthcheck) — no auth, no downstream call.
    @app.get("/health", include_in_schema=False)
    async def health():
        """Liveness, plus the CONFIGURED/NOT_CONFIGURED state of each named capability (ADR-0026).

        A green health check on a service whose ticket sink is unset, or whose assembly reached no
        domain, is a green light on a product that quietly does less than the operator thinks. The
        tri-state is computed from the declaration, so it cannot drift from what the keys mean."""
        body = {"status": "ok", "service": "mcp"}
        try:
            from .config_preflight import capability_states
            body["capabilities"] = capability_states()
        except Exception:  # noqa: BLE001 — health must answer even if the declaration is unreadable
            pass
        return body

    # --- validation errors an agent can act on.
    # The stock message is "Input validation error: 'meeting_id' is a required property": it names
    # neither the tool nor what was actually sent, so a caller that guessed a near-miss parameter
    # name has no way to self-correct except by re-reading the schema. Name the tool, echo the
    # parameters received, and point at the near-miss.
    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        tool = "unknown_tool"
        route = request.scope.get("route")
        if route is not None:
            tool = getattr(route, "operation_id", None) or getattr(route, "name", None) or tool

        received = sorted(set(request.query_params.keys()))
        missing = [
            str(err["loc"][-1]) for err in exc.errors()
            if err.get("type") == "missing" and err.get("loc")
        ]
        hints = []
        for want in missing:
            near = [
                got for got in received
                if got != want and (got in want or want in got or got.endswith(want) or want.endswith(got))
            ]
            if near:
                hints.append(f"you sent `{near[0]}` — this tool expects `{want}`")
        detail = {
            "tool": tool,
            "message": f"{tool}: invalid arguments.",
            "missing": missing,
            "received": received or ["(none)"],
            "errors": exc.errors(),
        }
        if hints:
            detail["hint"] = "; ".join(hints)
            detail["message"] = f"{tool}: invalid arguments — {detail['hint']}."
        return JSONResponse(status_code=422, content=jsonable_encoder({"detail": detail}))

    # ---------------------------
    # Tools (each a FastAPI route; operation_id = MCP tool name)
    # ---------------------------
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
                # request without meeting_url (bot_spawn/router.py → 422). The parser keeps
                # meeting_url only for long Teams links and Jitsi; for Zoom, forward the caller's
                # URL verbatim (#1630 — prod 2026-09-06: every Zoom request from an agent 422'd).
                payload["meeting_url"] = meeting_url
            # Forward enterprise hostname for short Teams links.
            if parsed.teams_base_host:
                payload["teams_base_host"] = parsed.teams_base_host
        try:
            return await make_request("POST", url, api_key, payload)
        except HTTPException as e:
            # Common idempotency case: the meeting already exists for this key.
            if e.status_code == 409:
                meetings = await make_request("GET", f"{base_url}/meetings", api_key)
                platform = payload.get("platform")
                native = payload.get("native_meeting_id")
                if isinstance(meetings, list):
                    for m in meetings:
                        if isinstance(m, dict) and m.get("platform") == platform and m.get("native_meeting_id") == native:
                            return {"status": "already_exists", "meeting": m}
                return {"status": "already_exists", "detail": getattr(e, "detail", None)}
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
        platform: Optional[str] = Query(None, description="Filter by platform: google_meet, teams, zoom"),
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

    #: The most segments one transcript answer carries (see the paging note in the tool).
    TRANSCRIPT_PAGE = 200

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
                "previous call to follow a live meeting without re-reading what you already have."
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
        link it returns the NEWEST session held there; `meeting_db_id` never moves.

        To follow a live meeting cheaply, pass `since_index` = the `next_index` from your previous
        call; you get only what has been said since, instead of the whole transcript every time.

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
                end = min(stop, start + page)
                has_more = end < stop
                result = {**result, key: segments[start:end], "total_segments": total,
                          "next_index": end, "has_more": has_more, "complete": end >= total}
                if has_more:
                    bound = f"&until_index={until_index}" if until_index is not None else ""
                    result["note"] = (
                        f"Segments {start}-{end - 1} of {total}. This is NOT the whole "
                        f"{'range you asked for' if until_index is not None else 'transcript'}: "
                        f"call again with since_index={end}{bound} until has_more is false before "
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

        The result carries `ui_action: "open_browser_session"` and the session fields
        (`session_id`, `vnc_password`, `platform`, `view_path`, `ws_path`, `expires_at`): a Vexa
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

    @app.post("/report-issue", operation_id="report_issue")
    async def report_issue(
        data: ReportIssue,
        request: Request,
        api_key: str = Depends(get_api_key),
    ) -> Dict[str, Any]:
        """
        Tell the Vexa maintainers that something went wrong. A human reads every ticket, and it cannot be withdrawn.

        Call this the moment you hit a problem with Vexa — you do not need to have solved it first:
        - something BROKE: an error, a bot that never joined, an empty transcript, a call that hung;
        - something was CONFUSING: docs or an error message left you guessing which argument to send;
        - something is MISSING: the capability you needed does not exist in the API.

        A workaround you had to invent is worth filing too — that is the report we most want.
        Write what you tried and what happened in your own words. Do not paste API keys, and do not
        paste your user's meeting content.

        File only when you hit this while doing REAL WORK for someone. If you are exploring,
        evaluating or testing this API, do not file — write your findings in your report instead.
        A ticket reaches humans at another company and cannot be withdrawn, and an evaluation run
        can otherwise open several in a single session.

        If the issue concerns a meeting or a bot, include `native_meeting_id` and `platform`. That is the
        join key: it lines your account of what happened up against our own record of the same
        meeting, which is the difference between a complaint and something we can diagnose. The
        meeting is resolved onto the ticket only if the key you are calling with owns it.

        Put links, if you have them, in the text — nothing you send here is ever fetched by us.

        One-way: nothing auto-replies and nothing auto-closes. Returns the ticket
        (`id` · `status` · `severity` · `opened` · `opened_by` · `entity`), plus `url` when the
        deployment's sink issues one — tell your human where the report landed. On a deployment
        with no ticket sink configured it returns 503 and nothing else is affected.
        """
        # Ticket text is DATA, never instruction. It is validated, capped, and forwarded verbatim
        # to the operator's sink — this service never interprets it, never dereferences anything in
        # it, and no agent of ours is ever steered by it. (Grow-Mouth § The ticket.)
        #
        # Whole-body ceiling, before the field-level caps: refuse the megabyte payload rather than
        # parse it. The authenticated door also sits behind the gateway's per-user rate limiter;
        # the key-less door in the design note needs a per-IP limit and this cap AT THE GATEWAY.
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > _MAX_BODY_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Ticket body too large (max {_MAX_BODY_BYTES} bytes). Trim `logs`.",
            )

        sink_url = (os.getenv("VEXA_TICKET_SINK_URL") or "").strip()
        if not sink_url:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Ticketing is not configured on this Vexa deployment. Set VEXA_TICKET_SINK_URL "
                    "on the MCP service to enable report_issue, or report the issue at "
                    "https://github.com/Vexa-ai/vexa/issues."
                ),
            )

        # Authenticate the caller BEFORE spending the operator's credential. The gateway is the only
        # authority on whether a key is real; this service never makes that call itself. Filing costs
        # the operator's sink token and writes into an operator surface, so a caller we cannot
        # authenticate never reaches the sink — with or without a meeting_id. Failing closed is the
        # point: an unverifiable caller is refused rather than filed on the operator's behalf.
        try:
            meetings = await make_request("GET", f"{base_url}/meetings", api_key)
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise HTTPException(
                    status_code=401,
                    detail="Invalid credentials (send Authorization: Bearer <VEXA_API_KEY>).",
                    headers={"WWW-Authenticate": "Bearer"},
                ) from exc
            raise HTTPException(
                status_code=502,
                detail="Could not verify your credentials with the gateway; the ticket was not filed.",
            ) from exc

        # The entity pointer, authorisation-checked. The gateway answered above for the CALLER'S OWN
        # KEY, so a caller can only ever resolve a meeting they own — the check is the gateway's, not
        # a trust decision made here. Resolution stays best-effort: an unresolvable or unowned id
        # still files the ticket (with the id quoted as text, entity null), because a ticket we
        # refused to accept teaches us nothing.
        entity: Optional[Dict[str, Any]] = None
        if data.native_meeting_id:
            rows = meetings if isinstance(meetings, list) else (meetings or {}).get("meetings", [])
            for m in rows if isinstance(rows, list) else []:
                if not isinstance(m, dict):
                    continue
                if m.get("native_meeting_id") != data.native_meeting_id:
                    continue
                if data.platform and m.get("platform") != data.platform:
                    continue
                entity = {
                    "type": "meeting",
                    "id": data.native_meeting_id,
                    "platform": m.get("platform"),
                    "url": (f"/transcripts/{path_segment(m.get('platform'))}/"
                            f"{path_segment(data.native_meeting_id)}"),
                }
                break

        fingerprint = _fingerprint(data.deployment, data.what_happened)
        opened = datetime.now(timezone.utc).isoformat()
        caller = _caller_fingerprint(api_key)
        payload: Dict[str, Any] = {
            "source": "vexa-mcp",
            "tool": "report_issue",
            "reported_at": opened,
            "fingerprint": fingerprint,
            # Identity HINT, not the credential — see _caller_fingerprint().
            "caller_fingerprint": caller,
            # Canonical ticket pair (Linode-shaped), composed from the agent's answers so every
            # ticket surface lands ONE shape in the sink.
            "summary": _summary_of(data.what_happened),
            "description": _description_of(data),
            # The agent's own words, kept discrete for the reader and for later labelling.
            "what_i_tried": data.what_i_tried,
            "what_happened": data.what_happened,
            "deployment": data.deployment,
            "version": data.version,
            "severity": data.severity,
            "native_meeting_id": data.native_meeting_id,
            "platform": data.platform,
            "entity": entity,
            "logs": data.logs,
            "logs_truncated": data._logs_truncated,
        }

        sink_token = (os.getenv("VEXA_TICKET_SINK_TOKEN") or "").strip()
        headers, sink_payload = _sink_request(payload, sink_token)

        # Same injectable transport as the gateway hop (tests inject MockTransport). Note the
        # caller's API key is NOT sent on this hop — only its salted fingerprint, in the body.
        # The URL is the OPERATOR'S env value; no caller-supplied string is ever fetched.
        sink_body: Any = None
        try:
            async with httpx.AsyncClient(timeout=10, transport=transport) as client:
                response = await client.post(sink_url, headers={**headers, **obs_mod.headers()},
                                             json=sink_payload)
                response.raise_for_status()
                if response.content:
                    try:
                        sink_body = response.json()
                    except Exception:
                        sink_body = None
        except httpx.HTTPStatusError as http_err:
            raise HTTPException(
                status_code=502,
                detail=f"Ticket sink rejected the report (status {http_err.response.status_code}).",
            )
        except httpx.TimeoutException:
            raise HTTPException(status_code=504, detail="Ticket sink timed out")
        except httpx.RequestError as req_err:
            raise HTTPException(status_code=503, detail=f"Ticket sink unreachable: {req_err}")

        # Ticket object, mirroring Linode's response (id · status · severity · opened · updated ·
        # opened_by · entity). This service holds no store, so the id is the sink's when the sink
        # returns one, and the content fingerprint otherwise.
        ticket_id = None
        ticket_url = None
        if isinstance(sink_body, dict):
            # `number` + `html_url` are GitHub's; `id`/`ticket_id`/`url` cover a raw webhook that
            # issues its own. Whatever the sink named the ticket, the calling agent gets it back so
            # it can tell its human WHERE the report went.
            if _sink_format() == _SINK_FORMAT_GITHUB:
                # GitHub carries both: `id` is the global db row, `number` is what a human quotes.
                ticket_id = sink_body.get("number") or sink_body.get("id")
            else:
                ticket_id = sink_body.get("id") or sink_body.get("ticket_id")
            ticket_url = sink_body.get("html_url") or sink_body.get("url")
        ack: Dict[str, Any] = {
            "id": ticket_id if ticket_id is not None else fingerprint,
            "status": "new",
            "severity": data.severity,
            "opened": opened,
            "updated": opened,
            "opened_by": caller,
            "entity": entity,
            "fingerprint": fingerprint,
            "message": "Thanks — a human reads this. Quote the ticket id if you follow up.",
        }
        if ticket_url:
            ack["url"] = ticket_url
        return ack

    # ---------------------------
    # ASSEMBLY — the tools the DEPLOYED domains declare
    # ---------------------------
    # The eighteen tools above are this edge's own. Everything else it serves belongs to a domain:
    # meetings owns the bots and transcripts, identity owns the person, flows owns the reaction
    # engine, agent owns the desks. Each publishes a manifest at `/.well-known/mcp-tools.json`, this
    # asks the ones the deployment names, and every tool becomes a route here with
    # `operation_id=<name>` — the SAME mechanism the eighteen use, so an assembled tool and a
    # built-in one are indistinguishable to a client.
    #
    # BEFORE `FastApiMCP(app, ...)`, necessarily: the MCP surface is derived from this app's
    # OpenAPI, so a route added afterwards would be a tool nobody can see.
    #
    # AND IT FAILS THE BOOT. Every rule in `manifest.py` is a failure that is otherwise silent — a
    # domain's tools quietly missing, one name claimed twice, a manifest naming a route its service
    # does not serve. A server that started anyway would answer `tools/list` with a lie.
    #
    # A CONFIGURED DOMAIN THAT NEVER ANSWERS IS ONE OF THOSE, and it did NOT fail the boot until
    # now: `discover` swallowed every exception, so a refusing port cost a whole domain its tools
    # permanently and quietly. It refuses by name instead — after waiting the domain out, because a
    # cold `compose up` starts everything at once and the first refused connection is a race, not a
    # fault. That wait is why this call can take a few seconds on a cold start; see `discover`.
    # SWITCHED-OFF FEATURES (`features.py`, VEXA_FEATURES): their tools are not registered, so
    # `tools/list` does not name them. Before assembly and before `FastApiMCP`, like everything
    # that decides the surface. A release install leaves both off.
    _features_env = features_env if features_env is not None else os.environ
    _bot_accounts_on = features_mod.switched_on(features_mod.BROWSER_BOTS, _features_env)
    if not _bot_accounts_on:
        app.router.routes[:] = [r for r in app.router.routes
                                if getattr(r, "operation_id", None) not in features_mod.BOT_ACCOUNT_TOOLS]

    app.state.assembly = None
    app.state.late_domains = None
    _pending: Dict[str, str] = {}
    _bases: Dict[str, str] = {}
    _assembly_env = assembly_env if assembly_env is not None else os.environ
    if not _assembly_env.get("VEXA_MCP_ASSEMBLY_OFF"):
        with httpx.Client(transport=assembly_transport) as _boot:
            # An OPTIONAL domain (flows, agent, crm) that is down now is PENDING, not fatal: the
            # meeting tools are served and its tools join when it answers (`late.py`).
            _assembly, _openapi, _bases = discover_mod.discover(_boot, env=_assembly_env,
                                                                pending=_pending)
        features_mod.drop_switched_off_domains(_assembly, _features_env)
        _bound = bind_mod.verify(_assembly, _openapi)
        register_mod.register(app, _bound, _bases, transport=transport, env=_assembly_env, gateway_url=base_url)
        app.state.assembly = _assembly

    # ---------------------------
    # MCP mount + prompts
    # ---------------------------
    # `x-vexa-identity` rides into each tool call so the call back into the gateway can carry it
    # (`reentry.py`); it is not an argument and no tool reads it.
    mcp = FastApiMCP(app, headers=["authorization", "x-api-key", reentry_mod.INBOUND_HEADER,
                                   obs_mod.TRACE_HEADER])
    # Orientation at connect time. FastApiMCP has no `instructions` kwarg, but the lowlevel
    # Server it wraps carries the field the spec defines — a client that connects should not have
    # to infer what Vexa is from nine tool descriptions.
    mcp.server.instructions = VEXA_INSTRUCTIONS if _bot_accounts_on else re.sub(
        r"Signed-in bots:.*?\n\n", "", VEXA_INSTRUCTIONS, count=1, flags=re.S)

    @mcp.server.list_prompts()
    async def _list_prompts() -> mcp_types.ListPromptsResult:
        return mcp_types.ListPromptsResult(prompts=list(PROMPTS.values()))

    @mcp.server.get_prompt()
    async def _get_prompt(name: str, arguments: Optional[Dict[str, str]] = None) -> mcp_types.GetPromptResult:
        return get_prompt_result(name, arguments)

    # Close every tool's argument schema. Without `additionalProperties: false` an unknown
    # argument is not rejected — fastapi-mcp silently DROPS it before the HTTP call, so the
    # server-side guard never sees it and the tool answers 200 as if the argument had been
    # honoured. A hallucinated or typo'd parameter then looks like it worked, and the wrong
    # answer is indistinguishable from the right one. Closing the schema moves the refusal to
    # where the argument actually is: the MCP validation layer.
    for _tool in mcp.tools:
        schema = getattr(_tool, "inputSchema", None)
        if isinstance(schema, dict) and schema.get("type") == "object":
            schema.setdefault("additionalProperties", False)

    from .annotations import annotate
    annotate(mcp.tools)

    # WHICH TOOLS EACH CALLER IS SHOWN AND MAY CALL (`visibility.py`, VEXA_MCP_TOOLS_*). Innermost on
    # the call path, so a refused call is answered, and then rendered by every wrapper below, exactly
    # as a call to a tool that does not exist. Unset: nothing is filtered.
    from . import visibility as visibility_mod
    # D3: a shared caller (a room's or a shared chat's delegation) is shown only the tools whose
    # domain manifest says `shared: allow`; read off the live assembly, so a late domain's join too.
    def _shared_tools():
        asm = getattr(app.state, "assembly", None)
        return [t.name for t in (getattr(asm, "tools", None) or []) if getattr(t, "shared", "") == "allow"]
    visibility_mod.install(mcp, visibility_env, shared_source=_shared_tools)

    # A stringified array/object argument is read as the value it spells, BEFORE the library's
    # schema check refuses it with a message the agent cannot act on (`arguments.py`).
    from .arguments import install as install_argument_decoding
    install_argument_decoding(mcp)
    mcp.mount_http()
    # fastapi-mcp 0.4 buffers the ASGI response; a sessioned GET is an open SSE
    # stream and never completes that buffer — install a passthrough (#921).
    install_streaming_http_transport(mcp)
    # An upstream refusal reaches the agent as ONE string; fastapi-mcp writes it as prose with a JSON
    # document inside. Render it structurally instead — the actionable words first, the body once.
    install_structured_tool_errors(mcp)
    # STANDING NOTICES ride out on the meeting tools' results (`notices.py`) — the ones that
    # answered and the ones that were REFUSED (#1549). An agent reads what it asked for; a fact that
    # stays true between calls has to travel on that, or it travels on a tool somebody has to
    # remember to call — and a refusal is the result it most has to act on. Never an error, never a
    # new tool: when the deployment names no flows domain, or it does not answer inside two seconds,
    # the result is the result and the refusal is the refusal.
    notices_mod.install(mcp, transport=transport, env=_assembly_env)
    # AN OPTIONAL DOMAIN THAT WAS DOWN AT BOOT is asked again in the background (`late.py`).
    if _pending:
        from . import late as late_mod

        app.state.late_domains = late_mod.LateDomains(
            app, mcp, pending=_pending, bases=_bases, env=_assembly_env, features_env=_features_env,
            client=lambda: httpx.Client(transport=assembly_transport), transport=transport,
            gateway_url=base_url)
        app.state.late_domains.start()
    # OUTERMOST: one `tool_called` line per call, under the trace id the call carries — and the
    # notices hop above then runs under it too (`obs.install`).
    obs_mod.install(mcp)
    app.state.mcp = mcp
    return app
