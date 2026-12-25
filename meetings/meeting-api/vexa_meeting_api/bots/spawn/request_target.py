"""Which meeting a bot request addresses: platform, id, link and passcode, read and checked at the door."""
from __future__ import annotations

import ipaddress
import re
import secrets
from dataclasses import dataclass, replace
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException, Request

from vexa_meeting_api.bots.spawn.meeting_host import meeting_host_allowance
from vexa_meeting_api.bots.spawn.steps import (
    CALL_PLATFORM, resolve_teams_base_host, teams_id_needs_meeting_url, VOICE_NOTE_PLATFORM,
)
from vexa_meeting_api.doors.outbound.meeting_url import redact_url, strip_host_tokens
from vexa_meeting_api.meeting.record.meeting_link import parse_meeting_url

NATIVE_MEETING_ID_MAX_LEN = 255          # the column's width
NATIVE_MEETING_ID_URL_CHARS = "?#&=/"    # the id is a URL path segment and a lookup key
PASSCODE_MAX_LEN = 128                   # the longest any platform makes is 34; the rest is for a passphrase
SPEAKER_NAME_MAX_LEN = 120

# Body keys that mean "passcode" but are not the field. Only these are refused, since the body is open by
# contract: a bot started without the passcode it was given joins nothing, and the 201 would not say so.
PASSCODE_ALIASES = (
    "password", "meeting_password", "meetingPassword", "meeting_passcode", "meetingPasscode",
    "passCode", "pass_code", "pwd",
)


@dataclass(frozen=True)
class Target:
    platform: str
    native_meeting_id: str
    meeting_url: Optional[str] = None
    passcode: Optional[str] = None
    teams_base_host: Optional[str] = None
    speaker_name: Optional[str] = None       # who a voice note's words are attributed to


async def read_body(request: Request) -> dict:
    """The request's JSON object; 422 for anything else, and for a non-empty ``PASSCODE_ALIASES`` key."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail="invalid JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="body must be an object")
    supplied_aliases = [k for k in PASSCODE_ALIASES if isinstance(body.get(k), str) and body[k].strip()]
    if supplied_aliases:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{', '.join(repr(a) for a in supplied_aliases)} is not a recognized field and "
                "the meeting passcode it carries would be ignored — send the passcode as "
                "'passcode', or supply the full 'meeting_url' with the passcode in its query"
            ),
        )
    return body


def read_target(body: dict) -> Target:
    """The address as the caller wrote it. A voice note and a call have no meeting to join, so they take
    no link, passcode or Teams host; a voice note's id is made here when the caller sends none, and a call
    takes no id at all, since its room names it."""
    target = Target(
        platform=str(body.get("platform", "")).strip(),
        native_meeting_id=str(body.get("native_meeting_id", "")).strip(),
        meeting_url=body.get("meeting_url"),
        passcode=body.get("passcode"),
        teams_base_host=body.get("teams_base_host"),
    )
    addressed = target.meeting_url is not None or target.passcode or target.teams_base_host
    if target.platform == VOICE_NOTE_PLATFORM:
        if addressed:
            raise HTTPException(
                status_code=422,
                detail="a voice_note has no meeting to join: send no meeting_url, passcode or "
                       "teams_base_host",
            )
        return replace(target, native_meeting_id=target.native_meeting_id or f"vn-{secrets.token_hex(6)}",
                       speaker_name=_speaker_name(body.get("speaker_name")))
    if body.get("livekit_room") is not None and target.platform != CALL_PLATFORM:
        raise HTTPException(status_code=422, detail="'livekit_room' names a room for platform vexa_call only")
    if target.platform == CALL_PLATFORM and (addressed or target.native_meeting_id):
        raise HTTPException(
            status_code=422,
            detail="a vexa_call is a room we create, or one on your own LiveKit server named by "
                   "livekit_room: send no meeting_url, passcode, teams_base_host or native_meeting_id",
        )
    return target


def _speaker_name(value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > SPEAKER_NAME_MAX_LEN:
        raise HTTPException(status_code=422,
                            detail="'speaker_name' must be a non-empty string of at most "
                                   f"{SPEAKER_NAME_MAX_LEN} characters")
    return value.strip()


def resolve_target(target: Target) -> Target:
    """The address completed: the link and the Teams host checked, and with no id, the platform, id and
    passcode read off the link."""
    if target.meeting_url is not None:
        target = replace(target, meeting_url=validate_meeting_url(target.meeting_url))
    if target.teams_base_host is not None:
        _check_teams_host(target.teams_base_host)
    if target.native_meeting_id or not target.meeting_url:
        return target
    derived = parse_meeting_url(target.meeting_url)
    if derived is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "'native_meeting_id' is required: it could not be derived from "
                f"meeting_url '{redact_url(target.meeting_url)}' (unrecognized meeting link)"
            ),
        )
    platform, native_meeting_id = derived
    if target.platform and target.platform != platform:
        raise HTTPException(
            status_code=422,
            detail=(
                f"platform '{target.platform}' disagrees with meeting_url "
                f"(which is a '{platform}' link) — drop one or make them agree"
            ),
        )
    return replace(target, platform=platform, native_meeting_id=native_meeting_id,
                   passcode=target.passcode or passcode_from_url(target.meeting_url))


def _check_teams_host(teams_base_host: Any) -> None:
    """The bot opens this host, so only a Teams web client's is taken."""
    if not isinstance(teams_base_host, str):
        raise HTTPException(status_code=422, detail="teams_base_host must be a string")
    if resolve_teams_base_host(teams_base_host) is None:
        raise HTTPException(
            status_code=422,
            detail=(
                f"teams_base_host '{teams_base_host}' is not a Teams web client host — "
                "use teams.microsoft.com, teams.live.com, gov.teams.microsoft.us or "
                "dod.teams.microsoft.us"
            ),
        )


def check_address(target: Target) -> None:
    """Refuse (422) an address no bot can be sent to, before anything is written."""
    if target.passcode is not None and not isinstance(target.passcode, str):
        raise HTTPException(status_code=422, detail="passcode must be a string")
    if target.passcode and len(target.passcode) > PASSCODE_MAX_LEN:
        raise HTTPException(
            status_code=422,
            detail=f"passcode is {len(target.passcode)} characters; the maximum is {PASSCODE_MAX_LEN}",
        )
    if not target.platform or (not target.native_meeting_id and not target.meeting_url):
        raise HTTPException(
            status_code=422,
            detail="'platform' and 'native_meeting_id' (or 'meeting_url') are required",
        )
    # Checked here, after the id may have come off the link: the column holds 255 characters, and a
    # longer id or a control byte would fail at the insert. The id's shape is not judged otherwise,
    # since ids that look wrong do join; it only must be a bare token, as it is part of a URL path
    # and the key the meeting is found by.
    if target.native_meeting_id:
        if len(target.native_meeting_id) > NATIVE_MEETING_ID_MAX_LEN:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"'native_meeting_id' is {len(target.native_meeting_id)} characters; "
                    f"the maximum is {NATIVE_MEETING_ID_MAX_LEN}"
                ),
            )
        if any(ch == "\x7f" or ch < " " for ch in target.native_meeting_id):
            raise HTTPException(
                status_code=422,
                detail="'native_meeting_id' contains control characters",
            )
        # Usually a passcode left on the id: it would make a broken join link and an id nobody finds.
        if any(ch in NATIVE_MEETING_ID_URL_CHARS or ch.isspace() for ch in target.native_meeting_id):
            raise HTTPException(
                status_code=422,
                detail=(
                    "'native_meeting_id' must be the bare meeting id and cannot contain URL "
                    "characters ('?', '#', '&', '=', '/') or spaces — pass any passcode in "
                    "'passcode' or supply the full 'meeting_url' instead"
                ),
            )
    if (target.platform == "teams" and not target.meeting_url
            and re.fullmatch(r"[a-zA-Z]{3}-[a-zA-Z]{4}-[a-zA-Z]{3}", target.native_meeting_id or "")):
        raise HTTPException(
            status_code=422,
            detail="This looks like a Google Meet code. Use platform 'google_meet' or supply a Teams join link.",
        )
    if (target.platform == "teams" and not target.meeting_url
            and teams_id_needs_meeting_url(target.native_meeting_id or "")):
        raise HTTPException(
            status_code=422,
            detail=(
                "a Teams meeting-thread id ('19:…@thread.v2') cannot be joined on its own: "
                "Teams needs the organizer's tenant from the link's 'context' and otherwise "
                "sends the bot to a sign-in page — supply the full 'meeting_url' (the Join link "
                "as Teams gave it), or the meeting's numeric ID with its 'passcode'"
            ),
        )


def validate_meeting_url(url: object) -> str:
    """The caller's link, fit to hand to a browser that goes wherever it points: https, a hostname that
    is not localhost, and no IP literal (the cheap way to a private address) unless the operator's
    ``VEXA_MEETING_HOST_ALLOW`` lists its network. Whether the host is the platform's, and resolves to a
    public address, is checked at the start of the bot, on every way one is requested."""
    if not isinstance(url, str) or not url.strip():
        raise HTTPException(status_code=422, detail="meeting_url must be a non-empty string")
    raw = url.strip()
    try:
        parsed = urlparse(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"meeting_url does not parse as a URL: {redact_url(raw)!r}")
    if parsed.scheme != "https":
        raise HTTPException(
            status_code=422,
            detail="meeting_url must use https:// — the bot only joins TLS deployments",
        )
    try:
        host = parsed.hostname
    except ValueError:
        host = None
    if not host:
        raise HTTPException(status_code=422, detail="meeting_url must have a valid hostname")
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise HTTPException(
            status_code=422,
            detail="meeting_url cannot target localhost",
        )
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass  # hostname, not an IP literal — OK
    else:
        if meeting_host_allowance().admits_ip(literal):
            return raw
        raise HTTPException(
            status_code=422,
            detail="meeting_url cannot be an IP literal — use the deployment's hostname",
        )
    # A host-only token (Zoom's `zak`) starts the meeting AS ITS HOST; the bot joins as a guest and
    # never uses it, so it is dropped here, before it can reach a stored row, a log or the bot.
    return strip_host_tokens(raw)


def passcode_from_url(meeting_url: str) -> Optional[str]:
    """The passcode a link itself carries: Zoom's ``?pwd=``, Teams' ``?p=``."""
    try:
        query = parse_qs(urlparse(meeting_url).query)
    except Exception:
        return None
    for key in ("pwd", "p"):
        values = query.get(key)
        if values and values[0]:
            return values[0]
    return None
