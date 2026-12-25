"""How each option of a bot request is read: one reading each, shared by every way a bot is requested.

A value that cannot be read is a 422 naming the field, never a silent default.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request

from vexa_meeting_api.bots.spawn.env_flags import InvalidFlagValue, resolve_spawn_flag
from vexa_meeting_api.bots.spawn.invocation import MAX_BOT_TIME
from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.doors.inbound.workspace_write import require_writable, writable_workspaces
from vexa_meeting_api.machinery.infra.env_flags import env_switch

BOT_NAME_MAX_LEN = 100
CHAT_NOTICE_MAX_CHARS = 2000            # the longest message the chat route sends
CHAT_STOP_WORDS_MAX = 20
CHAT_STOP_WORD_MAX_CHARS = 64
# The platforms whose bot reads the meeting's chat. The ones it can also write to: outputs/chat/send.py.
CHAT_READ_PLATFORMS = frozenset({"google_meet", "jitsi", "teams", "zoom"})
#: Where the bot hears each participant apart.
# Not zoom: the bot does not check there, while sound goes out, that it still reads the chat.
PARTICIPANT_AUDIO_PLATFORMS = ("google_meet",)

# The words that keep a bot's meeting private to the caller, whatever workspace their chat works in.
PRIVATE_WORKSPACE_WORDS = frozenset({"personal", "desk"})

# How long a bot may wait in a lobby before it gives up. Every window that judges a bot not yet let in
# (the reconcile sweep's grace) is derived from this one number: a window shorter than it would end a bot
# still waiting inside the time we gave it. Fifteen minutes, because a bot joined from the calendar comes
# before the host is there, so the time has to cover the host being late and not only the click.
DEFAULT_LOBBY_BUDGET_S = 900
LOBBY_BUDGET_MS = DEFAULT_LOBBY_BUDGET_S * 1000
LOBBY_BUDGET_ENV = "VEXA_LOBBY_BUDGET_S"

# The names a caller may send in ``automatic_leave``.
AUTOMATIC_LEAVE_ACCEPTED = frozenset({
    "max_bot_time", "max_wait_for_admission", "max_time_left_alone",
    "no_one_joined_timeout", "waiting_room_timeout", "everyone_left_timeout",
})


@dataclass(frozen=True)
class Caller:
    user_id: int                       # the account the bot is counted and billed under
    room_principal: Optional[dict]     # {"principal", "principal_workspace"} when a room asked


def read_caller(request: Request, x_user_id: Optional[str]) -> Caller:
    """Who asks; 401 without an identity. A room's own account owns nothing and may run no bot, so its bot
    is keyed to the account it bills to, and the meeting's data keeps that it is the room's: the payer
    reads it only as a member of its workspace. A room with no payer runs no bot (403)."""
    user_id = _user_id(x_user_id)
    if not identity_token.is_workspace_principal(request.headers):
        return Caller(user_id=user_id, room_principal=None)
    named = identity_token.DELEGATION_HEADERS
    payer = (request.headers.get(named["bills_to"]) or "").strip()
    if not payer.isdigit():
        raise HTTPException(status_code=403, detail="a workspace principal with no payer runs no bot")
    return Caller(user_id=int(payer), room_principal={
        "principal": str(user_id),
        "principal_workspace": (request.headers.get(named["principal_workspace"]) or "").strip(),
    })


def _user_id(x_user_id: Optional[str]) -> int:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def resolve_max_concurrent(x_user_limits: Optional[str]) -> Optional[int]:
    """The cap in ``X-User-Limits``: a bare integer, or JSON with ``max_concurrent_bots`` (or
    ``max_concurrent``). None, for a header absent or unreadable, checks no cap; 0 is a real cap: every
    start is refused."""
    if not x_user_limits:
        return None
    raw = x_user_limits.strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        pass
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            v = obj.get("max_concurrent_bots", obj.get("max_concurrent"))
            return int(v) if v is not None else None
    except Exception:
        return None
    return None


def read_webhook_events(events_json: Optional[str]) -> Optional[dict]:
    """The person's webhook events as the gateway forwards them; unreadable events are none."""
    if not events_json:
        return None
    try:
        parsed = json.loads(events_json)
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def resolve_recording_enabled(value: Optional[object]) -> bool:
    """The request's value, else ``RECORDING_ENABLED`` (default on). The calendar's bots are read by the
    same ``resolve_spawn_flag``, so they record as the ones a person sends."""
    try:
        return resolve_spawn_flag("RECORDING_ENABLED", value, default=True,
                                  field="recording_enabled")
    except InvalidFlagValue as e:
        raise HTTPException(status_code=422, detail=str(e))


def resolve_transcribe_enabled(value: Optional[object]) -> bool:
    """The request's value, else ``TRANSCRIBE_ENABLED`` (default on)."""
    try:
        return resolve_spawn_flag("TRANSCRIBE_ENABLED", value, default=True,
                                  field="transcribe_enabled")
    except InvalidFlagValue as e:
        raise HTTPException(status_code=422, detail=str(e))


def resolve_voice_agent_enabled(value: Optional[object]) -> bool:
    """True arms the bot's voice; false, null or absent leaves it off. A string is refused: consent is
    never guessed."""
    if value is None or isinstance(value, bool):
        return bool(value)
    raise HTTPException(status_code=422, detail="voice_agent_enabled must be true or false")


def resolve_participant_audio(value: Optional[object], platform: str, *, own_key: bool) -> Optional[bool]:
    """``participant_audio``: true sends each participant's live sound to the address the account saved;
    None, which leaves nothing on the row, when it was not asked for. Only a person's own API key may ask
    (``own_key``): the sound leaves this service, so neither a worker acting for them nor a room decides it.
    A platform that gives the bot one mixed sound is refused, never served a cut of the mix as one person."""
    if value is None or value is False:
        return None
    if value is not True:
        raise HTTPException(status_code=422, detail="participant_audio must be true or false")
    if platform not in PARTICIPANT_AUDIO_PLATFORMS:
        why = {"teams": "Microsoft Teams gives the bot one mixed sound of the whole meeting, so there is no separate "
                        "sound of each participant to send",
               "zoom": "switched off on Zoom, because the bot does not check there, while sound goes out, that a "
                       "participant can still refuse in the chat",
               }.get(platform, f"not available on {platform}")
        raise HTTPException(status_code=422, detail=f"participant_audio: {why}; it works on "
                                                    f"{', '.join(PARTICIPANT_AUDIO_PLATFORMS)}")
    if not own_key:
        raise HTTPException(status_code=403, detail="participant_audio is switched on with a person's own API key only")
    return True


def resolve_automatic_leave(value: Optional[object]) -> dict:
    """The leave timers in the names the bot reads. The lobby wait defaults to ``lobby_budget_ms()``; a
    timer the caller did not set is left out, so the bot's own default applies."""
    if value is None:
        return {"waitingRoomTimeout": lobby_budget_ms()}
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail="automatic_leave must be an object")

    unknown = sorted(set(value) - AUTOMATIC_LEAVE_ACCEPTED)
    if unknown:
        raise HTTPException(status_code=422, detail=f"automatic_leave has unknown field(s): {', '.join(unknown)}")

    def timeout(primary: str, legacy: Optional[str] = None) -> Optional[int]:
        raw = value.get(primary)
        if raw is None and legacy is not None:
            raw = value.get(legacy)
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
            raise HTTPException(status_code=422, detail=f"automatic_leave.{primary} must be a positive integer")
        return raw

    waiting_room = timeout("max_wait_for_admission", "waiting_room_timeout") or lobby_budget_ms()
    resolved = {"waitingRoomTimeout": waiting_room}
    no_one_joined = timeout("no_one_joined_timeout")
    everyone_left = timeout("max_time_left_alone", "everyone_left_timeout")
    if no_one_joined is not None:
        resolved["noOneJoinedTimeout"] = no_one_joined
    if everyone_left is not None:
        resolved["everyoneLeftTimeout"] = everyone_left
    max_bot_time = timeout("max_bot_time")
    if max_bot_time is not None:
        resolved[MAX_BOT_TIME] = max_bot_time      # not in invocation.v1: the bot reads it as BOT_MAX_ACTIVE_MS
    return resolved


def chat_consent_fields(
    notice: Optional[object], stop_words: Optional[object], platform: str, *, source: Optional[str] = None,
) -> tuple[Optional[str], Optional[list[str]]]:
    """``chat_notice``: the line the bot posts into the meeting chat when it is let in. ``chat_stop_words``:
    the whole chat lines from another participant that make it leave. A notice where the bot cannot write, stop
    words where it cannot read, or either with an official source, is a 422 too, as a caller must not believe the
    room was told or is heard."""
    if notice is None and stop_words is None:
        return None, None
    from vexa_meeting_api.outputs.chat.send import CHAT_PLATFORMS  # chat imports this package

    if source is not None:
        raise HTTPException(
            status_code=422, detail="chat_notice and chat_stop_words are not available with an official source")
    if stop_words is not None and platform not in CHAT_READ_PLATFORMS:
        raise HTTPException(
            status_code=422,
            detail=f"chat_stop_words is not available on {platform}, where the bot cannot read the chat; "
                   f"supported: {', '.join(sorted(CHAT_READ_PLATFORMS))}")
    if notice is not None:
        if platform not in CHAT_PLATFORMS:
            raise HTTPException(status_code=422, detail=_cannot_write("chat_notice", platform, CHAT_PLATFORMS))
        if not isinstance(notice, str) or not notice.strip():
            raise HTTPException(status_code=422, detail="chat_notice must be a non-blank string")
        if len(notice) > CHAT_NOTICE_MAX_CHARS:
            raise HTTPException(status_code=422,
                                detail=f"chat_notice is {len(notice)} characters; the maximum is {CHAT_NOTICE_MAX_CHARS}")
        notice = notice.strip()
    return notice, _chat_words("chat_stop_words", stop_words)


def _chat_words(field: str, value: Optional[object]) -> Optional[list[str]]:
    if value is None:
        return None
    if not isinstance(value, list) or not value:
        raise HTTPException(status_code=422, detail=f"{field} must be a non-empty list of strings")
    if len(value) > CHAT_STOP_WORDS_MAX:
        raise HTTPException(status_code=422,
                            detail=f"{field} has {len(value)} entries; the maximum is {CHAT_STOP_WORDS_MAX}")
    words = []
    for w in value:
        if not isinstance(w, str) or not any(c.isalnum() for c in w) or len(w) > CHAT_STOP_WORD_MAX_CHARS:
            raise HTTPException(status_code=422,
                                detail=f"each {field} entry must be a string with a letter or a digit, of at most "
                                       f"{CHAT_STOP_WORD_MAX_CHARS} characters")
        words.append(w.strip())
    return words


def chat_leave_out_field(value: Optional[object], *, platform: str, notice_first: Optional[bool],
                         stop_words: Optional[list[str]], recording: Optional[object]) -> Optional[list[str]]:
    """``chat_leave_out_words``: the whole chat lines that leave their writer out while the bot stays. Only
    where the bot is shown who is speaking, and never beside a recording, which holds everybody. On Zoom it is not
    measured yet, so there the deployment has to switch it on (``VEXA_ZOOM_LEAVE_OUT``). The switch is asked when the
    bot is requested: one that waits in the queue keeps what it was accepted with."""
    words = _chat_words("chat_leave_out_words", value)
    if words is None:
        return None
    if platform not in ("google_meet", "zoom"):
        raise HTTPException(status_code=422, detail=f"chat_leave_out_words is not available on {platform}; supported: "
                                                    "google_meet, and zoom where the server has switched it on")
    if platform == "zoom" and not env_switch("VEXA_ZOOM_LEAVE_OUT"):
        raise HTTPException(status_code=422, detail="chat_leave_out_words on zoom is not switched on on this server "
                                                    "(VEXA_ZOOM_LEAVE_OUT)")
    if not notice_first:
        raise HTTPException(status_code=422, detail="chat_leave_out_words needs chat_notice_first and a chat_notice that "
                                                    "names the word: people have to know it before they are heard")
    if recording is not None and resolve_recording_enabled(recording):
        raise HTTPException(status_code=422, detail="chat_leave_out_words cannot be used with recording_enabled: "
                                                    "a recording holds everybody's voice")
    if {w.casefold() for w in words} & {w.casefold() for w in stop_words or []}:
        raise HTTPException(status_code=422, detail="a word cannot be in both chat_stop_words and chat_leave_out_words")
    return words


def _cannot_write(field: str, platform: str, supported: frozenset[str]) -> str:
    return (f"{field} is not available on {platform}, where the bot cannot write in the chat; "
            f"supported: {', '.join(sorted(supported))}")


def chat_notice_first_field(
    value: Optional[object], notice: Optional[str], platform: Optional[str] = None,
) -> Optional[bool]:
    """``chat_notice_first``: keep nothing before ``chat_notice`` is in the chat, and leave if it cannot be posted.
    ``None`` when not asked for, so that nothing is stored or sent for it."""
    if value is None:
        return None
    if not isinstance(value, bool):
        raise HTTPException(status_code=422, detail="chat_notice_first must be true or false")
    if value and notice is None:
        from vexa_meeting_api.outputs.chat.send import CHAT_PLATFORMS  # chat imports this package

        if platform is not None and platform not in CHAT_PLATFORMS:
            raise HTTPException(status_code=422, detail=_cannot_write("chat_notice_first", platform, CHAT_PLATFORMS))
        raise HTTPException(status_code=422, detail="chat_notice_first needs a chat_notice to post")
    return value or None


def lobby_budget_ms() -> int:
    """The lobby budget in ms: ``VEXA_LOBBY_BUDGET_S``, default 900. Read at call time, so every window
    derived from it sees the value as it is set now, not a caller's ``max_wait_for_admission``. An unreadable or non-positive value gives the
    default: a bot handed zero gives up before it knocks."""
    raw = os.getenv(LOBBY_BUDGET_ENV)
    if raw is None or not raw.strip():
        return LOBBY_BUDGET_MS
    try:
        seconds = float(raw)
    except ValueError:
        return LOBBY_BUDGET_MS
    if seconds <= 0:
        return LOBBY_BUDGET_MS
    return int(seconds * 1000)


def read_bot_name(body: dict) -> Optional[str]:
    """The name on this request only. The person's and the deployment's defaults come with the start."""
    bot_name = body.get("bot_name")
    if bot_name is None:
        return None
    if not isinstance(bot_name, str):
        raise HTTPException(status_code=422, detail="bot_name must be a string")
    if len(bot_name) > BOT_NAME_MAX_LEN:
        raise HTTPException(
            status_code=422,
            detail=f"bot_name is {len(bot_name)} characters; the maximum is {BOT_NAME_MAX_LEN}",
        )
    return bot_name


def read_bot_account_choice(body: dict) -> Optional[str]:
    """``bot_account``: an id, "default" (also when absent) or "none"."""
    choice = body.get("bot_account")
    if choice is not None and not isinstance(choice, str):
        raise HTTPException(status_code=422, detail="bot_account must be a bot account id, 'default' or 'none'")
    return choice


def read_workspace(request: Request, body: dict, x_user_workspaces: Optional[str],
                   x_user_delegation_target: Optional[str]) -> Optional[str]:
    """The workspace the meeting belongs to, or None for the caller's own.

    A meeting put into a workspace is shown to every member of it. So a named workspace must be one the
    caller is a member of (403), by the memberships the gateway injects, and may write to. With none
    named, a worker's bot belongs to the workspace its chat works in when the caller may write there;
    that default never fails the request. ``PRIVATE_WORKSPACE_WORDS`` keep the meeting private.
    """
    workspace_id = body.get("workspace_id")
    member_of = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
    may_write = writable_workspaces(request.headers)
    if isinstance(workspace_id, str) and workspace_id.strip() in PRIVATE_WORKSPACE_WORDS:
        workspace_id = None
    elif workspace_id is None:
        target = (x_user_delegation_target or "").strip()
        workspace_id = target if target and target in member_of and target in may_write else None
    elif not isinstance(workspace_id, str) or not workspace_id.strip():
        raise HTTPException(
            status_code=422, detail="'workspace_id' must be a non-empty string")
    else:
        workspace_id = workspace_id.strip()
        if workspace_id not in member_of:
            raise HTTPException(
                status_code=403, detail=f"not a member of workspace '{workspace_id}'")
        require_writable(workspace_id, request.headers)
    return workspace_id
