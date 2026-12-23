"""The OAuth engine, and the fixed adapters of the brain_gmail.py calls.

OAuth comes only from data: a node's `credential.oauth2` (the contract's shape and its per-client allow-list, checked by fits), held
to its client's allow-list on this deployment (oauth_clients.v1, a reviewed deploy file read at boot; `held`). Per client it lists the
authorize and exchange endpoints, the scope ceiling and the allowed values of each extra parameter, so a vouched edit of the node (or a
package's Connection) can neither send a consent or a code elsewhere nor ask for more than the client may. A block outside it is
refused with fixed words. The client pair is the deployment's (settings.oauth_client);
a person's grant lives in the credential store.

A refusal the person can act on is `ProviderError` (answered 409). An upstream that is unreachable, rate limiting, or answering
with something unusable is `faults.UpstreamFault` (502/503): reconnecting does not fix an outage, so it is never reported as if it
would.
"""
from __future__ import annotations

import base64
import re
import time
from html.parser import HTMLParser
from urllib.parse import quote, urlencode

import httpx

from . import declared_call
from .faults import UpstreamFault
# The pieces every adapter shares (`provider_base`), and the change-feed adapter of the sensor route (until it retires),
# re-exported: callers and tests address them as `providers.<name>`.
from .provider_base import ProviderError, _NO_ANSWER, _address, _fault_for_status  # noqa: F401
from .calendar_sync import calendar_changes  # noqa: F401

def authorize(o: dict, client: dict, redirect: str, state: str, challenge: str) -> str:
    """the consent link of an `oauth2` block: its endpoint, its scopes and extra parameters, and the engine's own"""
    args = {**(o.get("params") or {}),
            "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
            "scope": " ".join(o["scopes"]), "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return o["authorize"] + "?" + urlencode(args)


def _kept(o: dict, result: dict, refresh, unechoed, ceiling, widened) -> dict:
    access = result.get("access_token")
    if not isinstance(access, str) or not access or result.get("token_type", "").lower() != "bearer":
        raise UpstreamFault("provider", "bad_answer", "Provider did not return a usable authorization; try again later")
    required = {s.lower() for s in o["scopes"]} - {s.lower() for s in unechoed}
    granted = {s.lower() for s in result.get("scope", "").split()}
    if not refresh and not required.issubset(granted):
        raise ProviderError("Required permission was not granted; reconnect this account")
    if not granted <= {s.lower() for s in ceiling}:
        if widened is not None:
            widened([t for t in (result.get("refresh_token"), access) if isinstance(t, str) and t])
        raise ProviderError("Granted permission is wider than allowed")
    return {"access_token": access, "refresh_token": result.get("refresh_token") or refresh,
            "expires_at": time.time() + max(0, int(result.get("expires_in", 0))),
            "scope": result.get("scope", "")}


def tokens(o: dict, client: dict, *, ceiling, unechoed=(), code=None, verifier=None, redirect=None, refresh=None, http=None,
           widened=None, basic=False) -> dict:
    """a code exchanged at the block's exchange endpoint (or a refresh): the grant to keep. The first consent must prove every scope
    of the block was granted (but those its client never echoes, `unechoed`); a refresh may omit them. Whatever is granted must lie
    within `ceiling` (the client's scope ceiling), else nothing is kept, and `widened` (when given) is handed the tokens to revoke. The call leaves through the same egress as every data call (declared_call.egress)."""
    # basic: the client authenticates with HTTP Basic (RFC 6749 2.3.1), its secret never in the form
    form = ({} if basic else {"client_id": client["client_id"], "client_secret": client["client_secret"]}) | {
        "grant_type": "refresh_token" if refresh else "authorization_code"}
    if refresh:
        form["refresh_token"] = refresh
    else:
        form.update(code=code, code_verifier=verifier, redirect_uri=redirect)
    try:
        if http is None:
            transport = declared_call.egress()
            with httpx.Client(transport=transport, timeout=15, follow_redirects=False, trust_env=False) as session:
                return tokens(o, client, ceiling=ceiling, unechoed=unechoed, code=code, verifier=verifier, redirect=redirect,
                              refresh=refresh, http=session, widened=widened, basic=basic)
        response = http.post(o["token"], data=form, auth=(client["client_id"], client["client_secret"]) if basic else None)
        if response.status_code == 429 or response.status_code >= 500:
            raise _fault_for_status(response.status_code, "Provider authorization is unavailable; try again later")
        if response.status_code != 200:
            raise ProviderError("Authorization failed; reconnect this account")
        return _kept(o, response.json(), refresh, unechoed, ceiling, widened)
    except _NO_ANSWER:
        raise UpstreamFault("provider", "unreachable", "Provider authorization is unavailable; try again later") from None
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        raise UpstreamFault("provider", "bad_answer", "Provider authorization is unavailable; try again later") from None


def refresh(o: dict, client: dict, value: dict, *, ceiling, unechoed=()) -> dict:
    result = tokens(o, client, ceiling=ceiling, unechoed=unechoed, refresh=value["refresh_token"])
    result["scope"] = result.get("scope") or value.get("scope", "")
    return result


def owner_of(node: dict, o: dict, value: dict, person: str) -> str:
    """whose grant `value` is: the block's declared call (`account`), made with it, and the string at its path, or "". Raises
    grants.Refused or grants.Failed as the call does."""
    who = o["account"]
    return at(declared_call.call(node, who["call"], {}, value["access_token"], person=person), who["at"])


def at(answer, path: str) -> str:
    """the string at a dot path of an answer (a number indexes a list), or "" when there is none"""
    v = answer
    for k in path.split("."):
        if isinstance(v, dict):
            v = v.get(k)
        elif isinstance(v, list) and k.isdigit() and int(k) < len(v):
            v = v[int(k)]
        else:
            return ""
    return v if isinstance(v, str) and 0 < len(v) <= 320 and not any(ord(c) < 32 for c in v) else ""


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


#: Gmail ids are opaque URL-safe tokens; anything else never reaches a link.
_GMAIL_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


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


_REQUEST_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def draft_message(recipient, subject, body, *, cc=(), bcc=(), reply=None, attachments=(), request_id="") -> str:
    """The draft as Gmail's base64url ``raw``. A reply carries In-Reply-To, References and a "Re:"
    subject so Gmail files it in the conversation. Attachments are (filename, content_type, bytes).
    ``request_id`` (a uuid, the brain's broker.v1 request) becomes an X-Vexa-Request-Id header so a
    draft whose outcome was unknown can be found in Gmail Drafts."""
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
