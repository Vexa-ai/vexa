"""How is the Broker spoken to: for what the API asks, and for what is a person's own.

The Broker holds every key of an outside service, and nothing here goes to a service but by it. It asks who is speaking in two ways: what the API asks
for somebody is signed whole; what a person does with their own keys carries a statement of who they are, good for one request and half a minute.
"""

import hashlib
import hmac
import http.client
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

from core.api.connections.described import as_text
from core.api.keys.as_text import text_of
from core.api.keys.sign import sign_bytes
from core.api.request import time_limit
from core.api.request.outside import outside
from core.api.request.refusal import Refusal

LONGEST_ANSWER = 1 << 20                        # what the Broker gives at most of one answer, as in shared/contracts/broker/broker.schema.json#answer_bytes
WAIT, WAIT_OWN = 20, 30                         # seconds: a call, a call to one's own service. The Broker itself gives up a little sooner
LOST = (OSError, http.client.HTTPException)     # no answer, or one that broke off in the middle
SIGNED_IN = "/api/auth/callback"                # where the Broker takes the answer of every sign-in


# ---- the two ways of speaking

def open_signed(path, said, seconds):
    """Asks for somebody. The answer is still open: whoever asked reads and closes it. A no of the Broker is a urllib.error.HTTPError."""
    content = as_it_goes_out(said)
    signature = text_of(sign_bytes(content, _keys().signing))
    return _open(path, content, {"Brain-Signature": "ed25519=" + signature}, seconds)


def opened(path, said, seconds):
    """An answer of the Broker that comes piece by piece, still open."""
    try: return open_signed(path, said, seconds)
    except urllib.error.HTTPError as no:
        try:
            with no: reason = json.loads(no.read(4096) or b"{}").get("reason")
        except (*LOST, ValueError, AttributeError): reason = None
        if no.code == 400: raise not_taken() from no
        raise (said_no(reason) if no.code == 409 else silent()) from no
    except LOST as lost: raise silent() from lost


def as_it_goes_out(said) -> bytes:
    """Letters as they are and not as \\uXXXX, which would make a question in Russian three times as long. Half a letter, which no text has, goes out as «?»."""
    return json.dumps(said, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode(errors="replace")


def lines_of(answer):
    """* The lines of an answer that comes piece by piece. None is longer than an answer may be: else one without an end would fill the memory of all."""
    while line := answer.readline(LONGEST_ANSWER + 1):
        if len(line) > LONGEST_ANSWER: raise silent("The answer is too long.")
        yield line


def ask_signed(path, said, seconds) -> tuple[int, dict]:
    """The same, read to its end: its status and what it says."""
    return _read(lambda: open_signed(path, said, seconds))


def ask_as(who, path, said=None, session="brain", seconds=WAIT) -> tuple[int, dict]:
    """What a person does with what is theirs. who: their Account.
    session: one word for one try; the Broker takes the end of a sign-in only with the word it began with. Without `said` it is a GET."""
    content = b"" if said is None else json.dumps(said, separators=(",", ":")).encode()
    statement = {"role": "human", "actor": who, "session": session, "at": int(outside().clock()), "nonce": new_number(),
                 "method": "GET" if said is None else "POST", "path": path, "body": hashlib.sha256(content).hexdigest()}
    text = text_of(json.dumps(statement, separators=(",", ":")).encode())
    signed = text + "." + hmac.new(_keys().broker_person, text.encode(), hashlib.sha256).hexdigest()
    return _read(lambda: _open(path, None if said is None else content, {"X-Vexa-Assertion": signed}, seconds))


def there_is_one() -> bool:
    keys = outside().keys
    return bool(outside().settings.get("broker_address") and keys.signing and keys.broker_person)


def silent(say="The service cannot be reached now. Try again in a minute.", **more) -> Refusal: return Refusal(503, "no_answer", say, **more)


def new_number() -> str: return outside().chance(16).hex()


def now() -> str: return in_seconds(0)


def in_seconds(seconds) -> str: return as_text(datetime.fromtimestamp(outside().clock() + seconds, timezone.utc))


def _keys():
    """`signing`: the API's own, whose public half the Broker has. `broker_person`: a secret it shares with the Broker."""
    if not there_is_one(): raise silent("No Broker is set up here, so nothing can be connected.")
    return outside().keys


def _open(path, content, headers, seconds):
    address = outside().settings["broker_address"].rstrip("/") + path
    headers = {**headers, "Accept": "application/json", **({"Content-Type": "application/json"} if content is not None else {})}
    return outside().broker.open(urllib.request.Request(address, data=content, headers=headers), seconds)


def _read(open_it):
    try: return answer_in(open_it())
    except urllib.error.HTTPError as no: return answer_in(no)       # a no is read like a yes
    except LOST as lost: raise silent() from lost
    finally: time_again()


def time_again():
    """A service, and a model still more, may take longer than a whole request has. What it answered is written down after that, and has the time for it."""
    if time_limit.time_left() < time_limit.REQUEST_SECONDS: time_limit.begin()


def answer_in(answer):
    try:
        with answer: status, content = answer.status, answer.read(LONGEST_ANSWER + 1)
    except LOST as lost: raise silent() from lost
    if len(content) > LONGEST_ANSWER: raise silent("The answer is too long.")
    try: said = json.loads(content or b"{}")
    except ValueError as broken: raise silent() from broken
    if not isinstance(said, dict): raise silent()
    return status, said


# ---- one call of a service

def ask_broker(connection, call, inputs, number, person=None, grant=None, caller=None):
    """Asks a Connection that came with a Package. person and grant: whose key, by which Grant. caller: an Automation, which says why it asks.
    The same number is asked of the service once: a second time the Broker gives its first answer again.
    -> what the service answered. Refuses 400, 409 connect_first, 409 refused, 503 no_answer; what the service itself said is not repeated."""
    said = {"v": 1, "request_id": number, **who_asks(connection, call, inputs, person, grant)}
    if caller and caller.automation:
        cause = {field: caller.automation[field] for field in ("automation", "rev", "item", "event", "depth") if caller.automation.get(field) is not None}
        said |= {"run_as": caller.account, "cause": cause}
    status, answer = ask_signed("/request", said, WAIT)
    if status == 400: raise not_taken()
    if status != 200 or answer.get("request_id") != number: raise silent()
    if answer.get("status") == "ok" and "answer" in answer: return answer["answer"]
    if answer.get("status") != "refused": raise silent(**({"retry_after": answer["retry_after"]} if type(answer.get("retry_after")) is int else {}))
    raise said_no(answer.get("reason"), connection)


def who_asks(connection, call, inputs, person, grant) -> dict:
    """What a call, a stream and a file have in common."""
    return {"connection": connection.name, "call": call, "args": inputs, "as": person, "sent_at": now(), **({"grant": grant} if grant else {})}


def said_no(reason, connection=None) -> Refusal:
    """The Broker refused for good. connection: the one that was asked, where it can be named."""
    if reason == "account_reconnect" and connection: return ended_there(connection)
    if str(reason).startswith(("grant_", "account_")): return connect_first()
    if reason == "provider_not_allowed": return Refusal(403, "not_allowed", "The service does not let this person do that.")
    if reason == "answer_too_large": return Refusal(413, "too_big", "This is longer than can be shown here. All of it is at the service itself.")
    return Refusal(409, "refused", "The service or the Broker said no to this, and would again.")


def not_taken() -> Refusal: return Refusal(400, "invalid", "The Broker does not take this question as it is.")


def connect_first() -> Refusal: return Refusal(409, "connect_first", "It is not connected, or no longer. Its owner connects it first.")


def ended_there(connection) -> Refusal: return Refusal(409, "connect_first", "%s has ended the sign-in. Connect again." % connection.title)
