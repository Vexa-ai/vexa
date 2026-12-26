"""a declared tool ends, unends and edits the CALLER's own node it keyed ({"$own": "<key>"}), and re-presses a keyed create
(existing: "unend"). core/api/mcp.py own_tool_node, step_limits; core/api/toolsession.py own_step_problems; core/api/server.py op_node.

{"$own": "<key>"} is the caller's own node at key "tool:<this Tool's id>:<key>" in the caller's own key space: the node this tool's
keyed create (no space) writes for the caller, id core_key_id(key) as the caller. Checked here on a fresh database, tool calls run
in-process through mcp.run_declared with the caller's own identity (as tools/call runs them), over a pool of core_app connections:
  1. a press creates the caller's node at the tool's key;
  2. a revoke ends it through $own; a plain press again answers existing and leaves it ended;
  3. a re-press with existing "unend" brings back the same node (same id, body as it was), and makes no second node;
     a re-press of a node not ended answers it, unend null;
  4. another caller's $own resolves to THEIR node, never the first person's;
  5. $own on a node that is not there refuses (404 not_found), writing nothing, never creating;
  6. a tool cannot reach another tool's node by key: its $own is its own key, and a create at another tool's key is refused;
  7. $own as an edit's id; refused as an `in` destination, with a bad key, and existing with any value but "unend".
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.tools import call
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, uuid
from psycopg_pool import ConnectionPool
from lib import *
J = json.dumps

DB = "core_tool_own"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9701, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P, Q = w.person(9702, J({"kind": "Person", "name": "pat"})), w.person(9703, J({"kind": "Person", "name": "quinn"}))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
context.AGENT.rid, context.AGENT.dry = None, False

T1, T2 = str(uuid.uuid4()), str(uuid.uuid4())       # two tools' ids: each keys only under its own prefix
NONE = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}


def tool(tid, calls, schema=NONE): return {"id": tid, "rev": 1, "kind": "Tool", "input_schema": schema, "calls": calls}
def press(tid, existing=None, says="yes"):
    step = {"op": "node", "as": "c", "key": "tool:%s:choice" % tid, "body": {"kind": "Note", "says": says}}
    if existing is not None: step["existing"] = existing
    return tool(tid, [step])
def revoke(tid, key="choice"): return tool(tid, [{"op": "end", "id": {"$own": key}, "reason": "revoked"}])
def run(me, t, args=None):
    try: return call.run_declared(me, "t", t, False, args or {}, None), None
    except errors.Fail as f: return None, f
def mine(p, tid=T1): return keys.key_id(p, "tool:%s:choice" % tid)
def ended(n): return w.one("SELECT core_ended_at(%s) IS NOT NULL", (n,))
def body(n): return json.loads(w.one("SELECT body FROM node WHERE id = %s", (n,)))
def notes(p): return w.one("SELECT count(*) FROM node WHERE by = %s AND body::jsonb ->> 'kind' = 'Note'", (p,))
def first(a): return a["results"][0]


# 5 (first): $own before the caller has the node: refused, nothing written, never a create
a, f = run(P, revoke(T1))
C.add("$own on a node not there: 404 not_found, no node made", f is not None and f.status == 404 and f.extra.get("reason") == "not_found"
      and notes(P) == 0, f and (f.status, f.msg, f.extra))

# 1. press creates
a, f = run(P, press(T1))
C.add("press creates the caller's node at tool:<T1>:choice in its own key space", f is None and first(a)["id"] == mine(P)
      and notes(P) == 1 and not ended(mine(P)), (a, f and f.msg))

# 2. revoke ends via $own; a plain press again answers existing and changes nothing
a, f = run(P, revoke(T1))
C.add("revoke ends the caller's own node through $own", f is None and first(a)["id"] == mine(P) and first(a)["end"] is not None
      and ended(mine(P)), (a, f and (f.status, f.msg, f.extra)))
a, f = run(P, press(T1))
C.add("a press without existing: answers existing, writes nothing, the node stays ended",
      f is None and first(a).get("existing") is True and first(a)["id"] == mine(P) and ended(mine(P)), (a, f and f.msg))

# 3. re-press with existing "unend": the same node back, body as it was, no second node
a, f = run(P, press(T1, "unend", says="again"))
C.add("re-press unends the same node (same id), existing true, unend recorded",
      f is None and first(a)["id"] == mine(P) and first(a).get("existing") is True and first(a).get("unend") is not None
      and not ended(mine(P)), (a, f and (f.status, f.msg, f.extra)))
C.add("re-press leaves the body as it was and makes no duplicate", body(mine(P)).get("says") == "yes" and notes(P) == 1,
      (body(mine(P)), notes(P)))
a, f = run(P, press(T1, "unend"))
C.add("re-press of a node not ended: answers it, unend null, nothing else", f is None and first(a)["id"] == mine(P)
      and first(a).get("unend") is None and not ended(mine(P)) and notes(P) == 1, (a, f and f.msg))
a, f = run(Q, press(T1, "unend"))
C.add("re-press when the caller has no node yet: a plain create of its own", f is None and first(a)["id"] == mine(Q)
      and not first(a).get("existing") and notes(Q) == 1, (a, f and f.msg))

# 4. another caller's $own resolves to their own node
a, f = run(Q, revoke(T1))
C.add("another caller's $own:choice ends THEIR node, never the first person's",
      f is None and first(a)["id"] == mine(Q) != mine(P) and ended(mine(Q)) and not ended(mine(P)), (a, f and f.msg))

# 6. a tool cannot reach another tool's node by key
a, f = run(P, revoke(T2))
C.add("tool T2's $own:choice is T2's key, not T1's: 404, T1's node untouched", f is not None and f.status == 404 and not ended(mine(P)),
      f and (f.status, f.msg))
a, f = run(P, tool(T2, [{"op": "node", "as": "c", "key": "tool:%s:choice" % T1, "body": {"kind": "Note"}, "existing": "unend"}]))
C.add("tool T2 cannot create or re-press at T1's key (outside its own prefix): 403", f is not None and f.status == 403, f and f.extra)
a, f = run(P, tool(T2, [{"op": "end", "id": {"$in": "x"}}], {"type": "object", "properties": {"x": {"type": "string"}}}),
           {"x": {"$own": "choice"}})
C.add("a {$own} the caller sends is never filled: refused, T1's node untouched", f is not None and f.status in (400, 403) and not ended(mine(P)),
      f and (f.status, f.extra))

# 7. edit through $own; refusals
EDIT = tool(T1, [{"op": "edit", "id": {"$own": "choice"}, "rev": {"$in": "rev"}, "set": {"says": "no"}}],
            {"type": "object", "properties": {"rev": {"type": "integer"}}, "required": ["rev"]})
rev = w.one("SELECT rev FROM node WHERE id = %s", (mine(P),))
a, f = run(P, EDIT, {"rev": rev})
C.add("an edit's id may be $own: the caller's own node edited", f is None and body(mine(P)).get("says") == "no", (a, f and f.extra))
for why, calls in (
        ("as an in link's dst", [{"op": "node", "as": "n", "body": {"kind": "Note"}}, {"op": "link", "src": "n", "dst": {"$own": "choice"}, "kind": "in"}]),
        ("as a fact's node", [{"op": "fact", "node": {"$own": "choice"}, "body": {"x": 1}, "source": "t"}]),
        ("with a bad key", [{"op": "end", "id": {"$own": "Choice!"}}]),
        ("existing other than unend", [{"op": "node", "key": "tool:%s:choice" % T1, "body": {"kind": "Note"}, "existing": "keep"}]),
        ("existing on an unkeyed create", [{"op": "node", "body": {"kind": "Note"}, "existing": "unend"}])):
    before = notes(P)
    a, f = run(P, tool(T1, calls))
    C.add("refused: $own/existing %s (403, nothing written)" % why, f is not None and f.status == 403 and notes(P) == before,
          f and (f.status, f.extra))

postgres.pool.close(); su.close(); app.close()
finish("91_tool_own", C, "a declared tool ends, unends and edits only the caller's own node it keyed, and re-presses a keyed create",
       {}, "core/sql as installed, no schema change; tool calls run in-process as core_app with the caller set")
