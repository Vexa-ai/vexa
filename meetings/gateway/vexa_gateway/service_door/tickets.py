"""The tickets the door asks for: who signed one, whether it fits the call, and whether it was used before.

A ticket (``subject_ticket.py``) is the statement of the service where a person's event happened. The flows engine
carries it back with the call, so holding the door's key is not enough to act for anybody.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from vexa_gateway.admission.identity_token import read_verify_key
from vexa_gateway.logs import log_event
from vexa_gateway.service_door import subject_ticket
from vexa_gateway.service_door.calls import Bound
from vexa_gateway.service_door.meeting_link import parse_meeting_url
from vexa_gateway.service_door.subject_ticket import (BOT_DISPATCH, DESK_WRITE, GATEWAY, GRANT, MAIL, MAX_LIFETIME,
                                                      MEETINGS, ROUTINE_TURN, TRANSCRIPT_READ, TicketError, native_of)

KEYS_DIR_ENV = "VEXA_SUBJECT_TICKET_KEYS_DIR"
#: The services whose public keys the door reads there, as ``<issuer>.pem``. The gateway's own key is the third.
FILE_ISSUERS = (MEETINGS, MAIL)

#: What the gateway itself signs for. When the engine has a person's own key checked (``/internal/validate``), the
#: answer carries a ticket for that person: they are present, so their own key is the event.
GATEWAY_EVENT_CLASSES = (DESK_WRITE, ROUTINE_TURN, BOT_DISPATCH)
GATEWAY_EVENT_TTL_SEC = 600
#: A longer grant, for a routine the person sets up in a signed-in session, when the engine asks for one.
GRANT_CLASSES = (ROUTINE_TURN, BOT_DISPATCH)
GRANT_REQUEST_HEADER = "x-vexa-ticket-grant"
GRANT_RESPONSE_HEADER = "X-Vexa-Subject-Grant"
_ROUTINE = re.compile(r"^user:(\d+)/[A-Za-z0-9._-]{1,128}$")

Check = Callable[[bytes, bytes], bool]        # (message, signature) -> valid
AddressOf = Callable[[str], Awaitable[str]]   # a user id -> their address, or ""


def ticket_checks(keys_dir: str = "", identity_key=None) -> Dict[str, Check]:
    """How to check each issuer's signature.

    An issuer whose key file is missing or unusable has none, and its tickets are refused.
    """
    checks = {}
    for issuer in FILE_ISSUERS:
        path = os.path.join(keys_dir, f"{issuer}.pem") if keys_dir else ""
        if not path or not os.path.exists(path):
            continue
        try:
            checks[issuer] = _check_with(read_verify_key(path))
        except Exception as error:  # noqa: BLE001 — named in the log; the issuer stays out
            log_event("subject_ticket_key_unusable", audience="system", level="warning", span="auth",
                      fields={"issuer": issuer, "error": type(error).__name__})
    if identity_key is not None:
        checks[GATEWAY] = _check_with(identity_key.public_key())
    return checks


def _check_with(public_key) -> Check:
    def check(message: bytes, signature: bytes) -> bool:
        try:
            public_key.verify(signature, message)
            return True
        except Exception:  # noqa: BLE001 — a wrong or a malformed signature
            return False
    return check


class SeenTickets:
    """Which one-use tickets were spent, until each expires.

    Kept in this process. A deployment of several gateways passes a shared store with the same two methods.
    """

    def __init__(self) -> None:
        self._spent: Dict[str, float] = {}

    def seen(self, key: str, now: float) -> bool:
        expires = self._spent.get(key)
        return expires is not None and expires > now

    def spend(self, key: str, exp: float, now: float) -> None:
        if len(self._spent) > 50000:
            self._spent = {spent: until for spent, until in self._spent.items() if until > now}
        self._spent[key] = exp


class NotProven(Exception):
    """No presented ticket allows the call. ``why`` says what was wrong with those presented."""

    def __init__(self, reason: str, why: Optional[List[str]] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.why = why


@dataclass(frozen=True)
class Proof:
    """The claims that allow a call, and what is to be spent once the call has succeeded."""

    claims: Mapping[str, Any]
    once_key: str = ""


async def proven(presented: Optional[str], row: Bound, subject: str, meeting: Tuple[str, str], *,
                 checks: Mapping[str, Check], seen: SeenTickets, now: float, address_of: AddressOf) -> Proof:
    """The first presented ticket that allows this call: valid, of the row's class, for this person and this
    meeting, and not used before where it is for one use. Raises ``NotProven``."""
    tickets = subject_ticket.split(presented)
    if not tickets:
        raise NotProven("subject_ticket_required")
    known: Dict[str, str] = {}

    async def address() -> str:   # asked of Identity once, and only when a ticket names an address
        if subject not in known:
            known[subject] = await address_of(subject)
        return known[subject]

    why = []
    for ticket in tickets:
        try:
            claims = subject_ticket.read(ticket, checks, now=int(now))
        except TicketError as error:
            why.append(error.reason)
            continue
        once_key = f"{claims['jti']}:{row.ticket_class}" if row.ticket_class in (claims.get("once") or ()) else ""
        mismatch = await _mismatch(claims, row, subject, meeting, address)
        if not mismatch and once_key and seen.seen(once_key, now):
            mismatch = "replayed"
        if not mismatch:
            return Proof(claims, once_key)
        why.append(mismatch)
    if "replayed" in why and set(why) <= {"replayed", "other_meeting", "class_not_granted"}:
        raise NotProven("ticket_replayed")
    raise NotProven("subject_ticket_refused", sorted(set(why)))


async def _mismatch(claims: Mapping[str, Any], row: Bound, subject: str, meeting: Tuple[str, str],
                    address: Callable[[], Awaitable[str]]) -> str:
    """Why a valid ticket does not fit this call, or an empty string."""
    if row.ticket_class not in claims["cls"]:
        return "class_not_granted"
    if not (claims["sub"] and claims["sub"] == subject):
        if not claims.get("addr") or await address() != claims["addr"]:
            return "other_subject"
    kind, value = meeting
    if kind and claims.get(kind):
        return "" if value and claims[kind] == value else "other_meeting"
    if kind and (claims.get("mid") or claims.get("native") or row.ticket_class == TRANSCRIPT_READ):
        # The ticket names its meeting another way than the call does, or a transcript read names none.
        return "meeting_unchecked"
    return ""


def meeting_of(row: Bound, segments: List[str], body: Any) -> Tuple[str, str]:
    """The meeting a call addresses, as ``("mid", id)`` or ``("native", "platform/id")``; ``("", "")`` for a row
    that names none, and an empty value where the body's meeting cannot be read."""
    if row.meeting == "mid":
        return "mid", segments[0]
    if row.meeting == "native":
        return "native", native_of(segments[0], segments[1])
    if row.meeting == "native_body" and isinstance(body, dict):
        if body.get("platform") and body.get("native_meeting_id"):
            return "native", native_of(body["platform"], body["native_meeting_id"])
        parsed = parse_meeting_url(str(body.get("meeting_url") or ""))
        return "native", native_of(*parsed) if parsed else ""
    return "", ""


def own_tickets(identity_key, user: Any, *, grant: str = "") -> Dict[str, str]:
    """The headers a valid key's answer carries: a short ticket for the person and, for a routine of theirs that
    a signed-in session sets up, the grant. A worker whose turn others read gets none, nor does a room."""
    if not isinstance(user, dict) or user.get("user_id") is None:
        return {}
    delegation = user.get("delegation") if isinstance(user.get("delegation"), dict) else {}
    if delegation.get("shared") or str(user.get("principal_kind") or "") == "workspace":
        return {}
    person = str(user["user_id"]).strip()
    headers = {subject_ticket.HEADER: subject_ticket.mint(
        identity_key.sign, iss=GATEWAY, sub=person, cls=GATEWAY_EVENT_CLASSES, evt="validate",
        ttl=GATEWAY_EVENT_TTL_SEC)}
    routine = _ROUTINE.match(grant)
    if routine and routine.group(1) == person and user.get("credential_class") == "session" and not delegation:
        headers[GRANT_RESPONSE_HEADER] = subject_ticket.mint(
            identity_key.sign, iss=GATEWAY, kind=GRANT, sub=person, cls=GRANT_CLASSES, evt=grant,
            ttl=MAX_LIFETIME[(GATEWAY, GRANT)])
    return headers
