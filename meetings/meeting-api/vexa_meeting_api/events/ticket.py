"""The subject ticket on a meeting fact (subject-ticket.v1), for a gateway that runs a service door.

A receiver of these facts acts for the person a meeting belongs to, through the gateway's service door.
The door lets such a call through only with a ticket this service signed. Optional: without a key the
facts are published as they are, and only that door refuses what they lead to.
"""
from __future__ import annotations

import logging
import os

from vexa_meeting_api.events import subject_ticket

log = logging.getLogger("meeting_api.events")


#: The signing key meeting-api's tickets are made with (Ed25519, PKCS#8 PEM). Held by meeting-api
#: alone; the gateway's service door holds its public half and refuses a flows call that acts for a
#: person unless a ticket names that person for that call.
TICKET_KEY_ENV = "VEXA_SUBJECT_TICKET_KEY_FILE"
#: What a meeting fact lets flows do for the meeting's owner: read the transcript (and share it),
#: run the autonomous post-meeting turn, write the desks, name who pays for the room.
TICKET_CLASSES = (subject_ticket.TRANSCRIPT_READ, subject_ticket.CHAT_AUTONOMOUS,
                  subject_ticket.DESK_WRITE, subject_ticket.ROOM_BILLS_TO)
#: Post-meeting processing, its retries and its fan-out.
TICKET_TTL_SEC = 3 * 86400

_ticket_signer_cache: dict = {}


def _ticket_signer():
    """`key.sign` for the configured key, loaded once per path; None (with one warning per path)
    when no key is configured or it cannot be read."""
    path = (os.getenv(TICKET_KEY_ENV) or "").strip()
    if path in _ticket_signer_cache:
        return _ticket_signer_cache[path]
    signer = None
    if not path:
        log.warning("subject_ticket_key_missing: %s is not set; meeting facts are published "
                    "without a subject ticket and the gateway door will refuse the flows calls "
                    "they cause (subject_ticket_required)", TICKET_KEY_ENV)
    else:
        try:
            from vexa_meeting_api.doors.inbound.identity_token import read_signing_key
            signer = read_signing_key(path).sign
        except Exception as e:  # noqa: BLE001 — a publish never fails over its ticket
            log.warning("subject_ticket_key_unreadable: %s=%s could not be loaded (%s); meeting "
                        "facts are published without a subject ticket and the gateway door will "
                        "refuse the flows calls they cause (subject_ticket_required)",
                        TICKET_KEY_ENV, path, type(e).__name__)
    _ticket_signer_cache[path] = signer
    return signer


def with_ticket(refs: dict, source_event_id: str, *, uid, meeting_id, platform="",
                native="") -> dict:
    """`refs` plus `_tickets`: one meetings event ticket naming the meeting's owner (`uid`), this
    meeting and the fact it came from. `refs` unchanged when no key is configured or the mint
    fails — the fact is still published."""
    sign = _ticket_signer()
    if sign is None:
        return refs
    try:
        ticket = subject_ticket.mint(
            sign, iss=subject_ticket.MEETINGS, kind=subject_ticket.EVENT, sub=uid,
            cls=TICKET_CLASSES, evt=source_event_id, ttl=TICKET_TTL_SEC, mid=meeting_id,
            native=subject_ticket.native_of(platform, native))
    except Exception as e:  # noqa: BLE001 — a publish never fails over its ticket
        log.warning("subject_ticket_mint_failed: %s for %s (%s); published without a ticket",
                    source_event_id, uid, e)
        return refs
    return {**refs, subject_ticket.REFS_KEY: [ticket]}
