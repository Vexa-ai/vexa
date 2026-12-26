"""Provider declarations and fixed adapters.

Provider URLs and scopes are reviewed constants, never caller arguments. The OAuth application
(client id and secret) belongs to the operator and arrives from deployment configuration; user
tokens belong in the credential store. The catalog holds the three providers a product caller can
create: Gmail, Google Calendar, and a custom secret.

A refusal the person can act on is `ProviderError` (answered 409). Google being unreachable, rate
limiting, or answering with something unusable is `UpstreamFault` (502/503): reconnecting
does not fix an outage, so it is never reported as if it would.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import urlencode, urlsplit

import httpx

# The message and draft forms, the calendar feed and the pieces every adapter shares are the broker's own; callers and tests
# address them, and the calendar changes of this folder, as `providers.<name>`.
from ..calls.mail_form import decode_message, draft_message, gmail_web_url
from ..google import calendar_sync, providers as engine
from ..google.provider_base import (DRAFT_SCOPE, READ_SCOPE, ProviderError, _NO_ANSWER, _bearer,
                                    _fault_for_status)
from ..outside.faults import UpstreamFault
from .calendar_events import CALENDAR_WRITE_SCOPE, calendar_event, event_id_for, write_calendar_event

__all__ = ["CALENDAR_WRITE_SCOPE", "CATALOG", "DRAFT_SCOPE", "READ_SCOPE", "ProviderError", "account_email", "authorize",
           "calendar_changes", "calendar_event", "create_gmail_draft", "draft_message", "event_id_for", "gmail_web_url",
           "permissions", "read_account", "refresh", "reply_context", "tokens", "video_link", "write_calendar_event"]

CATALOG: dict[str, dict] = {
    "custom_secret": {"label": "Custom secret", "method": "secret"},
    # Reading is the default; changing events is a separate consent the person opts into
    # ("Enable calendar changes"), asked for incrementally on top of the read grant.
    "google_calendar": {"label": "Google Calendar", "method": "oauth", "family": "google",
                        "scopes": ["https://www.googleapis.com/auth/calendar.events.readonly"],
                        "grants": {"calendar_write": ["https://www.googleapis.com/auth/calendar.events"]}},
    "google_email": {"label": "Gmail", "method": "oauth", "family": "google",
                     "scopes": ["https://www.googleapis.com/auth/gmail.readonly",
                                "https://www.googleapis.com/auth/gmail.compose"]},
}
AUTHORIZE = {"google": "https://accounts.google.com/o/oauth2/v2/auth"}
TOKEN = {"google": "https://oauth2.googleapis.com/token"}
#: The permissions a connection row reports, by the scope that grants each.
PERMISSIONS = {"drafts": DRAFT_SCOPE, "calendar_write": CALENDAR_WRITE_SCOPE}


def permissions(provider: str, scope: str) -> list[str]:
    """The optional permissions a stored grant carries, by name (`ConnectionRow.permissions`)."""
    granted = set((scope or "").split())
    wanted = {"google_email": ("drafts",), "google_calendar": ("calendar_write",)}.get(provider, ())
    return [name for name in wanted if PERMISSIONS[name] in granted]


def family(provider: str) -> str:
    return CATALOG[provider].get("family", "")


def scopes_for(provider: str, grant: str = "") -> list[str]:
    """The scopes one consent asks for: the provider's base scopes, plus an opted-in grant's."""
    item = CATALOG[provider]
    extra = item.get("grants", {}).get(grant, []) if grant else []
    if grant and not extra:
        raise ProviderError("This permission does not apply to this connection")
    return item["scopes"] + extra


def authorize(provider: str, client: dict, redirect: str, state: str, challenge: str, grant: str = "") -> str:
    item = CATALOG[provider]
    args = {"client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(scopes_for(provider, grant)), "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "select_account consent"}
    if grant:
        args["include_granted_scopes"] = "true"
    return AUTHORIZE[item["family"]] + "?" + urlencode(args)


def _exchange(provider: str, grant: str, http, ask) -> dict:
    """``ask(block, session)``: the shared OAuth engine asked about this provider, over this folder's own connection. No ceiling:
    `include_granted_scopes` answers with what the person gave the operator's application before."""
    block = {"token": TOKEN[CATALOG[provider]["family"]], "scopes": scopes_for(provider, grant)}
    if http is not None:
        return ask(block, http)
    with httpx.Client(timeout=15, follow_redirects=False) as session:
        return ask(block, session)


def tokens(provider: str, client: dict, *, code=None, verifier=None, redirect=None, refresh=None, http=None,
           grant: str = "") -> dict:
    return _exchange(provider, grant, http, lambda block, session: engine.tokens(
        block, client, ceiling=engine.ANY_SCOPE, code=code, verifier=verifier, redirect=redirect, refresh=refresh, http=session))


def refresh(provider: str, client: dict, value: dict) -> dict:
    return _exchange(provider, "", None, lambda block, session: engine.refresh(
        block, client, value, ceiling=engine.ANY_SCOPE, http=session))


#: The answers that are refusals the person can act on. Any other non-200 answer is a fault.
_PROVIDER_STATUS = {
    400: "Provider rejected the request arguments; check query, page token and date range",
    401: "Authorization rejected; reconnect this account",
    403: "Provider refused access; check granted scopes and API enablement",
    404: "Requested message or calendar was not found",
}


#: Where a meeting link may point. Anything else is not a meeting link.
VIDEO_HOSTS = ("meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com", "meet.jit.si")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
#: The only hosts a calendar event's `htmlLink` may name to be passed on as `web_url`.
CALENDAR_LINK_HOSTS = frozenset({"calendar.google.com", "www.google.com"})
_MESSAGES = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
_EVENT_KEYS = ("id", "summary", "description", "start", "end", "location", "htmlLink", "status", "attendees",
               "organizer", "creator", "recurringEventId", "originalStartTime", "updated", "attendeesOmitted")


def calendar_web_url(link) -> str:
    """An event's Google `htmlLink`, passed through only as an https URL on a Google Calendar host."""
    if not isinstance(link, str) or len(link) > 2048:
        return ""
    try:
        parts = urlsplit(link)
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme != "https" or parts.hostname not in CALENDAR_LINK_HOSTS or port is not None \
            or parts.username is not None or parts.password is not None or parts.netloc != parts.hostname:
        return ""
    return link


def video_link(e: dict) -> str | None:
    """The event's meeting link: the conference's video entry point (an add-on puts its link only there), else `hangoutLink`, else
    the first link in location or description, each only on a meeting host. https only, no credentials."""
    found = calendar_sync.links(e, VIDEO_HOSTS)
    return found[0] if found else None


def calendar_changes(value: dict, cursor: str | None, *, http=None, now: datetime | None = None) -> dict:
    """``{items, cursor, resync_required}``: the broker's calendar feed, each change with the one meeting link `video_link` picks
    as its ``video_url`` and no list of links."""
    out = calendar_sync.calendar_changes(value, cursor, http=http, now=now, hosts=VIDEO_HOSTS)
    for item in out["items"]:
        if "links" in item:
            found = item.pop("links")
            item["video_url"] = found[0] if found else None
    return out


def _get(http, value, url, params):
    """One GET of an account read, at most 2 MB of JSON."""
    try:
        with http.stream("GET", url, params=params,
                         headers={"Authorization": "Bearer " + value["access_token"]}) as response:
            if response.status_code in _PROVIDER_STATUS:
                raise ProviderError(_PROVIDER_STATUS[response.status_code])
            if response.status_code == 429:
                raise _fault_for_status(429, "Provider rate limit reached; retry later")
            if response.status_code != 200:
                raise _fault_for_status(response.status_code, "Provider temporarily unavailable; retry later")
            raw = b""
            for chunk in response.iter_bytes():
                raw += chunk
                if len(raw) > 2_000_000:
                    raise ProviderError("Provider response too large; narrow the request")
            return json.loads(raw)
    except _NO_ANSWER:
        raise UpstreamFault("provider", "unreachable", "Account read is unavailable; the provider could not be reached") from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise UpstreamFault("provider", "bad_answer", "Account read is unavailable; the provider answered with an unreadable response") from None


def _message(get, account, mid, full=False, data=None) -> dict:
    if not _ID.fullmatch(mid):
        raise ProviderError("Invalid message ID")
    data = data if data is not None else get(_MESSAGES + "/" + mid, {"format": "full" if full else "metadata"})
    return decode_message(data, full=full, account=account)


def _thread(get, account, thread_id, limit, page_token) -> dict:
    if not _ID.fullmatch(thread_id):
        raise ProviderError("Invalid thread ID")
    data = get("https://gmail.googleapis.com/gmail/v1/users/me/threads/" + thread_id, {"format": "full"})
    try:
        offset = int(page_token or "0")
    except ValueError:
        raise ProviderError("Invalid thread offset") from None
    if offset < 0:
        raise ProviderError("Invalid thread offset")
    rows = data.get("messages", [])
    for row in rows:  # a thread's messages link to the thread they were read from
        if isinstance(row, dict) and not row.get("threadId"):
            row["threadId"] = data.get("id")
    more = offset + limit < len(rows)
    page = [_message(get, account, m["id"], True, m) for m in rows[offset:offset + limit]]
    drafts = _thread_drafts(get, [m["id"] for m in page if m["is_draft"]])
    for m in page:
        if m["id"] in drafts:
            m["draft_id"] = drafts[m["id"]]
    return {"thread_id": data.get("id"), "messages": page,
            "drafts": [{"draft_id": drafts[m["id"]], "message_id": m["id"]} for m in page if m["id"] in drafts],
            "has_more": more, "next_page_token": str(offset + limit) if more else "", "total_messages": len(rows)}


def _event(e: dict) -> dict:
    row = {k: e.get(k) for k in _EVENT_KEYS}
    link = calendar_web_url(e.get("htmlLink"))
    if link:
        row["web_url"] = link
    # derived once here, so "join this call" needs no pasted link
    url = video_link(e)
    if url:
        row["meeting_url"] = url
    return row


def _events(get, time_min, time_max, limit, page_token) -> dict:
    try:
        lo = datetime.fromisoformat(time_min.replace("Z", "+00:00"))
        hi = datetime.fromisoformat(time_max.replace("Z", "+00:00"))
        if not lo.tzinfo or not hi.tzinfo or not 0 < (hi - lo).total_seconds() <= 366 * 86400:
            raise ValueError()
    except ValueError:
        raise ProviderError("Use a timezone-qualified time range of at most one year") from None
    data = get(calendar_sync.EVENTS,
               {"timeMin": time_min, "timeMax": time_max, "maxResults": limit, "singleEvents": "true",
                "orderBy": "startTime", **({"pageToken": page_token} if page_token else {})})
    return {"events": [_event(e) for e in data.get("items", [])[:limit]],
            "has_more": bool(data.get("nextPageToken")), "next_page_token": data.get("nextPageToken", "")}


def read_account(provider, value, action, *, query="", message_id="", time_min="", time_max="",
                 limit=10, page_token="", account="", http=None):
    """On-demand account reads. Fixed hosts and methods, never a general HTTP proxy.

    `account` is the connected address from the broker's own metadata; it only shapes `web_url`."""
    if action not in {"gmail.search", "gmail.read", "gmail.thread", "calendar.events"} or \
            provider != ("google_calendar" if action == "calendar.events" else "google_email"):
        raise ProviderError("Operation does not match this connection")
    if not 1 <= limit <= 20 or len(query) > 500:
        raise ProviderError("Invalid read limits")
    if http is None:
        with httpx.Client(timeout=15, follow_redirects=False) as session:
            return read_account(provider, value, action, query=query, message_id=message_id,
                                time_min=time_min, time_max=time_max, limit=limit,
                                page_token=page_token, account=account, http=session)

    def get(url, params):
        return _get(http, value, url, params)

    if action == "gmail.thread":
        return _thread(get, account, message_id, limit, page_token)
    if action == "gmail.read":
        return {"message": _message(get, account, message_id, True)}
    if action == "calendar.events":
        return _events(get, time_min, time_max, limit, page_token)
    data = get(_MESSAGES, {"q": query, "maxResults": limit, **({"pageToken": page_token} if page_token else {})})
    return {"messages": [_message(get, account, m["id"]) for m in data.get("messages", [])[:limit]],
            "has_more": bool(data.get("nextPageToken")), "next_page_token": data.get("nextPageToken", "")}


def _thread_drafts(get, message_ids) -> dict:
    """Draft id by message id for the draft messages of one thread page. Gmail names a draft by a
    draft id distinct from its message id, and only the drafts listing maps one to the other; it is
    read only when the page holds a draft, and for a bounded number of pages."""
    wanted, token = set(message_ids), ""
    found: dict[str, str] = {}
    for _ in range(5):
        if not wanted - set(found):
            break
        data = get("https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                   {"maxResults": 500, **({"pageToken": token} if token else {})})
        for d in data.get("drafts") or []:
            mid = str((d.get("message") or {}).get("id") or "")
            if mid in wanted and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(d.get("id", ""))):
                found[mid] = d["id"]
        token = data.get("nextPageToken") or ""
        if not token:
            break
    return found


def _replied(value, thread_id: str, in_reply_to: str, http) -> dict:
    """The headers, by lower-case name, of the message a reply answers: ``in_reply_to``, else the thread's last."""
    params = [("format", "metadata"), ("metadataHeaders", "Message-ID"),
              ("metadataHeaders", "References"), ("metadataHeaders", "Subject")]
    base = "https://gmail.googleapis.com/gmail/v1/users/me/"
    try:
        response = http.get(base + ("messages/" + in_reply_to if in_reply_to else "threads/" + thread_id), params=params,
                            headers=_bearer(value))
        if response.status_code == 404:
            raise ProviderError("Thread or message not found; use ids from a Gmail read")
        if response.status_code in (400, 401, 403):
            raise ProviderError("Thread could not be read; check account permissions")
        if response.status_code != 200:
            raise _fault_for_status(response.status_code, "Thread could not be read; retry later")
        data = response.json()
        message = data if in_reply_to else (data.get("messages") or [None])[-1]
        if not message or message.get("threadId", thread_id if not in_reply_to else None) != thread_id:
            raise ProviderError("That message is not in this thread")
        return {h["name"].lower(): h.get("value", "") for h in message.get("payload", {}).get("headers", [])}
    except _NO_ANSWER:
        raise UpstreamFault("provider", "unreachable", "Thread could not be read; retry later") from None
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise UpstreamFault("provider", "bad_answer", "Thread could not be read; retry later") from None


def reply_context(value, thread_id: str, in_reply_to: str = "", *, http) -> dict:
    """What a reply in ``thread_id`` needs: the replied-to message's Message-ID, References and
    Subject. ``in_reply_to`` names that message (a Gmail message id from a read); empty means the
    thread's last message. A message outside the thread is refused."""
    if not _ID.fullmatch(thread_id) or (in_reply_to and not _ID.fullmatch(in_reply_to)):
        raise ProviderError("Invalid thread or message ID")
    headers = _replied(value, thread_id, in_reply_to, http)
    mid = headers.get("message-id", "").strip()
    if any(c in mid for c in "\r\n") or not re.fullmatch(r"<[^<>\s]{1,900}>", mid):
        raise ProviderError("The replied-to message has no usable Message-ID")
    refs = " ".join(r for r in headers.get("references", "").split() if re.fullmatch(r"<[^<>\s]{1,900}>", r))
    subject = " ".join(headers.get("subject", "").splitlines()).strip()      # one line, whatever breaks its sender put in it
    return {"thread_id": thread_id, "message_id": mid, "references": (refs + " " + mid).strip()[-8000:],
            "subject": subject}


def _draft_call(http, method, url, value, payload, *, created: bool) -> dict:
    """POST (create) or PUT (update) a draft; never the send endpoint."""
    unknown = "Draft outcome unknown; check Gmail Drafts before retrying"
    try:
        response = http.request(method, url, headers=_bearer(value), json=payload)
        if response.status_code == 404 and not created:
            raise ProviderError("Draft not found in Gmail; it may have been sent or deleted")
        if response.status_code in (400, 401, 403):
            raise ProviderError("Draft creation failed; check account permissions")
        if response.status_code not in (200, 201):
            raise _fault_for_status(response.status_code, unknown)
        data = response.json()
        if not data.get("id"):
            raise UpstreamFault("provider", "bad_answer", "Draft outcome unknown; do not retry automatically")
        message = data.get("message", {}) or {}
        out = {"draft_id": data["id"], "message_id": message.get("id"),
               "status": "draft_created" if created else "draft_updated", "sent": False}
        if message.get("threadId"):
            out["thread_id"] = message["threadId"]
        return out
    except _NO_ANSWER:
        raise UpstreamFault("provider", "unreachable", unknown) from None
    except (httpx.HTTPError, ValueError, AttributeError):
        raise UpstreamFault("provider", "bad_answer", unknown) from None


def create_gmail_draft(value, recipient, subject, body, *, cc=(), bcc=(), thread_id="", in_reply_to="",
                       attachments=(), draft_id="", http=None):
    """Create (or, with ``draft_id``, replace) an unsent Gmail draft. Never sends."""
    if DRAFT_SCOPE not in value.get("scope", "").split():
        raise ProviderError("Draft permission required")
    if http is None:
        with httpx.Client(timeout=20, follow_redirects=False) as session:
            return create_gmail_draft(value, recipient, subject, body, cc=cc, bcc=bcc, thread_id=thread_id,
                                      in_reply_to=in_reply_to, attachments=attachments, draft_id=draft_id,
                                      http=session)
    if any(c in recipient + subject for c in "\r\n"):
        raise ProviderError("Use one valid recipient and a single-line subject")
    reply = reply_context(value, thread_id, in_reply_to, http=http) if thread_id else None
    raw = draft_message(recipient, subject, body, cc=cc, bcc=bcc, reply=reply, attachments=attachments)
    message = {"raw": raw, **({"threadId": thread_id} if reply else {})}
    base = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
    if draft_id:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", draft_id):
            raise ProviderError("Invalid draft ID")
        return _draft_call(http, "PUT", base + "/" + draft_id, value, {"id": draft_id, "message": message},
                           created=False)
    return _draft_call(http, "POST", base, value, {"message": message}, created=True)


def account_email(provider, value, *, http=None):
    if provider != "google_email" or READ_SCOPE not in value.get("scope", "").split():
        return ""
    try:
        if http is None:
            with httpx.Client(timeout=10, follow_redirects=False) as session:
                return account_email(provider, value, http=session)
        response = http.get("https://gmail.googleapis.com/gmail/v1/users/me/profile",
                            headers={"Authorization": "Bearer " + value["access_token"]})
        if response.status_code != 200:
            return ""
        email = response.json().get("emailAddress", "")
        return email[:320] if isinstance(email, str) else ""
    except (httpx.HTTPError, ValueError, KeyError):
        return ""
