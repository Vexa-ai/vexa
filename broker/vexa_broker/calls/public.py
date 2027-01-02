"""calls/public.py · a keyless Connection (a public read with no key:
the trial's outside read).

Its pin (connection_pins.v1.json `public`): the one host, the methods (GET, HEAD), the exact paths, keep "status", and the
automations that may call it (`callers`, by id). The calls are brain data on the Connection node, so a new call name on a pinned
path needs no roll. One runs only when:

* the Connection is `auth: none` with no key header or headers, its pin is public, and the brain's declaration is current;
* the request is the worker's for an automation step run as itself: `as` null, no Grant, no relay; cause.automation is in the
  pin's callers, the core vouches for its current revision, run_as is its body's, and its body has a request step on this
  Connection and call;
* the call's method and path are the pin's, and it has no args, fixed, body, query, stream, bytes answer or keep.

Sent: the method and the path, https to the pinned host through declared_call.egress (no redirect, no proxy, public hosts only),
with no Authorization, cookie or key. No body is read: the answer is {"status": <code>}, not kept; logs carry the connection,
the call, the outcome and the code. Caps: declared_call's (the call's `cap` per automation, `service_calls_a_second` for all).
"""
from __future__ import annotations

import httpx

from ..connections import catalog as cx
from . import declared_call
from ..outside import address as ssrf
from ..connections.grants import Failed, Refused
from ..obs import log_event
from .service import requests

#: a public call's fields: method, path, cap, money (false); any other is refused
CALL_FIELDS = {"method", "path", "cap", "money"}


def _check_call(pin: dict, c) -> None:
    if not isinstance(c, dict) or not set(c) <= CALL_FIELDS or c.get("args") or c.get("money", False) is not False:
        raise Refused("public_call")
    if c.get("method") not in pin["methods"]:
        raise Refused("public_method")
    if c.get("path") not in pin["paths"]:
        raise Refused("public_path")


def _caller(door, pin: dict, req: dict) -> None:
    if req["as"] is not None or "grant" in req or req.get("relay") is True or "run_as" not in req:
        raise Refused("public_caller")
    automation = req["cause"]["automation"]
    if automation not in pin["callers"]:
        raise Refused("public_caller")
    body = door.connections.vouched_body(automation)
    if body is None:
        raise Refused("public_caller_unseen")
    if body.get("run_as") != req["run_as"]:
        raise Refused("public_caller")               # the identity it runs as, as the core vouches for it
    if not requests(body, req["connection"], req["call"]):
        raise Refused("public_caller")               # only the calls its own steps name


def status_of(connection: dict, name: str, c: dict, person: str) -> int:
    """the HTTP status of one keyless call: method and path only, no body read"""
    declared_call._admit(connection, name, c, {}, person)
    to = declared_call.sent_url(connection["host"], c["path"])
    try:
        with httpx.Client(transport=declared_call.egress(), timeout=declared_call.TIMEOUT, follow_redirects=False,
                          trust_env=False) as http:
            with http.stream(c["method"], to, headers={"Accept": "*/*"}) as r:
                return int(r.status_code)              # closed unread
    except ssrf.SSRFError:
        raise Refused("private_address") from None
    except httpx.HTTPError:
        raise Failed("provider_unavailable", 30) from None


def run(door, req: dict) -> dict:
    """{"status": <code>}, or Refused / Failed with a fixed word"""
    pin = cx.public_pin(req["connection"])
    if pin is None or door.connections is None:
        raise Refused("undeclared_connection")
    if not door.connections.current():
        raise Refused("declaration_unread")
    conn = door.connections.get(req["connection"])
    if conn is None or conn.get("auth") != "none" or conn.get("key_header") is not None or conn.get("headers"):
        raise Refused("undeclared_connection")
    _caller(door, pin, req)
    if req["args"]:
        raise Refused("undeclared_argument")
    c = (conn.get("calls") or {}).get(req["call"])
    if c is None:
        raise Refused("undeclared_call")
    _check_call(pin, c)
    return {"status": status_of(conn, req["call"], c, req["cause"]["automation"])}


def answer(door, req: dict, rid: str, failed) -> dict:
    """a v1 answer, not kept"""
    try:
        out: dict = {"v": 1, "request_id": rid, "status": "ok", "answer": run(door, req)}
    except Refused as e:
        out = {"v": 1, "request_id": rid, "status": "refused", "reason": e.reason}
    except Failed as e:
        out = failed(e.reason, max(1, min(int(e.retry_after), 3600)))
    log_event("public_answered", fields={"connection": req["connection"], "call": req["call"], "status": out["status"],
                                         "reason": out.get("reason", ""), "code": (out.get("answer") or {}).get("status", 0)})
    return out
