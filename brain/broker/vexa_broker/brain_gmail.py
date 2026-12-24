"""The brain's Gmail connections over broker.v1: grants, reads and drafts, and never a send.

Each mailbox is its own declared connection (`gmail-info`, `gmail-operator`, ...), named in the
broker's configuration with the one address it may connect and the one brain collection its mail
lands in; no two connections share an address or a collection, so a Grant, a credential and a
collection never span two mailboxes.

A Grant (broker.v1 `grant`) names its calls, and its calls decide its one Google scope: the three
reads need `gmail.readonly` (Google itself refuses a send with it), `gmail.drafts.create` needs
`gmail.compose`. A Grant naming calls of both kinds is refused, so a reader never carries compose.

This module holds pure checks and the fixed Gmail calls. It never names a Gmail send endpoint; the
build check (tests/test_brain_gmail_nosend.py) fails if any file of this folder does.
"""
from __future__ import annotations

import json
import re
import threading
import time as _time_mod
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx

from .provider_base import _NO_ANSWER, DRAFT_SCOPE, READ_SCOPE, ProviderError, _address

#: The calls a Gmail connection declares, by the one scope each needs. Nothing else is declared.
READ_CALLS = ("gmail.history.list", "gmail.messages.list", "gmail.messages.get")
DRAFT_CALLS = ("gmail.drafts.create",)
SCOPE_OF = {**{c: READ_SCOPE for c in READ_CALLS}, **{c: DRAFT_SCOPE for c in DRAFT_CALLS}}
#: The broker's own cap on a Gmail Grant's life (broker.v1 allows 365 days).
MAX_DAYS = 90
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"

_CONNECTION = re.compile(r"gmail-[a-z0-9][a-z0-9-]{0,40}")
_COLLECTION = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
GRANT_FIELDS = frozenset({"kind", "connection", "person", "automation", "expires", "calls"})
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


from .grants import Failed, Refused  # noqa: E402 — broker.v1's two refusal classes, for every Connection (grants.py)


@dataclass(frozen=True)
class Mailbox:
    connection: str
    address: str
    collection: str


def mailboxes(raw: str) -> dict[str, Mailbox]:
    """The declared Gmail connections from the broker's configuration (a JSON list of
    {connection, mailbox, collection}). Refuses a malformed entry and any shared address or
    collection, so one mailbox's mail can never be routed into another's collection. An empty
    string is not JSON: a deployment with no mailboxes leaves the setting unset (routes_request)."""
    try:
        rows = json.loads(raw)
    except ValueError:
        raise ValueError("gmail mailboxes: not JSON") from None
    if not isinstance(rows, list) or len(rows) > 8:
        raise ValueError("gmail mailboxes: a list of at most 8")
    out: dict[str, Mailbox] = {}
    seen_addr, seen_coll = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"connection", "mailbox", "collection"}:
            raise ValueError("gmail mailboxes: each entry is exactly {connection, mailbox, collection}")
        name, addr, coll = row["connection"], row["mailbox"], row["collection"]
        if not isinstance(name, str) or not _CONNECTION.fullmatch(name):
            raise ValueError("gmail mailboxes: bad connection name")
        if not isinstance(coll, str) or not _COLLECTION.fullmatch(coll):
            raise ValueError("gmail mailboxes: bad collection name")
        try:
            addr = _address(addr if isinstance(addr, str) else "").lower()
        except ProviderError:
            raise ValueError("gmail mailboxes: bad mailbox address") from None
        if name in out or addr in seen_addr or coll in seen_coll:
            raise ValueError("gmail mailboxes: a connection, mailbox or collection is named twice")
        seen_addr.add(addr)
        seen_coll.add(coll)
        out[name] = Mailbox(name, addr, coll)
    return out


def scope_for(calls) -> str:
    """The one Google scope a Grant's `calls` need. `calls` is required on a Gmail Grant; every
    call must be declared, and all of one kind (reads, or the draft)."""
    if not isinstance(calls, list) or not calls or len(calls) > 4:
        raise Refused("grant_calls_required")
    if any(not isinstance(c, str) or c not in SCOPE_OF for c in calls):
        raise Refused("grant_call_undeclared")
    if len(calls) != len(set(calls)):
        raise Refused("grant_calls_required")
    scopes = {SCOPE_OF[c] for c in calls}
    if len(scopes) != 1:
        raise Refused("grant_mixed_calls")
    return scopes.pop()


def _time(value) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError
    return t


def _grant_body(grant, gid) -> dict:
    if not isinstance(grant, dict) or grant.get("id") != gid:
        raise Refused("grant_mismatch")
    body = grant.get("body")
    if not isinstance(body, dict) or body.get("kind") != "Grant" or not set(body) <= GRANT_FIELDS:
        raise Refused("grant_mismatch")
    if not isinstance(body.get("automation"), str) or not _UUID.fullmatch(body["automation"]):
        raise Refused("grant_mismatch")
    return body


def _check_expiry(grant: dict, body: dict, now) -> None:
    try:
        written, expires = _time(grant.get("at")), _time(body.get("expires"))
    except (ValueError, TypeError):
        raise Refused("grant_expired") from None
    if expires > written + timedelta(days=MAX_DAYS) or now() >= expires:   # now: a callable, read last
        raise Refused("grant_expired")


def _newest_state(states) -> dict:
    if not isinstance(states, list) or not states or not all(isinstance(x, dict) for x in states):
        raise Refused("grant_inactive")
    for x in states:
        xb = x.get("body")
        if not isinstance(xb, dict) or xb.get("state") in ("expired", "revoked"):
            raise Refused("grant_inactive")
    return states[0]


def check_grant(*, request: dict, grant: dict, states: list, boxes: dict, broker_id: str,
                now: datetime) -> Mailbox:
    """broker.v1 "the broker checks the same before it uses a credential", for a Gmail connection.

    `request`: the verified request (connection, call, as, grant, run_as).
    `grant`: the Grant node as the core answers it: {id, by, at, body}. `at` is when it was written.
    `states`: ALL its `grant_state` facts, newest first (the core's fact order; the caller passes
    them unfiltered), each {body: {kind, state, at}, by}. Any `expired` or `revoked` ends the Grant
    for good (broker.v1: a new connect is a new Grant), whatever comes after it.
    `broker_id`: the broker's own identity: only it may write `active`.
    Returns the connection's Mailbox; raises Refused with a fixed reason otherwise."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    box = boxes.get(request.get("connection"))
    if box is None:
        raise Refused("undeclared_connection")
    call = request.get("call")
    if not isinstance(call, str) or call not in SCOPE_OF:
        raise Refused("undeclared_call")
    person, run_as = request.get("as"), request.get("run_as")
    gid = request.get("grant")
    if not all(isinstance(v, str) and _UUID.fullmatch(v) for v in (person, gid, run_as)):
        raise Refused("grant_required")
    body = _grant_body(grant, gid)
    # broker.v1: a Grant whose writer is not the person is void
    if grant.get("by") != person or body.get("person") != person:
        raise Refused("grant_void")
    if body.get("connection") != box.connection:
        raise Refused("grant_mismatch")
    if body.get("automation") != run_as:
        raise Refused("grant_run_as")
    calls = body.get("calls")
    scope_for(calls)
    if call not in calls:  # type: ignore[operator]  # scope_for(calls) above refuses a non-list
        raise Refused("grant_call")
    _check_expiry(grant, body, lambda: now)
    newest = _newest_state(states)
    sb = newest.get("body")
    if not isinstance(sb, dict) or sb.get("kind") != "grant" or sb.get("state") != "active" \
            or newest.get("by") != broker_id:
        raise Refused("grant_inactive")
    return box


def authorize_url(*, calls, client_id: str, redirect: str, state: str, challenge: str, mailbox: Mailbox) -> str:
    """Google's consent for one Gmail Grant: exactly the scope its calls need and nothing more.
    Never `include_granted_scopes`: Google would then fold earlier grants (compose) into this
    token, and a reader would carry send rights it never needs."""
    args = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": scope_for(calls), "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "access_type": "offline",
            "prompt": "select_account consent", "login_hint": mailbox.address}
    return AUTHORIZE_URL + "?" + urlencode(args)


def check_consent(*, calls, granted_scope: str, account: str, mailbox: Mailbox) -> str:
    """At the callback: the granted scope set must EQUAL the Grant's one scope (a superset is
    refused), and the signed-in account must be the connection's mailbox. On a refusal the caller
    revokes the token at Google and writes no `active`. `account` is Gmail's own profile answer
    (GET /gmail/v1/users/me/profile, readable with either scope; the one consent-time read the
    build check allows besides the four calls), never a caller argument."""
    want = scope_for(calls)
    got = {s.lower() for s in (granted_scope or "").split()}
    if got != {want.lower()}:
        raise Refused("consent_scope_not_exact")
    if not isinstance(account, str) or account.strip().lower() != mailbox.address:
        raise Refused("account_mismatch")
    return want


# ---------------------------------------------------------------------------------------------
# The outbound Gmail client and its guard, and the three reads.
# ---------------------------------------------------------------------------------------------

GMAIL_HOST = "gmail.googleapis.com"
_ID = r"[A-Za-z0-9_-]{1,128}"
#: THE RUNTIME GUARD's allowlist: every request the brain's Gmail client may send, by method and
#: exact path. The four declared calls, plus the profile read the consent check uses (§1, the
#: account match). Anything else — any other path, host or method — is refused before it leaves.
#: Gmail's own verbs under /messages/ are never a message id (defence in depth: GET-only today).
_RESERVED = r"(?!(?:send|import|insert|batchDelete|batchModify|trash|untrash|modify)$)"
ALLOWED: tuple[tuple[str, re.Pattern[str], frozenset[str]], ...] = (
    ("GET", re.compile(r"/gmail/v1/users/me/history"),
     frozenset({"startHistoryId", "historyTypes", "labelId", "maxResults"})),
    ("GET", re.compile(r"/gmail/v1/users/me/messages"), frozenset({"q", "maxResults"})),
    ("GET", re.compile(r"/gmail/v1/users/me/messages/" + _RESERVED + _ID), frozenset({"format"})),
    ("POST", re.compile(r"/gmail/v1/users/me/drafts"), frozenset()),
    ("GET", re.compile(r"/gmail/v1/users/me/profile"), frozenset()),
)
#: Headers that could make Google treat a request as another method or path.
_FORBIDDEN_HEADERS = ("x-http-method-override", "x-http-method", "x-method-override")
MAX_ANSWER = 2_000_000


def allowed(method: str, host: str, path: str, query_keys=frozenset()) -> bool:
    return host == GMAIL_HOST and any(method == m and rx.fullmatch(path) and set(query_keys) <= keys
                                      for m, rx, keys in ALLOWED)


class GuardTransport(httpx.BaseTransport):
    """Wraps the real transport. Every request is checked against ALLOWED on its final URL
    (scheme https, host, exact raw path, no userinfo, default port) before the inner transport
    sees it; a refusal raises and nothing is sent. Redirects are never followed by the client."""

    def __init__(self, inner: httpx.BaseTransport):
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.raw_path.split(b"?", 1)[0].decode("ascii", "replace")
        keys = {k for k, _ in url.params.multi_items()}
        if url.scheme != "https" or url.userinfo or url.port not in (None, 443) \
                or any(h in request.headers for h in _FORBIDDEN_HEADERS) \
                or not allowed(request.method, url.host, path, keys):
            raise Refused("guard_refused")
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def gmail_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """The ONLY client the brain's Gmail calls use: guarded, no redirects, 15 s."""
    return httpx.Client(transport=GuardTransport(transport or httpx.HTTPTransport()),
                        timeout=15, follow_redirects=False)


_RATE_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"})


def _google_reason(raw: bytes) -> str:
    """Only Google's fixed error `reason` word, never any other byte of the body."""
    try:
        errors = (json.loads(raw[:20000]).get("error") or {}).get("errors") or []
        word = str((errors[0] or {}).get("reason", "")) if errors else ""
    except (ValueError, AttributeError, TypeError, IndexError):
        return ""
    return word if re.fullmatch(r"[A-Za-z]{1,40}", word) else ""


def _status(code: int, *, not_found: str, raw: bytes = b"") -> None:
    if code in (200, 201):
        return
    if code == 404:
        raise Refused(not_found)
    if code == 401:
        # the access token lapsed: the door refreshes it (under the store lock) and asks again
        raise Failed("token_expired", 1)
    if code == 403 and _google_reason(raw) in _RATE_REASONS:
        raise Failed("rate_limited", 60)
    if code in (400, 403):
        raise Refused("provider_refused")
    if code == 429:
        raise Failed("rate_limited", 60)
    raise Failed("provider_unavailable", 30)


def guarded(http) -> httpx.Client:
    """Every brain Gmail call refuses a client that is not gmail_client()'s."""
    if not isinstance(http, httpx.Client) or not isinstance(getattr(http, "_transport", None), GuardTransport) \
            or http.follow_redirects:
        raise Refused("unguarded_client")
    return http


def bearer(value) -> dict:
    token = value.get("access_token") if isinstance(value, dict) else None
    if not isinstance(token, str) or not token:
        raise Refused("grant_inactive")
    return {"Authorization": "Bearer " + token}


def _get(http: httpx.Client, value: dict, path: str, params: dict, *, not_found: str = "not_found") -> dict:
    headers = bearer(value)
    guarded(http)
    try:
        with http.stream("GET", "https://" + GMAIL_HOST + path, params=params, headers=headers) as response:
            raw = bytearray()
            for chunk in response.iter_bytes():
                raw += chunk
                if len(raw) > MAX_ANSWER:
                    if response.status_code == 200:
                        raise Refused("answer_too_large")
                    break
            _status(response.status_code, not_found=not_found, raw=bytes(raw))
            data = json.loads(bytes(raw))
    except _NO_ANSWER:
        raise Failed("provider_unreachable", 30) from None
    except (httpx.HTTPError, ValueError):
        raise Failed("provider_bad_answer", 30) from None
    if not isinstance(data, dict):
        raise Failed("provider_bad_answer", 30)
    return data


_HISTORY_ID = re.compile(r"[0-9]{1,20}")


def _history_ids(records: list):
    ids, last = [], None
    for record in records[:100]:
        if not isinstance(record, dict):
            continue
        rid = str(record.get("id", ""))
        if _HISTORY_ID.fullmatch(rid):
            last = rid
        for added in record.get("messagesAdded") or []:
            mid = str(((added or {}).get("message") or {}).get("id", ""))
            if re.fullmatch(_ID, mid) and mid not in ids:
                ids.append(mid)
    return ids, last


def history_list(http, value, args: dict) -> dict:
    """gmail.history.list: new inbox messages since the cursor. The caller sets only
    startHistoryId; the rest is fixed. A cursor Gmail no longer knows (404) is `cursor_expired`."""
    if set(args) != {"startHistoryId"} or not isinstance(args["startHistoryId"], str) \
            or not _HISTORY_ID.fullmatch(args["startHistoryId"]):
        raise Refused("bad_args")
    data = _get(http, value, "/gmail/v1/users/me/history",
                {"startHistoryId": args["startHistoryId"], "historyTypes": "messageAdded",
                 "labelId": "INBOX", "maxResults": 100}, not_found="cursor_expired")
    records = data.get("history") or []
    if not isinstance(records, list):
        raise Failed("provider_bad_answer", 30)
    ids, last = _history_ids(records)
    more = bool(data.get("nextPageToken")) or len(records) > 100
    current = str(data.get("historyId", ""))
    if more and not last:
        raise Failed("provider_bad_answer", 30)     # never jump the cursor past unread pages
    cursor = last if more else current
    if not _HISTORY_ID.fullmatch(cursor or ""):
        raise Failed("provider_bad_answer", 30)
    return {"message_ids": ids, "cursor": cursor, "has_more": more}


def messages_list(http, value, args: dict) -> dict:
    """gmail.messages.list (resync after cursor_expired): the last two days of the inbox, never
    spam or trash, query fixed. The new cursor is read FIRST (profile historyId), so nothing that
    arrives during the listing is skipped; a message seen twice writes nothing new (unique keys)."""
    if args:
        raise Refused("bad_args")
    profile = _get(http, value, "/gmail/v1/users/me/profile", {})
    cursor = str(profile.get("historyId", ""))
    if not _HISTORY_ID.fullmatch(cursor):
        raise Failed("provider_bad_answer", 30)
    data = _get(http, value, "/gmail/v1/users/me/messages",
                {"q": "in:inbox newer_than:2d -in:spam -in:trash", "maxResults": 100})
    ids = []
    for m in (data.get("messages") or [])[:100]:
        mid = str((m or {}).get("id", "")) if isinstance(m, dict) else ""
        if re.fullmatch(_ID, mid) and mid not in ids:
            ids.append(mid)
    # A resync reads at most the 100 newest inbox messages of two days; `truncated` says plainly
    # that older ones in that window were not listed (no page argument is declared).
    more = bool(data.get("nextPageToken"))
    return {"message_ids": ids, "cursor": cursor, "has_more": more, "truncated": more}


_AUTHSERV = "mx.google.com"


def mail_auth(headers: list) -> str:
    """pass / fail / none from the FIRST Authentication-Results header only (Gmail prepends its own
    on receipt; anything below may be the sender's). Its authserv-id must be mx.google.com, or the
    answer is none. Each `;` clause is read only by its leading `method=result` token, comments
    removed first, the first result of a method winning: text a sender controls (a mailfrom, a
    comment) can never supply a result. fail if DMARC or SPF failed; pass only if DMARC passed."""
    first = next((h for h in headers or [] if isinstance(h, dict)
                  and str(h.get("name", "")).lower() == "authentication-results"), None)
    if first is None:
        return "none"
    value = re.sub(r"\([^()]*\)", " ", str(first.get("value", ""))[:4000])
    clauses = value.split(";")
    if clauses[0].strip().lower() != _AUTHSERV:
        return "none"
    found: dict[str, str] = {}
    for clause in clauses[1:]:
        m = re.match(r"\s*(spf|dmarc)\s*=\s*([a-zA-Z]+)\b", clause)
        if m:
            found.setdefault(m.group(1).lower(), m.group(2).lower())
    if "fail" in (found.get("dmarc"), found.get("spf")):
        return "fail"
    if found.get("dmarc") == "pass":
        return "pass"
    return "none"


def messages_get(http, value, args: dict, *, mailbox: Mailbox) -> dict:
    """gmail.messages.get: one message, format full, in the reviewed decoded shape plus `auth`."""
    from .providers import decode_message  # noqa: PLC0415 (providers imports nothing from here)

    if set(args) != {"id"} or not isinstance(args["id"], str) or not re.fullmatch(_ID, args["id"]):
        raise Refused("bad_args")
    data = _get(http, value, "/gmail/v1/users/me/messages/" + args["id"], {"format": "full"})
    try:
        out = decode_message(data, full=True, account=mailbox.address)
        out["auth"] = mail_auth((data.get("payload") or {}).get("headers"))  # type: ignore[arg-type]  # a bad shape raises the caught AttributeError/TypeError
    except (AttributeError, KeyError, TypeError):
        raise Failed("provider_bad_answer", 30) from None
    out["mailbox"] = mailbox.address
    return out


# ---------------------------------------------------------------------------------------------
# Create drafts. Never sends: the only write is POST /users/me/drafts.
# ---------------------------------------------------------------------------------------------

DRAFT_ARGS = frozenset({"to", "cc", "subject", "body", "thread", "in_reply_to", "references"})
DRAFTS_PER_HOUR = 20
_MSG_ID = re.compile(r"<[!-;=?-~]{1,900}>")          # printable ASCII, no space, < or >
_PRINTABLE_ASCII = re.compile(r"[!-~]{3,320}")


class DraftCap:
    """At most DRAFTS_PER_HOUR drafts per Grant in any rolling hour, and one draft per request_id
    (= one per Reply step). Taken BEFORE the call leaves; given back only when Gmail certainly did
    not create it (401, 429, 400/403/404, a connect error before anything was sent). In memory: the broker runs one replica, and a restart
    can at worst allow one more hour's 20 (the kept-answer store of the /request door keeps the
    one-per-request_id rule across restarts)."""

    def __init__(self, per_hour: int = DRAFTS_PER_HOUR, clock=_time_mod.monotonic):
        self.per_hour, self.clock = per_hour, clock
        self._lock = threading.Lock()
        self._times: dict[str, list[float]] = {}
        self._requests: dict[str, tuple[str, float]] = {}

    def take(self, grant_id: str, request_id: str) -> None:
        with self._lock:
            now = self.clock()
            # the kept-answer window: older request ids are the /request door's to remember
            for rid in [r for r, (_, t) in self._requests.items() if now - t >= 86400]:
                del self._requests[rid]
            if request_id in self._requests:
                raise Refused("already_drafted")
            times = [t for t in self._times.get(grant_id, []) if now - t < 3600]
            if len(times) >= self.per_hour:
                self._times[grant_id] = times
                raise Refused("draft_cap")
            times.append(now)
            self._times[grant_id] = times
            self._requests[request_id] = (grant_id, now)

    def give_back(self, grant_id: str, request_id: str) -> None:
        """Removes exactly this request's slot, never another request's."""
        with self._lock:
            entry = self._requests.pop(request_id, None)
            if entry is None or entry[0] != grant_id:
                return
            times = self._times.get(grant_id, [])
            if entry[1] in times:
                times.remove(entry[1])


def _in_reply(thread: str, irt: str, rs: str) -> str:
    # a reply: all of thread and in_reply_to, refs optional (defaults to in_reply_to)
    if not re.fullmatch(_ID, thread) or not _MSG_ID.fullmatch(irt) or len(rs) > 8000:
        raise Refused("bad_args")
    parts = rs.split()
    if not all(_MSG_ID.fullmatch(r) for r in parts):
        raise Refused("bad_args")
    if irt not in parts:
        parts.append(irt)
    return " ".join(parts)[-8000:]


def _check_shape(strs: tuple, to, body, subject, cc) -> None:
    if not all(isinstance(v, str) for v in strs):
        raise Refused("bad_args")
    if not isinstance(cc, list) or len(cc) > 5 or not all(isinstance(a, str) for a in cc):
        raise Refused("bad_args")
    if len(body) > 50000 or len(subject) > 900 or not subject.isprintable():
        raise Refused("bad_args")
    if not all(_PRINTABLE_ASCII.fullmatch(a) for a in [to, *cc]):
        raise Refused("bad_args")


def _draft_args(args: dict) -> dict:
    """The draft's arguments, checked in the broker (they come from a Message node, i.e. mail)."""
    if not isinstance(args, dict) or not set(args) <= DRAFT_ARGS or not {"to", "body"} <= set(args):
        raise Refused("bad_args")
    to, body = args["to"], args["body"]
    subject = args.get("subject", "")
    cc = args.get("cc") or []
    thread, irt, refs = args.get("thread", ""), args.get("in_reply_to", ""), args.get("references", "")
    if isinstance(cc, str):
        cc = [cc]
    _check_shape((to, body, subject, thread, irt, refs), to, body, subject, cc)
    try:
        to = _address(to)
        cc = [_address(a) for a in cc]
    except ProviderError:
        raise Refused("bad_args") from None
    if any(c in irt + refs + thread for c in "\r\n"):
        raise Refused("bad_args")
    if thread or irt or refs:
        refs = _in_reply(thread, irt, refs)
    return {"to": to, "cc": cc, "subject": subject, "body": body, "thread": thread,
            "in_reply_to": irt, "references": refs}


def drafts_create(http, value, args: dict, *, request_id: str, grant_id: str, cap: DraftCap) -> dict:
    """gmail.drafts.create under a drafter Grant: the broker builds the MIME message itself (the
    reviewed draft_message: one To, at most 5 Cc, no Bcc, no attachments, plain text). An outcome
    Gmail may have accepted but did not confirm (5xx, timeout, unreadable answer) is refused with
    `check_drafts`, never failed, so it is not retried blindly; the draft carries X-Vexa-Request-Id."""
    from .providers import draft_message  # noqa: PLC0415

    if not isinstance(request_id, str) or not _UUID.fullmatch(request_id) \
            or not isinstance(grant_id, str) or not _UUID.fullmatch(grant_id):
        raise Refused("bad_args")
    if DRAFT_SCOPE not in str((value or {}).get("scope", "")).split():
        raise Refused("grant_scope")
    a = _draft_args(args)
    headers = bearer(value)
    guarded(http)
    reply = {"message_id": a["in_reply_to"], "references": a["references"], "subject": a["subject"]} \
        if a["thread"] else None
    try:
        raw = draft_message(a["to"], a["subject"], a["body"], cc=a["cc"], reply=reply, request_id=request_id)
    except (ProviderError, ValueError):
        raise Refused("bad_args") from None
    message = {"raw": raw, **({"threadId": a["thread"]} if reply else {})}
    cap.take(grant_id, request_id)
    try:
        response = http.post("https://" + GMAIL_HOST + "/gmail/v1/users/me/drafts", headers=headers,
                             json={"message": message})
        code, content = response.status_code, response.content[:20000]
    except Refused:
        cap.give_back(grant_id, request_id)          # the guard refused: nothing left
        raise
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError):
        cap.give_back(grant_id, request_id)          # nothing reached Gmail
        raise Failed("provider_unavailable", 30) from None
    except (httpx.HTTPError, OSError):
        raise Refused("check_drafts") from None
    if code in (200, 201):
        return _out_of(content)
    if code == 401:
        cap.give_back(grant_id, request_id)
        raise Failed("token_expired", 1)
    if code == 429 or (code == 403 and _google_reason(content) in _RATE_REASONS):
        cap.give_back(grant_id, request_id)
        raise Failed("rate_limited", 60)
    if code in (400, 403, 404):
        cap.give_back(grant_id, request_id)
        raise Refused("provider_refused")
    raise Refused("check_drafts")


def _out_of(content: bytes) -> dict:
    try:
        data = json.loads(content)
        did = str(data.get("id", ""))
        msg = data.get("message") or {}
    except (ValueError, AttributeError):
        raise Refused("check_drafts") from None
    if not re.fullmatch(_ID, did):
        raise Refused("check_drafts")
    out = {"draft_id": did, "sent": False}
    for key, name in (("id", "message_id"), ("threadId", "thread_id")):
        v = str(msg.get(key, "")) if isinstance(msg, dict) else ""
        if re.fullmatch(_ID, v):
            out[name] = v
    return out


# ---------------------------------------------------------------------------------------------
# The consent exchange, so a reader can never come out of it holding send rights.
# ---------------------------------------------------------------------------------------------

TOKEN_HOST = "oauth2.googleapis.com"
_TOKEN_PATHS = ("/token", "/revoke")


class TokenGuardTransport(httpx.BaseTransport):
    """The consent's own client: POST to oauth2.googleapis.com /token or /revoke, nothing else."""

    def __init__(self, inner: httpx.BaseTransport):
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.raw_path.split(b"?", 1)[0].decode("ascii", "replace")
        if url.scheme != "https" or url.userinfo or url.port not in (None, 443) or url.host != TOKEN_HOST \
                or request.method != "POST" or path not in _TOKEN_PATHS or url.query:
            raise Refused("guard_refused")
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def token_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(transport=TokenGuardTransport(transport or httpx.HTTPTransport()),
                        timeout=15, follow_redirects=False)


def revoke_at_google(token_http: httpx.Client, token: str | None, *, why: str = "") -> bool:
    """Ends a token at Google (Google's revoke is idempotent). True when Google said 200. A failure
    is written as a fault line (no token, no address) so the operator can revoke it by hand.
    Google may end the whole user+client authorization: a sibling Grant on the same mailbox then
    gets invalid_grant at its next refresh and ends `expired` (fails closed; stand-witness case)."""
    if not isinstance(token, str) or not token:
        return False
    try:
        ok = token_http.post("https://" + TOKEN_HOST + "/revoke", data={"token": token}).status_code == 200
    except (httpx.HTTPError, Refused):
        ok = False
    if not ok:
        from .obs import log_event  # noqa: PLC0415
        log_event("gmail_revoke_failed", level="warning", fields={"reason": "revoke_failed", "after": why[:40]})
    return ok


def _consent_answer(http, form: dict) -> dict:
    try:
        response = http.post("https://" + TOKEN_HOST + "/token", data=form)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise Failed("provider_unreachable", 30) from None
    except httpx.HTTPError:
        raise Failed("provider_bad_answer", 30) from None
    if response.status_code == 429 or response.status_code >= 500:
        raise Failed("provider_unavailable", 30)
    if response.status_code != 200:
        raise Refused("consent_refused")
    try:
        result = response.json()
    except ValueError:
        raise Refused("consent_failed") from None       # the code is single-use: a retry cannot work
    if not isinstance(result, dict):
        raise Refused("consent_failed")
    return result


def _vet_consent(result: dict, access, refresh, want: str, http, calls, box) -> None:
    if not isinstance(access, str) or not access or str(result.get("token_type", "")).lower() != "bearer":
        raise Refused("consent_refused")
    if not isinstance(refresh, str) or not refresh:
        raise Refused("consent_no_refresh_token")
    granted = str(result.get("scope", ""))
    # the scope first, before the token is used for anything
    if {s.lower() for s in granted.split()} != {want.lower()}:
        raise Refused("consent_scope_not_exact")
    try:
        profile = _get(http, {"access_token": access}, "/gmail/v1/users/me/profile", {})
    except Failed:
        raise Refused("consent_failed") from None    # single-use code: never a retriable answer
    check_consent(calls=calls, granted_scope=granted, account=str(profile.get("emailAddress", "")), mailbox=box)


def exchange_consent(*, code: str, verifier: str, redirect: str, client: dict, calls, mailbox: Mailbox,
                     token_http: httpx.Client, gmail_http: httpx.Client) -> dict:
    """The callback of one Gmail Grant's consent: code -> tokens, then the scope must EQUAL the
    Grant's one scope and the account (Gmail's profile, read with that token through the guarded
    client) must be the connection's mailbox. Anything else: the token is revoked at Google and
    Refused is raised, so no credential is kept and no `active` is written. A reader therefore
    never holds gmail.compose, whatever Google folded into the answer."""
    want = scope_for(calls)
    if not isinstance(getattr(token_http, "_transport", None), TokenGuardTransport):
        raise Refused("unguarded_client")
    guarded(gmail_http)
    form = {"client_id": client["client_id"], "client_secret": client["client_secret"],
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier, "redirect_uri": redirect}
    result = _consent_answer(token_http, form)
    access, refresh = result.get("access_token"), result.get("refresh_token")
    tokens = [t for t in (refresh, access) if isinstance(t, str) and t]
    try:
        _vet_consent(result, access, refresh, want, gmail_http, calls, mailbox)
    except (Refused, Failed) as e:
        for t in tokens:
            revoke_at_google(token_http, t, why=getattr(e, "reason", ""))
        raise
    return {"access_token": access, "refresh_token": refresh, "scope": want,
            "expires_at": _time_mod.time() + _seconds(result.get("expires_in"))}


def _seconds(v) -> int:
    return max(0, min(v, 86400)) if isinstance(v, int) and not isinstance(v, bool) else 0


def _refresh_answer(http, form: dict) -> dict:
    try:
        response = http.post("https://" + TOKEN_HOST + "/token", data=form)
        result = response.json() if response.status_code in (200, 400, 401) else None
    except (httpx.HTTPError, ValueError):
        raise Failed("provider_unavailable", 30) from None
    if response.status_code in (400, 401):
        if isinstance(result, dict) and result.get("error") == "invalid_grant":
            raise Refused("grant_expired")
        raise Refused("provider_refused")
    if response.status_code != 200 or not isinstance(result, dict):
        raise Failed("provider_unavailable", 30)
    return result


def refresh_checked(*, value: dict, client: dict, calls, token_http: httpx.Client) -> dict:
    """A refresh under a Gmail Grant. Google's answer must carry a scope equal to the Grant's one
    scope (missing or widened: every token in play is revoked and the Grant ends `expired`);
    invalid_grant ends it too; other 400/401 -> refused provider_refused; 403/429/5xx/network ->
    failed. The scope kept is always the Grant's, never Google's word for it."""
    want = scope_for(calls)
    if not isinstance(getattr(token_http, "_transport", None), TokenGuardTransport):
        raise Refused("unguarded_client")
    refresh = value.get("refresh_token") if isinstance(value, dict) else None
    if not isinstance(refresh, str) or not refresh:
        raise Refused("grant_inactive")
    form = {"client_id": client["client_id"], "client_secret": client["client_secret"],
            "grant_type": "refresh_token", "refresh_token": refresh}
    result = _refresh_answer(token_http, form)
    access = result.get("access_token")
    if not isinstance(access, str) or not access:
        raise Failed("provider_bad_answer", 30)
    rotated = result.get("refresh_token")
    granted = result.get("scope")
    # fail closed: a missing scope, a non-string rotated token or any other scope ends the Grant
    if not isinstance(granted, str) or {s.lower() for s in granted.split()} != {want.lower()} \
            or (rotated is not None and (not isinstance(rotated, str) or not rotated)):
        for t in (access, refresh, rotated):
            if isinstance(t, str) and t:
                revoke_at_google(token_http, t, why="refresh_scope")
        raise Refused("grant_expired")
    return {"access_token": access, "refresh_token": rotated or refresh, "scope": want,
            "expires_at": _time_mod.time() + _seconds(result.get("expires_in"))}
