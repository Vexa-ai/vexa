"""The invite email of a share: what the flows service is asked to send."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from fastapi import HTTPException, Request

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore


def notify_payload(payload, mode: str, emails: list) -> bool:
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


async def mail_the_invite(store: TranscriptStore, log_event: Callable[..., dict], user_id, meeting_id, minted: dict, email: str, request: Request) -> dict:
    """Hand ONE `meeting.shared` fact to flows, which mints the recipient's own link at send time
    and mails it. Returns `{address: True|False}` — whether the fact LANDED.

    NO TOKEN TRAVELS. The fact names the meeting, the address and the grant the owner
    just minted — never a secret: meeting-api keeps grants as hashes at rest, and the flows
    event store is not a second place to keep a working credential. The title is the owner's
    words and goes out as bounded plain text (`share_mail_title`)."""
    from vexa_meeting_api.events.bus import LANDED, NOT_SENT, publish_meeting_shared, share_mail_title

    title = ""
    try:
        rows = await store.list_meetings(user_id, meeting_id=meeting_id, slim=True)
        row = next((m for m in rows if m.get("id") == meeting_id), None)
        title = share_mail_title(((row or {}).get("data") or {}).get("title"))
    except Exception:  # noqa: BLE001 — the title is a nicety in a subject line
        title = ""
    inviter = request.headers.get("x-user-email") or ""
    outcome = await publish_meeting_shared(meeting_id, user_id, email, minted.get("id"),
                                           title=title, inviter=inviter)
    landed = outcome == LANDED
    if outcome != NOT_SENT:   # the hourly cap counts every mail that may have gone out
        await store.stamp_share_mail(user_id, meeting_id, minted.get("id"))
    log_event("meeting_share_mail_handed_over", audience="user", span="meetings.share.notify",
              user_id=user_id, meeting_id=str(meeting_id), fields={"landed": bool(landed)})
    return {email: bool(landed)}
