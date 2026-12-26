"""POST /v1/tool on a fresh database: the signed-in page runs a declared tool as the signed-in person, through
the same mcp.call_tool /mcp tools/call runs. Two people in the same place, pat through the door (server.H.route, in-process, its
sign-in cookie read by a stand-in of signin.session: the cookie's seal is signin_test's), quinn through mcp.handle tools/call:
  1. a press (a keyed create with existing "unend") answers the same for both, each on their own node at the tool's key;
  2. a revoke through {"$own": "choice"} (stop_reading, its own key) ends each one's own node, the same answer;
  3. a re-press with existing "unend" brings the same node back, the same answer; no second node;
  4. $own with nothing there: 404 not_found both ways, nothing written;
  5. a tool landed on quinn only is not offered to pat: 404 at the door; a core call (batch) is 403; a request with an
     Authorization header, or from another site, is 403 and writes nothing; no cookie is 401."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import endpoint
from core.api.records import batch
from core.api.records import keys
from core.api.request import context
from core.api.request import postgres
from core.api.server import handler
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import http.client, io, json, os, re, sys
from psycopg_pool import ConnectionPool
from lib import *
J = json.dumps

DB = "core_tool_door"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P, Q = w.person(9902, J({"kind": "Person", "name": "pat"})), w.person(9903, J({"kind": "Person", "name": "quinn"}))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
context.AGENT.rid, context.AGENT.dry, context.AGENT.repress = None, False, frozenset()

SITE = "https://brain.example.org"
config.CFG = {"session_cookie": "brain-session", "origin": SITE, "k_session": b"k"}
session.session = lambda cfg, h: P if session.cookies(h).get("brain-session") == "pat" else None
sealed_values.unseal = lambda k, v: {"p": P}


def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0])
def setup(who, *tools):
    """a Setup of who's with these Tools in it, landed on who: offered to who alone. -> the tools' ids"""
    s = mk(who, {"kind": "Setup", "name": "reading-%s" % who[:8], "version": 1})
    ids = [mk(who, t) for t in tools]
    for t in ids: w.link(who, t, s, IN)
    w.link(who, who, s, 110)
    return ids


SAYS = {"type": "object", "properties": {"says": {"type": "string"}}, "required": ["says"], "additionalProperties": False}
NONE = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
def tools_of(who):
    """allow_reading and stop_reading for who: their ids decide the key, so each is made, then given its calls"""
    a = mk(who, {"kind": "Tool", "name": "allow_reading", "input_schema": SAYS, "calls": []})
    b = mk(who, {"kind": "Tool", "name": "stop_reading", "input_schema": NONE, "calls": []})
    key = "tool:%s:choice" % a
    for t, body in ((a, {"kind": "Tool", "name": "allow_reading", "input_schema": SAYS,
                         "calls": [{"op": "node", "as": "c", "key": key, "body": {"kind": "Note", "says": {"$in": "says"}}, "existing": "unend"}]}),
                    (b, {"kind": "Tool", "name": "stop_reading", "input_schema": NONE,
                         "calls": [{"op": "end", "id": {"$own": "choice"}, "reason": "stopped"}]})):
        w.run(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(body), t))
    s = mk(who, {"kind": "Setup", "name": "reading", "version": 1})
    for t in (a, b): w.link(who, t, s, IN)
    w.link(who, who, s, 110)
    return a, b


PA, PB = tools_of(P)
QA, QB = tools_of(Q)
(QONLY,) = setup(Q, {"kind": "Tool", "name": "quinns_own", "input_schema": NONE, "calls": [{"op": "node", "body": {"kind": "Note"}}]})
LIVE = {"Cookie": "brain-session=pat", "Origin": SITE, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}


class Req(handler.H):
    def __init__(s, body, headers):
        raw = J(body).encode()
        s.path, s.command, s.rfile, s.close_connection = "/v1/tool", "POST", io.BytesIO(raw), False
        s.headers = http.client.HTTPMessage()
        for k, v in headers.items():
            if v is not None: s.headers[k] = v
        s.headers["Content-Length"] = str(len(raw))
        s.status = s.out = None
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()): s.status, s.out = status, obj


def door(name, args=None, **hd):
    r = Req({"name": name, "args": args or {}}, dict(LIVE, **hd)); r.route("POST")
    return r.status, r.out
def via_mcp(me, name, args=None):
    context.AGENT.v, context.AGENT.session = "connector", None
    try: return endpoint.handle(me, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}})["result"]
    finally: context.AGENT.v = None
def mine(p, tid): return keys.key_id(p, "tool:%s:choice" % tid)
def norm(x, p, tid):
    """an answer with the person's own ids, times and record numbers named, so pat's and quinn's compare"""
    t = J(x, sort_keys=True, default=str).replace(mine(p, tid), "<own>").replace(tid, "<tool>")
    t = re.sub(r"\d{4}-\d\d-\d\dT[0-9:.+]+(Z|[+-]\d\d:?\d\d)?", "<t>", t)
    return re.sub(r'(\\?"(?:end|unend)\\?": )\d+', r"\1<seq>", t)        # the record's sequence number: each person's own write
def notes(p): return w.one("SELECT count(*) FROM node WHERE by = %s AND body::jsonb ->> 'kind' = 'Note'", (p,))
def ended(n): return w.one("SELECT core_ended_at(%s) IS NOT NULL", (n,))
def same(what, name, args=None):
    st, out = door(name, args)
    m = via_mcp(Q, name, args)
    C.add("%s: 200 at the door, the same result object as /mcp tools/call" % what,
          st == 200 and out.get("isError") is False and norm(out, P, PA) == norm(m, Q, QA), (st, out, m))
    return out


# 4 (first): $own with nothing there
st, out = door("stop_reading")
m = via_mcp(Q, "stop_reading")
C.add("$own before the node exists: 404 not_found at the door, as /mcp's error result, nothing written",
      st == 404 and out.get("reason") == "not_found" and m["isError"] and m["structuredContent"]["status"] == 404 and notes(P) == 0, (st, out, m))
# 1. a press: a keyed create with existing "unend"
same("press (keyed create, existing unend)", "allow_reading", {"says": "yes"})
C.add("...pat's node at pat's tool key, quinn's at quinn's", notes(P) == 1 and notes(Q) == 1 and not ended(mine(P, PA)) and not ended(mine(Q, QA)))
same("press again: the same node answered, nothing new", "allow_reading", {"says": "yes"})
C.add("...still one node each", notes(P) == 1 and notes(Q) == 1)
# 2. $own: stop_reading ends the caller's own node at ITS key (tool:<stop_reading>:choice), made here as each person
for who, tid in ((P, PB), (Q, QB)):
    context.AGENT.v = None; batch.write(who, [{"op": "node", "key": "tool:%s:choice" % tid, "body": {"kind": "Mark"}}])
st, out = door("stop_reading")
m = via_mcp(Q, "stop_reading")
C.add("revoke through $own: 200 at the door, the same result object as /mcp tools/call",
      st == 200 and out.get("isError") is False and norm(out, P, PB) == norm(m, Q, QB), (st, out, m))
C.add("...each one's own node ended, never the other's", ended(mine(P, PB)) and ended(mine(Q, QB)) and not ended(mine(P, PA)))
# 3. a re-press with existing "unend" after the node was ended
for who, tid in ((P, PA), (Q, QA)):
    context.AGENT.v = None; batch.write(who, [{"op": "end", "id": mine(who, tid), "reason": "stopped"}])
C.add("(both presses' nodes ended)", ended(mine(P, PA)) and ended(mine(Q, QA)))
same("re-press with existing unend", "allow_reading", {"says": "again"})
C.add("...the same node back for each, no second node", not ended(mine(P, PA)) and not ended(mine(Q, QA)) and notes(P) == 1 and notes(Q) == 1)

# 5
before = notes(P)
st, out = door("quinns_own")
C.add("a tool landed on quinn only: 404 for pat at the door", st == 404 and notes(P) == before, (st, out))
st, out = door("batch", {"ops": [{"op": "node", "body": {"kind": "Note"}}]})
C.add("a core call (batch): 403, nothing written", st == 403 and notes(P) == before, (st, out))
for why, hd in (("an Authorization header", {"Authorization": "Bearer x.y"}), ("cross-site", {"Sec-Fetch-Site": "cross-site"}),
                ("no Sec-Fetch-Site", {"Sec-Fetch-Site": None}), ("another Origin", {"Origin": "https://evil.example"})):
    st, out = door("allow_reading", {"says": "x"}, **hd)
    C.add("%s: 403, nothing written" % why, st == 403 and notes(P) == before, (st, out))
st, out = door("allow_reading", {"says": "x"}, Cookie=None)
C.add("no cookie: 401", st == 401 and notes(P) == before, (st, out))

postgres.pool.close(); su.close(); app.close()
finish("93_tool_door", C, "POST /v1/tool runs a declared tool as the signed-in person, the same answer as /mcp tools/call, and refuses everything else",
       {}, "core/sql as installed, no schema change; requests run in-process through server.H.route as core_app with the caller set")
