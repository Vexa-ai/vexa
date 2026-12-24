"""a declared tool's re-press (existing: "unend") keeps its existing `in` link: the link step answers it found, not 409 with the whole
call rolled back. core/api/server.py op_node (refs[REPRESSED]) and op_link.

A consent tool creates its record with existing "unend" AND files it `in` the person's own collection ({"$account": ...}). On a
re-press the in link (src, kind, dst) is already there (PK, core/sql/records/tables.sql). Checked here on a fresh database, tool calls
run in-process through mcp.run_declared with the caller's own identity, over a pool of core_app connections:
  1. press, revoke (end $own), re-press with the same in {$account}: the same id, unended, one live link, the link step existing;
  2. a re-press when the link was never removed: ok, still one link;
  3. a duplicate link outside the re-press case is found too, and written once (a tool's two equal links; the batch door); a link to an
     ended node stays 409;
  4. a re-press filing into a collection the caller may no longer file into: refused, nothing written (the node stays ended).
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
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

DB = "core_tool_repress_link"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9801, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P, O = w.person(9802, J({"kind": "Person", "name": "pat"})), w.person(9803, J({"kind": "Person", "name": "olga"}))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
context.AGENT.rid, context.AGENT.dry = None, False

# P's own account group and its collection at key "consents" (as sign-in writes them: signin.own_nodes, account_nodes)
G = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + P, J({"kind": "Group", "name": "Account"})))[0][0]
w.link(P, P, G, MEMBER)
COLL = w.run(P, "SELECT id::text FROM core_node_space_key(%s, 'consents', %s)", (G, J({"kind": "Collection", "name": "consents"})))[0][0]
# O's collection X: P gets see and change on it, so P may file there (change taken away in 4)
X = w.run(O, "SELECT core_node_new(%s)::text", (J({"kind": "Collection", "name": "x"}),))[0][0]
w.link(O, P, X, SEE); w.link(O, P, X, CHANGE)

T = str(uuid.uuid4())
NONE = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
INTO = {"type": "object", "properties": {"into": {"type": "string"}}, "required": ["into"], "additionalProperties": False}


def tool(calls, schema=NONE): return {"id": T, "rev": 1, "kind": "Tool", "input_schema": schema, "calls": calls}
def create(existing=None):
    step = {"op": "node", "as": "c", "key": "tool:%s:choice" % T, "body": {"kind": "Note", "says": "yes"}}
    if existing is not None: step["existing"] = existing
    return step
def press(existing="unend"): return tool([create(existing), {"op": "link", "src": "c", "dst": {"$account": "consents"}, "kind": "in"}])
def press_into(existing="unend"): return tool([create(existing), {"op": "link", "src": "c", "dst": {"$in": "into"}, "kind": "in"}], INTO)
REVOKE = tool([{"op": "end", "id": {"$own": "choice"}, "reason": "revoked"}])
def run(me, t, args=None):
    try: return call.run_declared(me, "t", t, False, args or {}, None), None
    except errors.Fail as f: return None, f
MINE = keys.key_id(P, "tool:%s:choice" % T)
def ended(n): return w.one("SELECT core_ended_at(%s) IS NOT NULL", (n,))
def links(d, s=MINE): return w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, IN))
def notes(p): return w.one("SELECT count(*) FROM node WHERE by = %s AND body::jsonb ->> 'kind' = 'Note'", (p,))
def res(a, i): return a["results"][i]


# 1. press, revoke, re-press
a, f = run(P, press())
C.add("press: creates the caller's node and files it in its own collection", f is None and res(a, 0)["id"] == MINE
      and not res(a, 0).get("existing") and links(COLL) == 1 and not res(a, 1).get("existing"), (a, f and (f.status, f.msg, f.extra)))
a, f = run(P, REVOKE)
C.add("revoke ends it through $own; its in link stays", f is None and ended(MINE) and links(COLL) == 1, (a, f and f.msg))
a, f = run(P, press())
C.add("re-press after revoke: the same id, unended, the link step answers existing (no 409, no rollback)",
      f is None and res(a, 0)["id"] == MINE and res(a, 0).get("existing") is True and res(a, 0).get("unend") is not None
      and res(a, 1).get("existing") is True and res(a, 1)["src"] == MINE and res(a, 1)["dst"] == COLL and not ended(MINE),
      (a, f and (f.status, f.msg, f.extra)))
C.add("re-press: one live link, one node, no duplicate", links(COLL) == 1 and notes(P) == 1, (links(COLL), notes(P)))

# 2. re-press when the link was never removed (node live)
a, f = run(P, press())
C.add("re-press with the node live and the link there: ok, unend null, link found, still one link",
      f is None and res(a, 0)["id"] == MINE and res(a, 0).get("unend") is None and res(a, 1).get("existing") is True
      and links(COLL) == 1 and notes(P) == 1, (a, f and (f.status, f.msg, f.extra)))

# 3. a duplicate link outside the re-press case: found (existing), written once; to an ended node 409
a, f = run(P, tool([{"op": "node", "as": "n", "body": {"kind": "Note"}},
                    {"op": "link", "src": "n", "dst": {"$account": "consents"}, "kind": "in"},
                    {"op": "link", "src": "n", "dst": {"$account": "consents"}, "kind": "in"}]))
C.add("a tool's two equal links from a node it made (no re-press): the second is found (existing), one link and one node written",
      f is None and not res(a, 1).get("existing") and res(a, 2).get("existing") is True and links(COLL, res(a, 0)["id"]) == 1 and notes(P) == 2,
      (a, f and (f.status, f.msg, f.extra)))
def again(src, dst, kind):
    try: return batch.write(P, [{"op": "link", "src": src, "dst": dst, "kind": kind}])[0], None
    except errors.Fail as e: return None, e
a, f = again(MINE, COLL, "in")
C.add("the batch door: the same link again is found (existing), nothing written", f is None and a.get("existing") is True and links(COLL) == 1, (a, f and (f.status, f.msg, f.extra)))
GONE = w.run(P, "SELECT core_node_new(%s)::text", (J({"kind": "Card"}),))[0][0]
a, f = again(MINE, GONE, 100); batch.write(P, [{"op": "end", "id": GONE}]); a2, f2 = again(MINE, GONE, 100)
C.add("the batch door: the same link again to a node ended since is 409 exists", f is None and not a.get("existing") and f2 is not None and f2.status == 409
      and f2.extra.get("reason") == "exists", (a, a2, f2 and (f2.status, f2.msg, f2.extra)))
a, f = run(P, press(None))
C.add("a plain press (no existing): answers existing, writes nothing, the link step not reached", f is None and len(a["results"]) == 1
      and res(a, 0).get("existing") is True and links(COLL) == 1, (a, f and f.msg))

# 4. a re-press filing into a collection the caller may no longer file into: refused
a, f = run(P, press_into(), {"into": X})
C.add("re-press filing into X (P holds change on X): filed", f is None and links(X) == 1 and res(a, 1).get("existing") is None,
      (a, f and (f.status, f.msg, f.extra)))
a, f = run(P, REVOKE)
w.unlink(O, P, X, CHANGE)                                     # O takes P's change on X away; P still sees X
a, f = run(P, press_into(), {"into": X})
C.add("re-press into X once P may not file there: refused (403), though the link is there; the whole call rolls back",
      f is not None and f.status == 403 and ended(MINE) and links(X) == 1, f and (f.status, f.msg, f.extra))
a, f = run(P, press())
C.add("re-press into its own collection still works after", f is None and not ended(MINE) and res(a, 1).get("existing") is True
      and links(COLL) == 1, (a, f and (f.status, f.msg, f.extra)))

postgres.pool.close(); su.close(); app.close()
finish("92_tool_repress_link", C, "a tool's re-press keeps its existing in link (found, not 409); other duplicates and refusals stand",
       {}, "core/sql as installed, no schema change; tool calls run in-process as core_app with the caller set")
