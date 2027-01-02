"""declared_call.py · one call a Connection lists, made with a person's key.

Nothing here is written for one Connection. The rules:

* Arguments fill the path's `{name}` places first (URL-encoded; a value may not hold `/` or `..`); the rest, with the call's
  `fixed` values, are query values on GET and DELETE and a JSON body otherwise, a dotted name making a nested field.
  An argument the call does not list is refused, and nothing is sent.
* A call may declare a `body` (a JSON template) and a `query` (a flat one): their string values hold `{name}` places filled from the
  arguments (a value that is only a place keeps the argument's type; an argument that is absent leaves its key out). Only a `body` may
  hold `{hook.url}` and `{hook.token}`: the person's hook for this Connection (connection_hooks.py), made on first use and filled by
  the broker alone. A call with those places must keep named fields only, so a sender's echo of the token is never answered.
* The key goes in the header the Connection names (`key_header`), else as `Authorization: Bearer <key>`. A call made with no key
  (the sign-in's own call) sends none.
* The address is checked before the broker connects and the connection is pinned to the checked address (`outside/address.py`, cut to this check and the pin):
  https on the Connection's one host, no redirect, no proxy; a loopback, private, link-local or metadata address is refused.
* A status becomes ok, refused or failed. An answer over 1 MiB is refused. Only the fields the call names (`keep`) are kept.
* Caps: a call's `cap` (at most n per second, minute or hour) for each person, and all declared calls together at most
  `service_calls_a_second`, which a Keeper sets (connections/limits.py).

The key is in no answer, log line or error. Logs carry the connection, the call and the outcome only.

One file, longer than most: how a call is filled, sent and read back is one way, and the key is kept out of the answer by what was put into the question.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from typing import Any, Optional
from urllib.parse import quote, unquote

import httpx

from ..outside import address as ssrf
from ..connections import catalog as cx, own_address
from ..connections.grants import Failed, Refused
from ..connections.limits import limit
from . import mail_form

MAX_ANSWER = 1024 * 1024           # of an answer, with the few words around it, as in shared/contracts/broker/broker.schema.json#answer_bytes
MAX_READ = 4 * MAX_ANSWER          # what is read of a service before it is cut to the kept fields: the words of three hours are more than 1 MiB there
TIMEOUT = 15.0                     # inside broker.v1's 20 s
PER = {"second": 1.0, "minute": 60.0, "hour": 3600.0}
_PLACE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.-]{0,63})\}")

#: Tests replace these: an httpx transport under the pinned one, and the resolver outside/address.py uses.
TRANSPORT: Optional[httpx.BaseTransport] = None
RESOLVER = None


class Caps:
    """Sliding windows in this process's memory: one per (person, connection, call) for a call's cap, one for all calls."""

    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._hits: dict[tuple, deque] = {}

    def take(self, key: tuple, n: int, window: float) -> None:
        now = self.clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= n:
                raise Failed("rate_limited", max(1, int(window - (now - q[0])) + 1))
            q.append(now)


CAPS = Caps()


def _decoded(path: str) -> str:
    """the path with its %-escapes undone until nothing changes (at most 4 rounds), so an escaped `$batch` or `send` is seen"""
    for _ in range(4):
        d = unquote(path)
        if d == path:
            break
        path = d
    return path


def fill(template: str, args: dict, used: set) -> str:
    """`{name}` places filled from args, URL-encoded; a missing argument, a value holding / or .., or a value that makes the path
    send or batch (connections.SENDS, on the filled path decoded) is refused: mail and messages are drafts only."""
    path = _fill(template, args, used)
    if cx.SENDS.search(path) or cx.SENDS.search(_decoded(path)):
        raise Refused("bad_argument")
    return path


def _value_ok(s: str) -> bool:
    """a value for a path place: not empty, no leading or trailing space, and, raw or with its %-escapes undone, no / or \\, no `..`,
    and not `.` (a dot segment the client would resolve, moving the path off the one that was checked)"""
    d = _decoded(s)
    return s != "" and s == s.strip() and d == d.strip() and not any(c in x for x in (s, d) for c in ("/", "\\")) \
        and ".." not in s and ".." not in d and d != "." and s != "."


def _fill(template: str, args: dict, used: set) -> str:
    def one(m):
        name = m.group(1)
        v = args.get(name)
        if isinstance(v, bool) or not isinstance(v, (str, int)) or not _value_ok(str(v)):
            raise Refused("bad_argument")
        used.add(name)
        return quote(str(v), safe="")
    return _PLACE.sub(one, template)


def sent_url(host: str, path: str) -> str:
    """the URL a call goes to; Refused when the client would send another path than the one checked (a dot segment it resolves)"""
    if host == own_address.PLACE:                # nobody has said yet where this person's data is
        raise Refused("account_reconnect")
    url = "https://" + host + path
    if httpx.URL(url).raw_path.decode("ascii") != path:
        raise Refused("bad_argument")
    return url


def fill_text(template: str, args: dict) -> str:
    """A stream call's opening message: `{name}` places filled from args by the path's rule, escaped for a JSON string."""
    def one(m):
        name = m.group(1)
        if name not in args:
            return m.group(0)
        v = args[name]
        if isinstance(v, bool) or not isinstance(v, (str, int)) or str(v) == "":
            raise Refused("bad_argument")
        s = str(v)
        if "/" in s or ".." in s:
            raise Refused("bad_argument")
        return json.dumps(s)[1:-1]
    return _PLACE.sub(one, template)


def fill_first(first: list, args: dict) -> list:
    """What the answer to a stream call's opening message must hold, its `{name}` places filled. An argument left out is refused:
    an answer checked against nothing would pass."""
    def one(m):
        v = args.get(m.group(1))
        if isinstance(v, bool) or not isinstance(v, (str, int)) or str(v) == "":
            raise Refused("bad_argument")
        return str(v)
    return [(pointer, _PLACE.sub(one, value) if isinstance(value, str) else value) for pointer, value in first]


def template(node, args: dict, used: set, hook: Optional[dict]):
    """A `body` or `query` template with its `{name}` places filled: from the hook for `hook.*`, else from args. A string that is only one
    place keeps the value's type; a place in longer text is filled as text; a missing argument drops the key (the value is `_GONE`)."""
    if isinstance(node, str):
        whole = _PLACE.fullmatch(node)
        def val(name):
            if name in cx.HOOK_PLACES:
                return hook[name.split(".")[1]]
            if name not in args or args[name] is None:
                return _GONE
            used.add(name)
            return args[name]
        if whole:
            v = val(whole.group(1))
            if isinstance(v, bool) or (v is not _GONE and not isinstance(v, (str, int, float))):
                raise Refused("bad_argument")
            return v
        parts = []
        for m in _PLACE.finditer(node):
            v = val(m.group(1))
            if v is _GONE or isinstance(v, bool) or not isinstance(v, (str, int, float)):
                raise Refused("bad_argument")
            parts.append((m, str(v)))
        out, at = [], 0
        for m, v in parts:
            out.append(node[at:m.start()]); out.append(v); at = m.end()
        out.append(node[at:])
        return "".join(out)
    if isinstance(node, dict):
        got = {k: template(v, args, used, hook) for k, v in node.items()}
        return {k: v for k, v in got.items() if v is not _GONE}
    if isinstance(node, list):
        return [x for x in (template(v, args, used, hook) for v in node) if x is not _GONE]
    return node


_GONE = object()


def nest(flat: dict) -> dict:
    """{"a.b": 1, "c": 2} -> {"a": {"b": 1}, "c": 2}"""
    out: dict = {}
    for k, v in flat.items():
        parts, at = k.split("."), out
        for p in parts[:-1]:
            nxt = at.get(p)
            if not isinstance(nxt, dict):
                nxt = at[p] = {}
            at = nxt
        at[parts[-1]] = v
    return out


def keep(value: Any, paths) -> Any:
    """Only the listed dotted paths of value, nested as they were; where a step meets a list, the rest of the path is taken from
    each item, and an item that lacks it stays in its place as {} (never dropped: the lists of two paths are joined item by item,
    so a dropped item would shift every later item onto another's fields). A path the value lacks stays absent. No `keep`: the
    answer as it came."""
    if not paths:
        return value

    def take(v, parts):
        if not parts:
            return True, v
        if isinstance(v, list):
            got = [take(x, parts) for x in v]
            return True, [x if ok else {} for ok, x in got]   # one place per item: an item lacking the path keeps its
            # position as {}, so every kept path's list lines up with the answer's items and merge() joins each item only with itself
        if not isinstance(v, dict) or parts[0] not in v:
            return False, None
        ok, inner = take(v[parts[0]], parts[1:])
        return (True, {parts[0]: inner}) if ok else (False, None)

    def merge(a, b):
        if isinstance(a, dict) and isinstance(b, dict):
            for k, x in b.items():
                a[k] = merge(a[k], x) if k in a else x
            return a
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            return [merge(x, y) for x, y in zip(a, b, strict=False)]
        return b

    out = None
    for p in paths:
        ok, part = take(value, p.split("."))
        if ok:
            out = part if out is None else merge(out, part)
    return out if out is not None else {}


def _deleted(raw: bytes) -> bool:
    """whether a 410 says that what was asked for is deleted. A 410 alone does not: a calendar's sync token that ran out answers it too,
    and the reader of a calendar starts afresh at `provider_refused`."""
    try:
        return json.loads(raw)["detail"]["error"] == "transcript_deleted"
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


#: how a service says «too many questions» under 403, beside 429: Google's Calendar and Gmail, and Salesforce the last one. An hour's or a
#: day's quota is among them; asked again too early, it says the same and nothing is lost
TOO_MANY = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded", "REQUEST_LIMIT_EXCEEDED"})


def _too_many(raw: bytes) -> bool:
    """whether a 403 says that too much was asked, and not that this person may not"""
    try:
        said = json.loads(raw)
        errors = said if isinstance(said, list) else said["error"]["errors"]
        return any((e.get("reason") or e.get("errorCode")) in TOO_MANY for e in errors)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False


class KeyRefused(Refused):
    """401: the service does not take this key, and so did nothing. Whoever can renew the key does, and asks once more (calls/request.py)."""


def _after(headers, usual: int) -> int:
    try:
        return max(1, min(int(headers.get("retry-after", usual)), 3600))
    except ValueError:
        return usual


def _status(code: int, headers, raw: bytes = b"") -> None:
    if 200 <= code < 300:
        return
    if code == 410 and _deleted(raw):
        raise Refused("gone")
    if code == 404:
        raise Refused("not_found")
    if code == 429:
        raise Failed("rate_limited", _after(headers, 5))
    if code == 401:
        raise KeyRefused("provider_refused")
    if code == 403 and _too_many(raw):
        raise Failed("rate_limited", _after(headers, 60))
    if code == 403:                              # who they are is known, and this they may not
        raise Refused("provider_not_allowed")
    if 400 <= code < 500:
        raise Refused("provider_refused")
    raise Failed("provider_unavailable", _after(headers, 30))


def egress():
    """the one way out to a service: public hosts only, each request pinned to what was checked (outside/address.py)"""
    return ssrf.build_pinned_sync_transport(TRANSPORT, RESOLVER)


def _admit(connection: dict, name: str, c: dict, args, person: str) -> None:
    why = cx.call_pinned(connection, name)          # a person's key goes only to a call the image pins by its sha256
    if why:
        raise Refused(why)
    if not isinstance(args, dict) or set(args) - set(c.get("args") or []):
        raise Refused("undeclared_argument")
    if "cap" in c:
        CAPS.take(("call", person, connection["name"], name), c["cap"]["n"], PER[c["cap"]["per"]])
    CAPS.take(("all",), limit("service_calls_a_second"), 1.0)


def _add_key(headers: dict, connection: dict, key: Optional[str]) -> None:
    """the Connection's fixed version headers (validated at admission: not the key's header or a credential), then the key"""
    headers.update(connection.get("headers") or {})
    if key is not None:
        hdr = connection.get("key_header")
        headers.update({hdr: key} if hdr else {"Authorization": "Bearer " + key})


def _send_kw(method: str, query_t, rest: dict, body_t) -> dict:
    kw: dict = {}
    if method in ("GET", "DELETE"):
        params = {**(query_t or {}), **rest}
        kw["params"] = [(k, x) for k, v in params.items() for x in (v if isinstance(v, list) else [v])
                        if x is not None]
    else:
        if query_t:
            kw["params"] = list(query_t.items())
        if body_t is not None or rest:
            kw["json"] = {**(body_t or {}), **nest(rest)}
    return kw


def _why_not(r) -> bytes:
    """the beginning of what a service says to its no: enough for its reason, and never a whole file"""
    raw = bytearray()
    try:
        for chunk in r.iter_bytes():
            raw += chunk
            if len(raw) > 64 * 1024:
                break
    except httpx.HTTPError:
        pass
    return bytes(raw)


def _check_reply(r, c: dict) -> str:
    """the content type of a bytes answer, once its status, type and length are as the call declares"""
    _status(r.status_code, r.headers, _why_not(r) if r.status_code == 403 else b"")
    if r.status_code not in (200, 206):
        raise Failed("provider_bad_answer", 30)
    ct = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ct not in c["types"]:
        raise Failed("provider_bad_answer", 30)
    n = r.headers.get("content-length")
    if n is not None and (not n.isdigit() or int(n) > c["max_bytes"]):
        raise Refused("answer_too_large")
    return ct


def _whole(connection: dict, name: str, once: str) -> dict:
    """The call of this name when its answer comes whole and may be asked for here."""
    c = (connection.get("calls") or {}).get(name)
    if not isinstance(c, dict):
        raise Refused("undeclared_call")
    if c.get("stream"):
        raise Refused("stream_call")
    if c.get("answer") == "bytes":
        raise Refused("bytes_call")
    if c.get("form") == "compose" and not once:
        raise Refused("compose_call")
    return c


def _written(connection: dict, c: dict, args: dict, person: str, hooks, once: str) -> tuple:
    """What goes to the service -> (its address, the body or query for the client)"""
    used: set = set()
    path = fill(c["path"], args, used)
    hook = None
    if cx.uses_hook(c.get("body")):
        if hooks is None or not person:
            raise Refused("hook_unavailable")
        hook = hooks.ensure(person, connection)
    body_t = template(c["body"], args, used, hook) if "body" in c else None
    query_t = template(c["query"], args, used, None) if "query" in c else None
    url = sent_url(connection["host"], path)
    if c.get("form") == "compose":
        return url, {"json": {**nest(c.get("fixed") or {}), **mail_form.compose(args, once)}}
    rest = {**{k: v for k, v in args.items() if k not in used}, **(c.get("fixed") or {})}
    return url, _send_kw(c["method"], query_t, rest, body_t)


def _answered(method: str, url: str, headers: dict, kw: dict, drafts: bool) -> tuple:
    """-> (status, headers, the bytes, never more than MAX_READ). A draft whose fate is not known is refused `check_drafts`."""
    try:
        with httpx.Client(transport=egress(), timeout=TIMEOUT, follow_redirects=False, trust_env=False) as http:
            with http.stream(method, url, headers=headers, **kw) as r:
                raw = bytearray()
                for chunk in r.iter_bytes():
                    raw += chunk
                    if len(raw) > MAX_READ:
                        raise Refused(mail_form.UNCONFIRMED if drafts else "answer_too_large")
                return r.status_code, r.headers, bytes(raw)
    except ssrf.SSRFError:
        raise Refused("private_address") from None
    except (httpx.ConnectError, httpx.ConnectTimeout):       # nothing reached the service
        raise Failed("provider_unavailable", 30) from None
    except httpx.HTTPError:
        if drafts:
            raise Refused(mail_form.UNCONFIRMED) from None
        raise Failed("provider_unavailable", 30) from None
    finally:
        del headers, kw                                      # no traceback keeps the key


def _made(code: int, headers, raw: bytes) -> Any:
    """The answer to a draft that was sent: made, surely not made (the service's own fault word), or not known."""
    if 200 <= code < 300 or code in mail_form.NOT_MADE:
        _status(code, headers, raw)
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = None
        if mail_form.made(answer):
            return answer
    raise Refused(mail_form.UNCONFIRMED)


def call(connection: dict, name: str, args: dict, key: Optional[str], *, person: str = "", hooks=None, once: str = "") -> Any:
    """The service's JSON answer, cut to the kept fields; Refused or Failed with a fixed word otherwise. hooks: connection_hooks.ConnectionHooks,
    asked only when the call's body holds a `{hook.*}` place. once: the request's id, given by the one caller that marks the request
    before it calls (calls/request.py); a call that composes mail is refused without it. Where the service says the key back, the answer has IN_ITS_PLACE."""
    return without_key(_cut(connection, name, args, key, person, hooks, once), key)


IN_ITS_PLACE = "[the key]"


def without_key(said: Any, key: Optional[str]) -> Any:
    """an answer with the key's own value in no text and no name of it"""
    if not key:
        return said
    if isinstance(said, str):
        return said.replace(key, IN_ITS_PLACE)
    if isinstance(said, list):
        return [without_key(one, key) for one in said]
    return {without_key(name, key): without_key(one, key) for name, one in said.items()} if isinstance(said, dict) else said


def _cut(connection: dict, name: str, args: dict, key: Optional[str], person: str, hooks, once: str) -> Any:
    c = _whole(connection, name, once)
    _admit(connection, name, c, args, person)
    drafts = c.get("form") == "compose"
    url, kw = _written(connection, c, args, person, hooks, once)
    headers = {"Accept": "application/json"}
    _add_key(headers, connection, key)
    try:
        code, rh, raw = _answered(c["method"], url, headers, kw, drafts)
    finally:
        del headers, kw
    if drafts:
        return keep(_made(code, rh, raw), c.get("keep"))
    _status(code, rh, raw)
    if not raw:
        return keep({}, c.get("keep"))
    try:
        answer = json.loads(raw)
    except ValueError:
        raise Failed("provider_bad_answer", 30) from None
    kept = keep(mail_form.read(answer) if c.get("form") == "read" else answer, c.get("keep"))
    if len(raw) > MAX_ANSWER // 2 and len(json.dumps(kept, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "surrogatepass")) > MAX_ANSWER - 4096:
        raise Refused("answer_too_large")
    return kept


CHUNK = 64 * 1024                       # bytes passed on at once: no more of a file is held here
PASSED = ("content-type", "content-length", "content-range", "accept-ranges")


def open_bytes(connection: dict, name: str, args: dict, key: Optional[str], rng: Optional[str], *, person: str = ""):
    """A call declared `answer: bytes`, opened -> (status, the headers passed on, an iterator of the bytes as they arrive). The
    status must be 200 or 206 and the content type (without parameters) one of the call's `types`; a Content-Length over
    `max_bytes` is refused before a byte, and the bytes are counted while they pass. The iterator ends only when the
    service has sent all: one that breaks off, or is past `max_bytes`, raises, so the answer is cut and never ends like a whole one. The client
    and its connection close when the iterator ends or is dropped. Refused or Failed, with nothing passed on, otherwise."""
    c = (connection.get("calls") or {}).get(name)
    if not isinstance(c, dict) or c.get("answer") != "bytes":
        raise Refused("not_a_bytes_call")
    _admit(connection, name, c, args, person)
    used: set = set()
    path = fill(c["path"], args, used)
    rest = dict(c.get("fixed") or {})          # a bytes call sends only its path and fixed values: an arg not in the path is a bind's
    if c["method"] != "GET":
        raise Refused("not_a_bytes_call")
    headers = {"Accept": ", ".join(c["types"]), "Accept-Encoding": "identity"}
    if rng:
        headers["Range"] = rng
    _add_key(headers, connection, key)
    params = [(k, x) for k, v in rest.items() for x in (v if isinstance(v, list) else [v]) if x is not None]
    transport = egress()
    http = httpx.Client(transport=transport, timeout=TIMEOUT, follow_redirects=False, trust_env=False)
    try:
        r = http.send(http.build_request("GET", sent_url(connection["host"], path), headers=headers, params=params), stream=True)
    except ssrf.SSRFError:
        http.close()
        raise Refused("private_address") from None
    except httpx.HTTPError:
        http.close()
        raise Failed("provider_unavailable", 30) from None
    finally:
        del headers
    try:
        ct = _check_reply(r, c)
    except BaseException:
        r.close(); http.close()
        raise
    out = {k.title(): r.headers[k] for k in PASSED if k in r.headers}
    out["Content-Type"] = ct
    limit = c["max_bytes"]

    def body():
        sent = 0
        try:
            for chunk in r.iter_bytes(CHUNK):
                sent += len(chunk)
                if sent > limit:
                    raise Refused("answer_too_large")
                yield chunk
        except httpx.HTTPError:
            raise Failed("provider_unavailable", 30) from None
        finally:
            r.close(); http.close()
    return r.status_code, out, body()
