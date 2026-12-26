"""Every call the door lets through. A call that is not on a list is refused here and reaches no service.

Adding a call is a reviewed change to these tables. In a path, ``{}`` stands for exactly one segment.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from vexa_gateway.service_door.subject_ticket import BOT_DISPATCH, ROOM_BILLS_TO, TRANSCRIPT_READ

Call = Tuple[str, str]   # (method, path template)

#: What the flows engine may call, by the service that answers.
FLOWS_OUTBOUND: Dict[str, Tuple[Call, ...]] = {
    "identity": (
        ("GET", "/internal/users/by-email/{}"),          # an address to its user
        ("GET", "/internal/users/{}/email"),             # a user to their address
        ("POST", "/internal/users"),
        ("GET", "/internal/users/{}/is-admin"),          # mail that goes to admins only
        ("GET", "/internal/users/{}/settings"),          # a person's mail and notice settings
        ("POST", "/internal/principals/workspace"),      # a room's principal
        ("POST", "/internal/validate"),                  # a key a person presented to the engine
    ),
    "meetings": (
        ("GET", "/meetings"),
        ("POST", "/meetings"),
        ("POST", "/meetings/{}/share"),
        ("GET", "/transcripts/by-id/{}"),
        ("GET", "/transcripts/{}/{}"),
        ("GET", "/bots"),
        ("POST", "/bots"),
        ("DELETE", "/bots/{}/{}"),
    ),
}

#: What the services of this deployment may call on the flows engine, under ``/to-flows``.
FLOWS_INBOUND: Tuple[Call, ...] = (
    ("POST", "/events/signal"),                          # wakes a run that waits on a signal
    ("POST", "/mail/sign-in"),
    ("POST", "/mail/send"),
)


@dataclass(frozen=True)
class Bound:
    """A call that acts for a person: it passes only with a ticket of this class for that person."""

    ticket_class: str
    #: The body field that names the person, where it is not ``X-User-Id``.
    subject_field: str = ""
    #: How the call names its meeting: ``mid`` (the path's first ``{}`` is its id), ``native`` (the path's two
    #: ``{}`` are platform and native id), ``native_body`` (the body names it, or its link).
    meeting: str = ""


#: Every other row is a lookup or a call that acts for nobody.
BOUND: Dict[Tuple[str, str, str], Bound] = {
    ("identity", "POST", "/internal/principals/workspace"): Bound(ROOM_BILLS_TO, subject_field="bills_to"),
    ("meetings", "POST", "/meetings"): Bound(BOT_DISPATCH, meeting="native_body"),
    ("meetings", "POST", "/meetings/{}/share"): Bound(TRANSCRIPT_READ, meeting="mid"),
    ("meetings", "GET", "/transcripts/by-id/{}"): Bound(TRANSCRIPT_READ, meeting="mid"),
    ("meetings", "GET", "/transcripts/{}/{}"): Bound(TRANSCRIPT_READ, meeting="native"),
    ("meetings", "POST", "/bots"): Bound(BOT_DISPATCH, meeting="native_body"),
    ("meetings", "DELETE", "/bots/{}/{}"): Bound(BOT_DISPATCH, meeting="native"),
}


def allowed(domain: str, method: str, path: str) -> bool:
    """Is this call to ``domain`` on ``FLOWS_OUTBOUND``? ``path`` has its segments encoded already."""
    return _listed(FLOWS_OUTBOUND.get(domain, ()), method, path)


def allowed_inbound(method: str, path: str) -> bool:
    """Is this call to the flows engine on ``FLOWS_INBOUND``?"""
    return _listed(FLOWS_INBOUND, method, path)


def bound_row(domain: str, method: str, path: str) -> Optional[Tuple[Bound, List[str]]]:
    """What a call that acts for a person must prove, and the segments its path fills in; None for a call that
    acts for nobody. The most literal template wins: ``/transcripts/by-id/{}`` over ``/transcripts/{}/{}``."""
    hits = [(template, row) for (owner, verb, template), row in BOUND.items()
            if owner == domain and _listed(((verb, template),), method, path)]
    if not hits:
        return None
    template, row = max(hits, key=lambda hit: sum(part != "{}" for part in _parts(hit[0])))
    return row, [given for part, given in zip(_parts(template), _parts(path)) if part == "{}"]


def _listed(calls: Iterable[Call], method: str, path: str) -> bool:
    return any(verb == method.upper() and _PATTERNS[template].match(path) for verb, template in calls)


def _parts(path: str) -> List[str]:
    return path.strip("/").split("/")


def _pattern(template: str) -> "re.Pattern[str]":
    return re.compile("^/" + "/".join(r"[^/]+" if part == "{}" else re.escape(part) for part in _parts(template)) + "$")


_PATTERNS = {template: _pattern(template)
             for calls in (*FLOWS_OUTBOUND.values(), FLOWS_INBOUND) for _, template in calls}
