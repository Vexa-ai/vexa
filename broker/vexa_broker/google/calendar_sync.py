"""Google Calendar incremental reads for flows' calendar sensor (ADR-0050): what changed since a sync
token, normalised. Read-only: one GET of the person's primary calendar's events, paged. It goes with the sensor route (routes_sensors.py).

A first read (no cursor) is bounded — one day back to sixty days ahead — and its last page carries the
first sync token. Later reads pass the token (`syncToken`, with `showDeleted` so a cancellation is a
change); Google answers 410 when a token is too old, which is `resync_required`, never an error.

A read that reaches PAGES_MAX before the sync token returns a cursor that says where it stopped: the next read asks
for the page after it with the query that page belongs to, so a calendar of any size is read to its end.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from . import link_hosts
from ..outside.faults import UpstreamFault
from .provider_base import ProviderError, NO_ANSWER, bearer, fault_for_status

EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
#: Pages one read follows, and events it returns at most.
PAGES_MAX = 10
PAGE_SIZE = 250                         # as many as Google gives when it is not asked for a number
FIRST_BACK = timedelta(days=1)
FIRST_AHEAD = timedelta(days=60)
#: A cursor that resumes a read in the middle of its pages begins with this. The sync tokens Google gives carry no ":"
#: (seen, not documented); a sync token that began with this would be answered resync_required.
PAGE_CURSOR = "page:"
#: The longest cursor the contract takes back.
CURSOR_MAX = 4096
#: Links one event carries in `links`, and the longest link kept.
LINKS_MAX = 20
LINK_LEN = 500                          # signs. A longer one is cut
_URL = re.compile(r"https://[^\s<>\"')\]]{4,500}")
#: The reader of the declared link hosts (link_hosts.py), built at import from the environment; None: no hosts (fails closed).
_READER = link_hosts.from_env()


def declared_hosts() -> tuple:
    """the hosts whose links an event carries, as the brain declares them now; () when none is declared (fails closed). A read
    that failed for now is a retryable fault: changes read without the hosts would move the cursor past their links for good."""
    if _READER is None:
        return ()
    try:
        return _READER.hosts()
    except link_hosts.Transient:
        raise UpstreamFault("core", "unreachable", "Calendar is unavailable; retry later") from None


def _https(u) -> Optional[str]:
    """`u` when it is https with no credentials, cut to LINK_LEN; else None."""
    if not isinstance(u, str):
        return None
    try:
        parts = urlsplit(u)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    return u[:LINK_LEN]


def video_link(e: dict) -> Optional[str]:
    """The link the provider itself marks as the event's video: the conference's video entry point (an add-on puts its
    link ONLY there), else `hangoutLink`. Unfiltered: the provider says it is the video."""
    for ep in ((e.get("conferenceData") or {}).get("entryPoints") or []):
        if isinstance(ep, dict) and ep.get("entryPointType") == "video":
            link = _https(ep.get("uri"))
            if link:
                return link
    return _https(e.get("hangoutLink"))


def _on(link: str, hosts) -> bool:
    host = (urlsplit(link).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in hosts)


def links(e: dict, hosts=()) -> list:
    """The https links with no credentials the event carries whose host is one of `hosts` (equal, or ending in "." + it),
    in the candidate order: the conference's video entry point, `hangoutLink`, then the links in location, then
    description; first kept, at most LINKS_MAX. The caller names the hosts; none named, none kept. Untrusted."""
    if not hosts:
        return []
    found = [ep.get("uri") for ep in ((e.get("conferenceData") or {}).get("entryPoints") or [])
             if isinstance(ep, dict) and ep.get("entryPointType") == "video"]
    found.append(e.get("hangoutLink"))
    for text in (e.get("location"), e.get("description")):
        found.extend(_URL.findall(str(text or ""))[:LINKS_MAX])
    out: list = []
    for raw in found:
        link = _https(raw)
        if link and link not in out and _on(link, hosts):
            out.append(link)
            if len(out) == LINKS_MAX:
                break
    return out


def _when(t: Optional[dict]) -> Optional[str]:
    if not isinstance(t, dict):
        return None
    return t.get("dateTime") or t.get("date")


def normalise(e: dict, hosts=()) -> dict:
    """One event as `CalendarChange` (credential-broker.v1). Titles are untrusted content."""
    status = e.get("status") if e.get("status") in ("confirmed", "tentative", "cancelled") else "confirmed"
    me = next((a for a in (e.get("attendees") or []) if isinstance(a, dict) and a.get("self")), None)
    organizer_self = bool((e.get("organizer") or {}).get("self"))
    if me is not None:
        response = me.get("responseStatus") if me.get("responseStatus") in (
            "accepted", "declined", "tentative", "needsAction") else "none"
    else:
        response = "organizer" if organizer_self or not e.get("attendees") else "none"
    out: dict[str, Any] = {"event_id": str(e.get("id") or "")[:1024], "status": status,
           "etag": str(e.get("etag") or "")[:200], "updated": str(e.get("updated") or "")[:40],
           "self_response": response, "organizer_self": organizer_self, "calendar_id": "primary"}
    if status != "cancelled":
        out.update(title=str(e.get("summary") or "")[:300], start=_when(e.get("start")),
                   end=_when(e.get("end")), links=links(e, hosts))
        out["video_url"] = video_link(e) or (out["links"][0] if out["links"] else None)
    return out


def _page_cursor(query: dict, page: str) -> str:
    """The cursor of a read stopped before `page`: the query its pages belong to (a sync token or the first read's
    window) and the page token, as base64url JSON."""
    held = {k: query[k] for k in ("syncToken", "timeMin", "timeMax") if k in query}
    raw = json.dumps({"query": held, "page": page}, separators=(",", ":")).encode()
    return PAGE_CURSOR + base64.urlsafe_b64encode(raw).decode()


def _read_page_cursor(cursor: str) -> Optional[tuple]:
    """(query, page) of a cursor `_page_cursor` wrote; None when it cannot be read."""
    try:
        held = json.loads(base64.urlsafe_b64decode(cursor[len(PAGE_CURSOR):].encode()))
        query, page = held["query"], held["page"]
    except (ValueError, TypeError, KeyError):
        return None
    if not (isinstance(page, str) and page and isinstance(query, dict) and query
            and set(query) <= {"syncToken", "timeMin", "timeMax"} and all(isinstance(v, str) for v in query.values())):
        return None
    return query, page


def calendar_changes(value: dict, cursor: Optional[str], *, http=None, now: Optional[datetime] = None,
                     hosts: Optional[tuple] = None) -> dict:
    """``{items, cursor, resync_required}`` — what changed since ``cursor`` (or the bounded first read)."""
    if hosts is None:
        hosts = declared_hosts()
    if http is None:
        with httpx.Client(timeout=15, follow_redirects=False) as session:
            return calendar_changes(value, cursor, http=session, now=now, hosts=hosts)
    base = {"singleEvents": "true", "showDeleted": "true", "maxResults": PAGE_SIZE}
    page = ""
    resuming = False
    if cursor and cursor.startswith(PAGE_CURSOR):
        resumed = _read_page_cursor(cursor)
        if resumed is None:
            return {"items": [], "cursor": None, "resync_required": True}
        query, page = resumed
        base.update(query)
        resuming = True
    elif cursor:
        base["syncToken"] = cursor
    else:
        t = now or datetime.now(timezone.utc)
        base.update(timeMin=(t - FIRST_BACK).isoformat(), timeMax=(t + FIRST_AHEAD).isoformat())
    items: list = []
    for _ in range(PAGES_MAX):
        params = dict(base, **({"pageToken": page} if page else {}))
        try:
            response = http.get(EVENTS, params=params, headers=bearer(value))
        except NO_ANSWER:
            raise UpstreamFault("provider", "unreachable", "Calendar is unavailable; the provider could not be reached") from None
        except httpx.HTTPError:
            raise UpstreamFault("provider", "bad_answer", "Calendar is unavailable; the provider answered unreadably") from None
        if response.status_code == 410 or (resuming and response.status_code in (400, 404)):
            # A stale sync token, or a page token Google no longer takes: start again without a cursor.
            return {"items": [], "cursor": None, "resync_required": True}
        resuming = False
        if response.status_code in (401, 403):
            raise ProviderError("Authorization rejected; reconnect this account")
        if response.status_code != 200:
            raise fault_for_status(response.status_code, "Calendar temporarily unavailable; retry later")
        try:
            data = json.loads(response.content)
        except ValueError:
            raise UpstreamFault("provider", "bad_answer", "Calendar answered unreadably") from None
        items.extend(normalise(e, hosts) for e in (data.get("items") or []) if isinstance(e, dict) and e.get("id"))
        if data.get("nextSyncToken"):
            return {"items": items, "cursor": data["nextSyncToken"], "resync_required": False}
        page = data.get("nextPageToken") or ""
        if not page:
            break
    if page:
        # Out of pages before the sync token: the next read starts at the page this one did not reach.
        resume = _page_cursor(base, page)
        if len(resume) <= CURSOR_MAX:
            return {"items": items, "cursor": resume, "resync_required": False}
    return {"items": items, "cursor": cursor, "resync_required": False}

