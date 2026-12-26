"""A declared call's `form`: a mail message in its standard form (RFC 5322), put together from the call's arguments (`compose`) or
read from the service's answer (`read`).

compose: one To, at most 5 Cc, plain text, no Bcc and no attachment, as the JSON {"message": {"raw", "threadId"}} that a mail service
takes a draft in. A draft is made at most once: the request is marked before anything leaves (calls/request.py), and an outcome the
service may have accepted but did not confirm is refused `check_drafts`, never failed, so nothing repeats it.
read: the headers by name, the text, the labels, and `auth`, what the receiving server said of the sender (pass, fail or none).
"""
from __future__ import annotations

import base64
import re
import threading
import time as _time_mod
from email.errors import MessageError
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote

from ..connections.catalog import COMPOSE_ARGS as DRAFT_ARGS
from ..connections.grants import Failed, Refused
from ..outside.faults import ProviderError

UNCONFIRMED = "check_drafts"
#: the answers that say the draft was not made; any other but a draft's own id leaves it open
NOT_MADE = frozenset({400, 401, 403, 404, 429})
#: what the standard library's mail writer raises for a mail it cannot write: a line break of any alphabet in a subject (ValueError),
#: an address it cannot parse or fold, such as one that begins with a dot in a list (the others)
UNWRITABLE = (MessageError, ValueError, TypeError, LookupError, AttributeError)
_ID = r"[A-Za-z0-9_-]{1,128}"
DRAFTS_PER_HOUR = 20
_MSG_ID = re.compile(r"<[!-;=?-~]{1,900}>")          # printable ASCII, no space, < or >
_PRINTABLE_ASCII = re.compile(r"[!-~]{3,320}")
_AUTHSERV = "mx.google.com"
#: Gmail ids are opaque URL-safe tokens; anything else never reaches a link.
_GMAIL_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
_REQUEST_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def compose(args: dict, request_id: str) -> dict:
    """the JSON body of a draft; Refused bad_args for anything but one plain message"""
    a = _draft_args(args)
    reply = {"message_id": a["in_reply_to"], "references": a["references"], "subject": a["subject"]} if a["thread"] else None
    try:
        raw = draft_message(a["to"], a["subject"], a["body"], cc=a["cc"], reply=reply, request_id=request_id)
    except ProviderError:
        raise Refused("bad_args") from None
    return {"message": {"raw": raw, **({"threadId": a["thread"]} if reply else {})}}


def made(answer: Any) -> bool:
    return isinstance(answer, dict) and isinstance(answer.get("id"), str) and bool(answer["id"])


def read(answer: Any) -> dict:
    """one message of the service's answer, decoded"""
    try:
        out = decode_message(answer, full=True)
        out["auth"] = mail_auth((answer.get("payload") or {}).get("headers") or [])
    except (AttributeError, KeyError, TypeError):
        raise Failed("provider_bad_answer", 30) from None
    return out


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


def _address(addr: str) -> str:
    """One bare address, or ProviderError. No display names, no lists, no header breaks, and no encoded word (`=?`), which the
    header's writer would decode into other addresses."""
    from email.utils import parseaddr

    if any(c in addr for c in ("\r", "\n", ",", ";", "=?")) or parseaddr(addr)[1] != addr or addr.count("@") != 1 \
            or not addr.split("@")[0] or "." not in addr.split("@")[1]:
        raise ProviderError("Use valid single email addresses (no names, lists or line breaks)")
    return addr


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


def draft_message(recipient, subject, body, *, cc=(), bcc=(), reply=None, attachments=(), request_id="") -> str:
    """The draft as Gmail's base64url ``raw``. A reply carries In-Reply-To, References and a "Re:"
    subject so Gmail files it in the conversation. Attachments are (filename, content_type, bytes).
    ``request_id`` (a uuid, the brain's broker.v1 request) becomes an X-Vexa-Request-Id header so a
    draft whose outcome was unknown can be found in Gmail Drafts. What the writer cannot write is refused as a
    ProviderError, before anything is asked of the provider."""
    try:
        return _written(recipient, subject, body, cc=cc, bcc=bcc, reply=reply, attachments=attachments, request_id=request_id)
    except UNWRITABLE:
        raise ProviderError("This mail cannot be written; check its subject and addresses") from None


def _written(recipient, subject, body, *, cc, bcc, reply, attachments, request_id) -> str:
    from email.message import EmailMessage
    from email.policy import SMTP

    if any(c in subject for c in "\r\n"):
        raise ProviderError("Use one valid recipient and a single-line subject")
    message = EmailMessage(policy=SMTP)
    message["To"] = _address(recipient)
    if cc:
        message["Cc"] = ", ".join(_address(a) for a in cc)
    if bcc:
        message["Bcc"] = ", ".join(_address(a) for a in bcc)
    if reply:
        if not subject.strip():
            subject = reply["subject"]
        if not re.match(r"(?i)^\s*re:", subject):
            subject = "Re: " + subject
        message["In-Reply-To"] = reply["message_id"]
        message["References"] = reply["references"]
    message["Subject"] = subject
    if request_id:
        if not _REQUEST_ID.fullmatch(request_id):
            raise ProviderError("Invalid request id")
        message["X-Vexa-Request-Id"] = request_id
    message.set_content(body)
    for filename, content_type, data in attachments:
        maintype, subtype = content_type.split("/", 1)
        message.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def gmail_web_url(account: str, thread_id, message_id=None) -> str:
    """The Gmail web address of a thread in the CONNECTED mailbox, or "" when none can be built.

    `account` is the address the broker recorded at consent (Gmail's own profile answer), never a
    caller argument. The account is chosen with Google's `authuser=<address>` parameter, which the
    signed-in browser resolves to that session. Two forms are NOT used: an index (`/u/0/`) opens
    whichever account the browser lists first, and `/mail/u/<address>/` is a path Gmail answers with
    its own "Temporary Error (404) … your account is temporarily unavailable" page (2026-10-13: every
    link on a page the agent wrote failed that way while the same person's Inbox tab worked). Without
    a recorded address no link is built at all.

    The fragment is `#all/<thread id>` (the message id only when Gmail gave no thread id): `all`
    finds the thread whatever its labels. The address is percent-encoded, keeping only `@`."""
    if not isinstance(account, str) or not 3 <= len(account) <= 320 or account.count("@") != 1 \
            or any(ord(c) <= 32 or ord(c) == 127 for c in account):
        return ""
    target = thread_id if isinstance(thread_id, str) and thread_id else message_id
    if not isinstance(target, str) or not _GMAIL_ID.fullmatch(target):
        return ""
    return "https://mail.google.com/mail/?authuser=" + quote(account, safe="@") + "#all/" + target


def decode_message(data: dict, *, full: bool, account: str = "") -> dict:
    """One Gmail message answer decoded to the reviewed shape (headers kept by name, plain text
    from text/plain or stripped HTML, at most 50,000 characters, attachments never fetched).
    Used by the brain's `gmail.messages.get` (brain_gmail.py)."""
    payload = data.get("payload", {})
    headers = {h["name"].lower(): h.get("value", "")[:4000] for h in payload.get("headers", [])}
    result = {k: data.get(k) for k in ("id", "threadId", "internalDate", "snippet")}
    # Gmail's own labels (DRAFT, SENT, INBOX, ...): an unsent draft must never read as mail that went out.
    labels = [x for x in (data.get("labelIds") or []) if isinstance(x, str)][:50]
    result["labels"] = labels
    result["is_draft"] = "DRAFT" in labels
    link = gmail_web_url(account, result.get("threadId"), result.get("id"))
    if link:
        result["web_url"] = link
    result["headers"] = {k: headers.get(k, "") for k in
                         ("from", "to", "cc", "reply-to", "subject", "date", "message-id", "in-reply-to", "references")}
    if full:
        plain: list[str] = []
        html: list[str] = []

        def parts(part, depth=0):
            if depth > 12 or part.get("filename"):
                return
            raw = part.get("body", {}).get("data", "")
            if raw and part.get("mimeType") in {"text/plain", "text/html"}:
                try:
                    text = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", errors="replace")
                except ValueError:
                    text = ""
                (plain if part["mimeType"] == "text/plain" else html).append(text)
            for child in part.get("parts", []):
                parts(child, depth + 1)

        parts(payload)
        body = "\n".join(plain)
        if not plain:
            parser = _Text()
            parser.feed("\n".join(html))
            body = "\n".join(parser.text)
        result.update(body=body[:50000], truncated=len(body) > 50000, attachments_included=False)
    return result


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
