"""calls/service.py · a Connection that runs on its own key.

Its pin (connection_pins.v1.json `service`) names everything that may use the key: the calls, each by the sha256 of its whole
declaration alone. The declaration itself (all of the call's fields) is read from the brain with the Connection (connections/catalog.py),
where it is written once; the call runs only when the digest of what was read equals the pin, so what it asks for and which fields
it keeps are the reviewed ones, and a call whose declaration differs is refused and logged as a fault while the others run. While the
brain cannot be read the declaration is not current and no call runs (`declaration_unread`; connections.Connections.current). What the key
must start with where a service marks a limited key so, the identity an automation must run as, and each automation, by its id, with the sha256 of its body and of its mapping's. The request is the core
worker's, signed like any other; nobody asks as a person, under a Grant, or through the relay, stream and bytes doors.

Before each call, the automation and its mapping are read from the core as the broker itself: both must be vouched and unchanged, so
an edit of either, whoever makes it, stops the read until a reviewed roll pins it again. The key is read from its file then, so a new
one is used without a restart and none means no call. The file is the pin's own `key_from` where it names one (another pin of
the same host and key_header in the reviewed pin file, connections._lenders_ok), else the Connection's name; nothing the brain says
of the Connection chooses it. The answer is customers' data: it is never kept, and no log line holds it, the
key, or what was asked for. A call is a GET, or a POST whose whole body is a fixed GraphQL read (read_query).
"""
from __future__ import annotations

import os
import re

from ..connections import catalog as cx
from . import declared_call
from ..connections.grants import Failed, Refused
from ..obs import log_event

_KEY = re.compile(r"[!-~]{20,1024}")


def digest(body: dict) -> str:
    """the sha256 a pin holds of a node's body: its JSON with sorted keys and no spaces, so the order it is stored in does not matter"""
    return cx.digest(body)


def read_key(directory: str, name: str, start: str = "") -> str:
    """the Connection's own key, from <directory>/<its name>; Refused `no_service_key` when there is none to use, or it does not start
    with `start` (a full key where a limited one is asked for)"""
    if not directory:
        raise Refused("no_service_key")
    try:
        with open(os.path.join(directory, name), encoding="ascii") as f:
            key = f.read(4096).strip()
    except (OSError, UnicodeDecodeError):
        raise Refused("no_service_key") from None
    if not _KEY.fullmatch(key) or not key.startswith(start):
        raise Refused("no_service_key")
    return key


def requests(body, connection: str, call: str) -> bool:
    """True when an automation's body has a request step on this Connection's call: a pinned automation runs only the calls it
    names, so a call pinned later (with no caller pinned for it) runs for nobody"""
    if isinstance(body, dict):
        if body.get("action") == "request" and body.get("connection") == connection and body.get("call") == call:
            return True
        return any(requests(v, connection, call) for v in body.values())
    if isinstance(body, list):
        return any(requests(v, connection, call) for v in body)
    return False


_READ_QUERY = re.compile(r"\s*(query\b|\{)")
_WRITE_WORD = re.compile(r"mutation", re.I)


def _one_operation(text: str) -> bool:
    """exactly one block at the top level of the document (braces outside quoted strings): a second operation of any type is refused"""
    depth, blocks, quoted, escaped = 0, 0, False, False
    for ch in text:
        if quoted:
            quoted, escaped = (not (ch == '"' and not escaped)), (ch == "\\" and not escaped)
            continue
        if ch == '"':
            quoted = True
        elif ch == "{":
            blocks += depth == 0
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return blocks == 1 and depth == 0 and not quoted


def read_query(call: dict) -> bool:
    """A POST that only reads (14 Dec 2026: a provider whose list with dates is in its GraphQL alone): the whole body is the
    declaration's fixed `query`, one GraphQL query in plain ASCII (it begins `query` or `{`, is one operation, has no word mutation, no comment
    and no block string), and every argument a caller may give is one of its `variables.*`. No body or query template, so nothing else is sent.
    A lexical check that fails closed, not a parser."""
    fixed, args = call.get("fixed"), call.get("args", [])
    q = fixed.get("query") if isinstance(fixed, dict) else None
    return (isinstance(fixed, dict) and set(fixed) == {"query"} and isinstance(q, str) and q.isascii()
            and bool(_READ_QUERY.match(q)) and not _WRITE_WORD.search(q) and "#" not in q and '"""' not in q
            and _one_operation(q)
            and "body" not in call and "query" not in call and isinstance(args, list)
            and all(isinstance(a, str) and a.startswith("variables.") and len(a) > len("variables.") for a in args))


def _check_call(door, req: dict, call: dict, want: str) -> None:
    get = call.get("method") == "GET"
    if not (get or (call.get("method") == "POST" and read_query(call))) or not isinstance(call.get("path"), str) \
            or cx.has_place(call["path"]) or call.get("stream") or call.get("answer", "json") != "json" or not call.get("keep"):
        raise Refused("service_call")
    if digest(call) != want:
        door.b.fault("brain", "declaration_not_pinned", connection=req["connection"], call=req["call"])
        raise Refused("service_call_changed")


def _check_vouched(door, nid, want) -> dict:
    body = door.connections.vouched_body(nid)
    if body is None:
        raise Refused("service_caller_unseen")
    if digest(body) != want:
        raise Refused("service_caller_changed")
    return body


def run(door, req: dict):
    """the call's answer, or Refused / Failed with a fixed word"""
    pin = cx.service_pin(req["connection"])
    if pin is None or door.connections is None:
        raise Refused("undeclared_connection")
    if not door.connections.current():
        door.b.fault("brain", "declaration_unread", connection=req["connection"])
        raise Refused("declaration_unread")
    conn = door.connections.get(req["connection"])
    if conn is None or conn.get("auth") != "service":
        raise Refused("undeclared_connection")
    if req["as"] is not None or "grant" in req:
        raise Refused("service_caller")
    automation = req["cause"]["automation"]
    caller = pin["callers"].get(automation) if isinstance(automation, str) else None
    if caller is None or req.get("run_as") != caller.get("run_as", pin["run_as"]):   # the caller's own run_as, else the pin's
        raise Refused("service_caller")
    call = (conn.get("calls") or {}).get(req["call"])
    want = pin["calls"].get(req["call"])
    if want is None or not isinstance(call, dict):
        raise Refused("undeclared_call")
    _check_call(door, req, call, want)
    bodies = []
    for nid, want in ((automation, caller["sha256"]), (caller["mapping"], caller["mapping_sha256"])):
        bodies.append(_check_vouched(door, nid, want))
    if not requests(bodies[0], req["connection"], req["call"]):
        raise Refused("service_caller")             # a pinned call this pinned automation does not itself request: not its call
    key = read_key(door.service_keys, pin.get("key_from", conn["name"]), pin.get("key", ""))   # the pin's lender, not the brain's
    return declared_call.call(conn, req["call"], dict(req["args"]), key)


def answer(door, req: dict, rid: str, failed) -> dict:
    """a broker.v1 answer, never kept"""
    try:
        out = {"v": 1, "request_id": rid, "status": "ok", "answer": run(door, req)}
    except Refused as e:
        out = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
    except Failed as e:
        out = failed(e.reason, max(1, min(int(e.retry_after), 3600)))
    log_event("service_answered", fields={"connection": req["connection"], "call": req["call"], "status": out["status"],
                                          "reason": out.get("reason", "")})
    return out
