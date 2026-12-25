"""The request models of the built-in tools, and what a client is shown for their arguments.

A model's docstring is part of the tool's schema: add one only to tell the agent something."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, PrivateAttr, model_validator

from .tickets import _MAX_LOGS_CHARS, _MAX_TEXT_CHARS, _clip


#: The platforms the link parser can actually produce. A value outside this set is a caller
#: mistake, and answering it with an empty result set is the worst possible reply: a cold-start
#: agent reported that `platform="webex"` returned a confident `count: 0`, indistinguishable from
#: "nobody said that". Silence that looks like an answer is worse than an error.
#: `voice_note` is a note a person recorded in Minutes (no meeting was joined): readable and searchable
#: like a meeting, never started from here — its audio comes from the person's browser. `vexa_call` is
#: a call held in Minutes on the deployment's own LiveKit server: likewise readable, never started here.
#: `upload` is a recording someone uploaded (POST /meetings/upload): readable, never started here.
VALID_PLATFORMS = ("google_meet", "teams", "zoom", "jitsi", "voice_note", "vexa_call", "upload",
                   "discord", "nextcloud_talk")
# A bot is started on every platform but these three, which are read here and never started.
NEVER_STARTED = ("voice_note", "vexa_call", "upload")
# These two take a bot only where the deployment enables them (a shared login, a declared host).
DEPLOYMENT_ENABLED = ("discord", "nextcloud_talk")
_PLATFORM_NOTES = {
    "voice_note": "a note recorded in Minutes",
    "vexa_call": "a call held in Minutes",
    "upload": "a recording uploaded as a meeting",
}


def _named(platforms: tuple, *, notes: bool = True) -> str:
    """`a, b, or c`, each value with its note when it has one."""
    words = [f"{p} ({_PLATFORM_NOTES[p]})" if notes and p in _PLATFORM_NOTES else p for p in platforms]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])}, or {words[-1]}"


_BOT_PLATFORM_DESC = (
    f"The meeting platform: {_named(tuple(p for p in VALID_PLATFORMS if p not in NEVER_STARTED))}; "
    f"{' and '.join(DEPLOYMENT_ENABLED)} only where this deployment enables them. "
    f"{_named(NEVER_STARTED, notes=False)} are read, never started by a bot. Default is 'google_meet'."
)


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
            "  VEXA_NEXTCLOUD_HOSTS); the id is the room token"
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
    platform: str = Field("google_meet", description=_BOT_PLATFORM_DESC)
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
            "Join as a signed-in bot account instead of an anonymous guest: the `id` of a saved "
            "account that is `usable`, 'default' to let Vexa pick a usable account "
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
        description=f"Platform of that meeting: {_named(VALID_PLATFORMS)}.",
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
    f"Meeting platform: {_named(VALID_PLATFORMS)}. Same value that request_meeting_bot, "
    "list_meetings and parse_meeting_link return as `platform`. Defaults to google_meet."
)
_PLATFORM_FILTER_DESC = f"Filter by platform: {_named(VALID_PLATFORMS, notes=False)}. Omit it to list every platform."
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
