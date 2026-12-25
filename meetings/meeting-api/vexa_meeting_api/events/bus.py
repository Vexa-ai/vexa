"""Meeting facts handed to an outside events API (flows, at ``VEXA_FLOWS_API_URL``): a meeting started,
completed, or was shared.

A publish is a fact handed over, never a question: nothing a meeting does depends on whether it was
heard, and a deployment with no events API configured runs meetings the same way. This serves an installation that runs an events engine
beside the meetings services.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Optional

from vexa_meeting_api.events.ticket import with_ticket

EVENT_MEETING_STARTED = "meeting.started"
EVENT_MEETING_COMPLETED = "meeting.completed"
#: The owner invited somebody, by address, to read this meeting (the dashboard's Share dialog).
#: flows' `meeting_share` mails them the link. Published by the by-id share mint (`meeting/sharing/invite_mail.py`),
#: and only when the owner asked for the mail (`notify`), so the attendee fan-out — which mints its
#: own restricted grants and mails them itself — never sends a second mail.
EVENT_MEETING_SHARED = "meeting.shared"

log = logging.getLogger("meeting_api.events")

#: Bounded on purpose. Both publishes run inside the lifecycle callback a bot's own HTTP round
#: trip is waiting on, so the ceiling on how slow flows can make that callback is this number, not
#: flows' own timeout.
#:
#: AND THE BOUND IS ONLY REAL BECAUSE THE CALL IS ASYNC. This used to be
#: ``urllib.request.urlopen(req, timeout=TIMEOUT_S)`` — a BLOCKING call on the event loop inside
#: ``async def _apply_lifecycle_event``, which is the same loop that runs the segment consumer, the
#: db-writer, the live transcript reads and ``/health``. Two things were wrong with it and only one
#: of them was the 2 s: urllib's ``timeout`` is a SOCKET timeout, so name resolution is not covered
#: at all — an unresolvable ``VEXA_FLOWS_API_URL`` stalled the whole process for as long as the
#: resolver took, not for two seconds. ``httpx.AsyncClient(timeout=…)`` bounds connect (DNS
#: included), write, read and pool acquisition, and awaits instead of blocking, so a slow or dead
#: flows costs THIS callback its bound and costs every other coroutine nothing.
TIMEOUT_S = 2.0


def _flows_base() -> str:
    return (os.getenv("VEXA_FLOWS_API_URL") or "").rstrip("/")


def events_api_configured() -> bool:
    """Whether this deployment names an events API to publish to."""
    return bool(_flows_base())


def _flows_key() -> str:
    return (os.getenv("VEXA_FLOWS_API_KEY") or "").strip()


#: What became of one fact handed over (``deliver``).
LANDED = "landed"          # the intake answered 2xx
NOT_SENT = "not_sent"      # certainly not taken: no intake here, a refusal, or no connection made
UNKNOWN = "unknown"        # the request may have reached the intake: no answer in time, or a fault after connecting


async def publish(event_type: str, source_event_id: str, refs: dict,
                  *, timeout: Optional[float] = None) -> bool:
    """Hand one fact to the flows intake. Returns whether it landed; NEVER raises.

    The return value is for a caller that wants to log or count, not one that wants to decide:
    there is no correct behaviour on a failed publish except to carry on, because the alternative
    is failing a bot's own lifecycle callback over a message it never asked us to send.

    AWAITED, not blocking — see ``TIMEOUT_S``. The caller is ``async def _apply_lifecycle_event``.
    """
    return await deliver(event_type, source_event_id, refs, timeout=timeout) == LANDED


async def deliver(event_type: str, source_event_id: str, refs: dict,
                  *, timeout: Optional[float] = None) -> str:
    """``publish``, answering ``LANDED``, ``NOT_SENT`` or ``UNKNOWN`` for a caller that must tell
    a fact that was certainly not taken from one that may have been. NEVER raises."""
    base = _flows_base()
    if not base:
        return NOT_SENT       # no flows domain here — the meeting still ran, nothing to tell
    # `refs` IS THE FIELD NAME ON THE WIRE (flows_integrations/flows_api.py `EventSubmission`), a
    # plain pydantic BaseModel that IGNORES an unknown key rather than refusing it — the shape
    # where a body spelled `subject_refs` was admitted 202 with `refs == {}` and every consumer
    # step failed non-retryably on a missing ref while everything upstream looked ordinary. Spelled
    # right here on purpose; `test_every_publisher_names_the_refs_field_the_intake_actually_reads`
    # (flows' carrier census suite) derives both halves from source and would catch a regression.
    body = json.dumps({"event_type": event_type, "source_event_id": source_event_id,
                       "refs": refs}).encode()
    headers = {"content-type": "application/json"}
    key = _flows_key()
    if key:
        # flows-api's OPERATOR key — flows' own POST /events is authenticated on it, never this
        # service's own token. The header used to be spelled X-Flows-Admin-Key; flows accepts the
        # old name for one release and this producer sends only the current one.
        headers["X-Flows-Operator-Key"] = key
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout or TIMEOUT_S) as client:
            r = await client.post(f"{base}/events", content=body, headers=headers)
        return LANDED if 200 <= r.status_code < 300 else NOT_SENT
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL):
        log.debug("flows publish %s was not sent (base=%s)", event_type, base, exc_info=True)
        return NOT_SENT
    except Exception:  # noqa: BLE001 — see the module docstring: a publish is not a dependency
        # Swallowed, not silent: the trace goes to debug here and the caller reads the False. The
        # lifecycle callback writes the one warning per meeting start or end that did not land
        # (`events_api_publish_failed`), so this line stays at debug and the warning is not doubled.
        log.debug("flows publish %s did not land (base=%s)", event_type, base, exc_info=True)
        return UNKNOWN


def meeting_started_source_id(meeting_id) -> str:
    """One id per meeting, so a repeated publish is admitted once."""
    return f"live-{meeting_id}"


def meeting_completed_source_id(meeting_id) -> str:
    """One id per meeting, for the same reason."""
    return f"done-{meeting_id}"


def meeting_started_refs(meeting_id, native, platform, uid) -> dict:
    """`{uid, meeting_id, native, platform}` — `uid` + `meeting_id` are the golden carrier's
    stated minimum (`Carrier.meeting-started.json`); `native` + `platform` ride along because
    meeting-api already has them and a later consumer costs nothing carrying them now."""
    return {"uid": str(uid), "meeting_id": str(meeting_id), "native": str(native or ""),
            "platform": str(platform or "")}


def meeting_completed_refs(meeting_id, native, platform, uid, completion_reason) -> dict:
    """`{uid, meeting_id, native, platform, completion_reason}` — `uid`, `meeting_id` and `native`
    are what `post_meeting`'s `process_meeting` step reads without a `.get()` fallback
    (`flows_defs/production.py`); `platform` and `completion_reason` ride along as extra context
    no step currently requires but a future one, or a human reading the reaction row, might."""
    return {"uid": str(uid), "meeting_id": str(meeting_id), "native": str(native or ""),
            "platform": str(platform or ""), "completion_reason": str(completion_reason or "")}


async def publish_meeting_started(meeting_id, native, platform, uid,
                                  *, timeout: Optional[float] = None) -> bool:
    sid = meeting_started_source_id(meeting_id)
    refs = with_ticket(meeting_started_refs(meeting_id, native, platform, uid), sid, uid=uid,
                       meeting_id=meeting_id, platform=platform, native=native)
    return await publish(EVENT_MEETING_STARTED, sid, refs, timeout=timeout)


async def publish_meeting_completed(meeting_id, native, platform, uid, completion_reason,
                                    *, timeout: Optional[float] = None) -> bool:
    sid = meeting_completed_source_id(meeting_id)
    refs = with_ticket(meeting_completed_refs(meeting_id, native, platform, uid, completion_reason),
                       sid, uid=uid, meeting_id=meeting_id, platform=platform, native=native)
    return await publish(EVENT_MEETING_COMPLETED, sid, refs, timeout=timeout)


def meeting_shared_source_id(grant_id, email) -> str:
    """Keyed to (grant, address): ONE MAIL PER INVITE. A redelivery dedupes at the intake; inviting
    the same person again mints a new grant, which is a new invite and mails again — what pressing
    Invite a second time means. The address is hashed so the id itself carries no address."""
    import hashlib
    return f"share-{grant_id}-{hashlib.sha256(str(email).lower().encode()).hexdigest()[:12]}"


#: The longest meeting title a share mail carries; longer titles are cut.
SHARE_MAIL_TITLE_MAX = 200


def share_mail_title(title) -> str:
    """The owner's meeting title as ONE line of plain text, bounded — it goes into a subject line
    and a body a stranger reads. Control characters (CR/LF included) become spaces."""
    import re as _re
    t = _re.sub(r"[\x00-\x1f\x7f]+", " ", str(title or "")).strip()
    t = _re.sub(r"\s{2,}", " ", t)
    return t if len(t) <= SHARE_MAIL_TITLE_MAX else t[:SHARE_MAIL_TITLE_MAX - 1].rstrip() + "…"


def meeting_shared_refs(meeting_id, uid, email, grant_id, *, title="", inviter="") -> dict:
    """The refs `mail_meeting_share` reads. `uid` is the OWNER (the inviter), the one subject this
    deployment can read `_global` through and the identity flows mints the recipient's link as; the
    recipient is `email`, never `uid`. `grant_id` names the owner's grant for the record. NO TOKEN:
    flows mints the recipient's own restricted link at send time."""
    return {"uid": str(uid), "meeting_id": str(meeting_id), "email": str(email),
            "grant_id": str(grant_id or ""), "title": share_mail_title(title),
            "inviter": str(inviter or "")}


async def publish_meeting_shared(meeting_id, uid, email, grant_id, *, title="", inviter="",
                                 timeout: Optional[float] = None) -> str:
    """Hand over one invite mail's fact. Answers ``deliver``'s outcome: the hourly mail cap must
    count a fact that may have been taken."""
    # The ticket names the OWNER: flows mints the recipient's link as `uid`.
    sid = meeting_shared_source_id(grant_id, email)
    refs = with_ticket(
        meeting_shared_refs(meeting_id, uid, email, grant_id, title=title, inviter=inviter), sid,
        uid=uid, meeting_id=meeting_id)
    return await deliver(EVENT_MEETING_SHARED, sid, refs, timeout=timeout)
