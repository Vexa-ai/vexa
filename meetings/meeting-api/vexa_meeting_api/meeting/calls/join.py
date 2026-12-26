"""What people do with a call: open its link, look before joining, join, choose about their words, remove, end.

Every step starts from the room's own notice, read from the LiveKit server, so a call that has ended or never was
is refused the same way as a wrong link: `NoSuchCall`, which says nothing of which it is.
"""
from __future__ import annotations

import re
import secrets
from typing import Any, Optional

from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.calls.errors import CallFull, CallRequestRefused, CallServerFailed, NoSuchCall
from vexa_meeting_api.meeting.calls.invite import invite_holds, invite_secret, link_number
from vexa_meeting_api.meeting.calls.limits import CallLimits
from vexa_meeting_api.meeting.calls.livekit_tokens import participant_token
from vexa_meeting_api.meeting.calls.one_writer import one_writer
from vexa_meeting_api.meeting.calls.seat import IDENTITY_RE, account_identity, seat_for, seated_identity

ROOM_RE = re.compile(r"^call-[0-9a-f]{12}$")
NAME_MAX_LEN = 80
#: The longest text read as a name at all: spaces and a guest's suffix may go from it, no more.
NAME_READ_MAX = 4 * NAME_MAX_LEN
#: What the call and the transcript add to the name of a person who is not signed in, so that a typed name is never
#: taken for an account's.
GUEST_SUFFIX = " (guest)"
#: The participant attribute the listener reads. Only the server sets it: no participant may change their own.
TRANSCRIBE_ATTRIBUTE = "vexa.transcribe"


async def link(calls: Calls, room: str, *, user_id: int, renew: bool) -> dict:
    """The call's link secret, for its owner. `renew` makes a new one; the one before opens nothing after that."""
    notice = await _owned(calls, room, user_id)
    if renew:
        async with one_writer(calls, room):
            notice = await _owned(calls, room, user_id)    # again: the call may have ended since
            notice = {**notice, "link": link_number(notice) + 1}
            await calls.rooms.update_metadata(room, notice)
    return {"room": room, "invite": invite_secret(calls.config, room, link_number(notice))}


async def look(calls: Calls, room: str, *, invite: Any) -> dict:
    """What a person is told before they join."""
    return {"room": room, **_told(await _invited(calls, room, invite))}


async def join(calls: Calls, room: str, *, invite: Any, name: Any, transcribe: Any, seat: Any,
               user_id: Optional[int]) -> dict:
    """A token for this one room, and the seat that proves who it was given to.

    The identity comes from the signed-in account, or is made here for a guest; a guest who still holds their seat
    keeps theirs. It is never read from the request. The name is what the person typed, for an account too."""
    notice = await _invited(calls, room, invite)
    shown = _name(name)
    wants = _choice(transcribe)
    if user_id is not None:
        identity = account_identity(calls.config, room, user_id)
    else:
        seated = seated_identity(calls.config, room, seat)
        identity = seated if seated and seated.startswith("g:") else f"g:{secrets.token_hex(8)}"
        shown += GUEST_SUFFIX
    await _seat_free(calls, room, identity)
    return {
        "room": room,
        "url": calls.config.url,
        "token": participant_token(calls.config, room=room, identity=identity, name=shown,
                                   attributes={TRANSCRIBE_ATTRIBUTE: _written(wants)}),
        "seat": seat_for(calls.config, room, identity),
        "identity": identity,
        "name": shown,
        "transcribe": wants,
        "owner": notice.get("owner") == identity,
        **_told(notice),
    }


async def choose(calls: Calls, room: str, *, seat: Any, transcribe: Any) -> dict:
    """A participant's own choice, during the call. The server writes it on them; the listener acts on it."""
    wants = _choice(transcribe)
    identity = seated_identity(calls.config, room, seat)   # before the media server is asked anything
    if identity is None:
        raise NoSuchCall()
    await _live(calls, room)
    await calls.rooms.set_attributes(room, identity, {TRANSCRIBE_ATTRIBUTE: _written(wants)})
    return {"transcribe": wants}


async def remove(calls: Calls, room: str, *, user_id: int, identity: str) -> None:
    """The owner puts a person out of the call, and the token they hold ends with it. The link still opens the call;
    a new link shuts them out."""
    await _owned(calls, room, user_id, ended_too=True)
    if not IDENTITY_RE.match(identity):
        raise NoSuchCall()
    await calls.rooms.remove_participant(room, identity)


async def end_for_everyone(calls: Calls, room: str, *, user_id: int) -> None:
    """The owner ends the call. The listener sees the room go and finishes the transcript."""
    await _owned(calls, room, user_id, ended_too=True)
    await calls.rooms.delete_room(room)


async def _live(calls: Calls, room: str, *, ended_too: bool = False) -> dict:
    """The notice of a call that is going on; with `ended_too`, also of one whose meeting ended while people stayed."""
    notice = await calls.rooms.read_metadata(room) if ROOM_RE.match(room) else None
    if not notice or notice.get("vexa_call") != 1 or (notice.get("ended") and not ended_too):
        raise NoSuchCall()
    return notice


async def _owned(calls: Calls, room: str, user_id: int, *, ended_too: bool = False) -> dict:
    notice = await _live(calls, room, ended_too=ended_too)
    if notice.get("owner") != account_identity(calls.config, room, user_id):
        raise NoSuchCall()
    return notice


async def _invited(calls: Calls, room: str, invite: Any) -> dict:
    notice = await _live(calls, room)
    if not invite_holds(calls.config, room, notice, invite):
        raise NoSuchCall()
    return notice


async def _seat_free(calls: Calls, room: str, identity: str) -> None:
    """`CallFull` when the room already holds as many people as it takes. The media server refuses one more too, but
    only by closing the connection, which a page cannot tell from a lost one. The listener is hidden and takes no
    place; a person coming back takes their own place again. When the room cannot be read the join goes on: the
    media server still holds the limit, and a person is never kept out because a count failed."""
    limit = CallLimits.from_env().max_participants
    try:
        people = await calls.rooms.list_participants(room)
    except CallServerFailed as e:
        log_event("call_seats_unread", audience="system", level="warning", span="calls", fields={"reason": str(e)})
        return
    taken = [p for p in people
             if p.get("identity") != identity and not (p.get("permission") or {}).get("hidden")]
    if len(taken) >= limit:
        raise CallFull()


def _told(notice: dict) -> dict:
    return {"transcribed": bool(notice.get("transcribed", True)),
            "shared_screen_transcribed": bool(notice.get("shared_screen_transcribed", False))}


def _name(value: Any) -> str:
    """The name as typed: printable, single-spaced. The suffix that marks a guest is not the caller's to write."""
    if not isinstance(value, str):
        raise CallRequestRefused("'name' must be a text")
    if len(value) > NAME_READ_MAX:
        raise CallRequestRefused(f"'name' must have 1 to {NAME_MAX_LEN} characters")
    shown = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    while shown.lower().endswith(GUEST_SUFFIX.strip()):
        shown = shown[: -len(GUEST_SUFFIX.strip())].rstrip()
    if not shown or len(shown) > NAME_MAX_LEN:
        raise CallRequestRefused(f"'name' must have 1 to {NAME_MAX_LEN} characters")
    return shown


def _choice(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, bool):
        raise CallRequestRefused("'transcribe' must be true or false")
    return value


def _written(transcribe: bool) -> str:
    return "on" if transcribe else "off"
