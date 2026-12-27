"""A tool that gives rights is never shared: written last by someone other than the operator, it may not lie in a Setup or Collection the
operator wrote. The API's own code (records/batch.py, tools/declared_tools.py after_write) writes as core_app; each way to bring such a
tool there is tried, and a refused write leaves nothing.
1  the tool's own way in: made and filed at once; filed later; a plain tool edited once it is there; filed by its link alone.
2  the place's way: a record that has the tool in it is edited into a Collection; a new Collection takes it in one write.
3  what is no sharing goes on: a plain tool, a plain record, a name.
4  a tool that came in unseen, by an editor who may not see the place: giving a right on the place, landing it, filing the place itself
   and bringing it back by its key are refused, and so is a run of the tool.
5  the cost: a filing into a Collection of 3,000 records does not read them."""

import json
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg_pool

from core.api.server import wiring
wiring.wire()
from core.api.records import batch
from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.tools import call
from core.tests.lib import *

DB = "core_shared_tools"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
OP = keys.OPERATOR = bootstrap(DB, "owner@shared-tools.example")
postgres.pool = psycopg_pool.ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, kwargs={"cursor_factory": postgres.TimedCursor}, open=True)
A = w.person(9401, json.dumps({"kind": "Person"})); B = w.person(9402, json.dumps({"kind": "Person"}))
SCHEMA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
PLAIN = {"kind": "Tool", "name": "plain", "calls": [{"op": "node", "body": {"kind": "Item"}}], "input_schema": SCHEMA}
GIVES = dict(PLAIN, name="gives", calls=[{"op": "link", "src": OP, "dst": "$x", "kind": "see"}])


def write(who, ops, post=None):
    """the answer, or the refusal's words"""
    try: return batch.write(who, ops, post=post)
    except errors.Fail as f: return "%s %s" % (f.status, f.msg)


def refused(r): return r == "403 a shared tool may not hold grant operations"
def done(r): return isinstance(r, list)
def link(s, d, k): return {"op": "link", "src": s, "dst": d, "kind": k}


def place(kind):
    """the operator's record that A may file in"""
    return write(OP, [{"op": "node", "body": {"kind": kind, "name": "p", "version": 1}, "as": "p"}, link(A, "p", "change")])[0]["id"]


def tool(body, *more):
    """A's own tool; the operator and `more` may change it"""
    return write(A, [{"op": "node", "body": body, "as": "t"}] + [link(p, "t", "change") for p in (OP,) + more])[0]["id"]


def inside(t, p): return w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (t, p)) == 1


# ---- 1: the tool's own way in
for kind in ("Collection", "Setup"):
    P, gives, plain = place(kind), tool(GIVES), tool(PLAIN)
    r = write(A, [{"op": "node", "body": GIVES, "as": "t"}, link("t", P, "in")])
    C.add("1 %s: made and filed at once: refused" % kind, refused(r), r)
    r = write(A, [link(gives, P, "in")])
    C.add("1 %s: filed later, by its link alone: refused, and not in it" % kind, refused(r) and not inside(gives, P), r)
    r = write(A, [link(gives, P, 5)])
    C.add("1 %s: the same with the link's kind as a number: refused" % kind, refused(r), r)
    r = write(OP, [link(gives, P, "in")])
    C.add("1 %s: filed by the operator, whose tool it is not: refused" % kind, refused(r), r)
    r = write(A, [link(plain, P, "in")])
    C.add("3 %s: a plain tool is filed" % kind, done(r) and inside(plain, P), r)
    r = write(A, [{"op": "edit", "id": plain, "rev": 1, "body": GIVES}])
    C.add("1 %s: edited into one that gives rights once it is there: refused" % kind, refused(r), r)

# ---- 2: the place's way
gives = tool(GIVES); note = place("Note"); r = write(A, [link(gives, note, "in")])
C.add("3 in a record that is no Collection it may lie", done(r) and inside(gives, note), r)
r = write(OP, [{"op": "edit", "id": note, "rev": 1, "body": {"kind": "Note", "name": "q"}}])
C.add("3 that record's name is changed", done(r), r)
r = write(OP, [{"op": "edit", "id": note, "rev": 2, "body": {"kind": "Collection", "name": "q"}}])
C.add("2 the operator edits it into a Collection: refused", refused(r), r)
r = write(OP, [{"op": "node", "body": {"kind": "Collection", "name": "n"}, "as": "n"}, link(gives, "n", "in")])
C.add("2 a new Collection that takes it in the same write: refused", refused(r), r)

# ---- 4: a tool that came in unseen. B may change the tool and may not see the place, so the check cannot see it either
for kind in ("Collection", "Setup"):
    P, t = place(kind), tool(PLAIN, B); write(A, [link(t, P, "in")])
    r = write(B, [{"op": "edit", "id": t, "rev": 1, "body": GIVES}])
    if not done(r): C.add("4 %s: B's edit is refused" % kind, refused(r), r); continue   # were it seen one day, the rest has no case
    r = write(OP, [link(B, P, "see")])
    C.add("4 %s: a right given on the place: refused" % kind, refused(r), r)
    r = write(A, [link(B, P, 2)])
    C.add("4 %s: the same by one who may change it, its kind as a number: refused" % kind, refused(r), r)
    if kind == "Setup":
        r = write(OP, [{"op": "install"}, link(ALL, P, 110)])
        C.add("4 Setup: put in force: refused", refused(r), r)
    r = write(A, [{"op": "node", "body": {"kind": "Note", "name": "beside"}, "as": "n"}, link("n", P, "in")])
    C.add("3 %s: a note filed beside it shares no tool, and is filed" % kind, done(r), r)

    r = write(A, [link(P, place("Collection"), "in")])
    C.add("4 %s: filed into another Collection: refused" % kind, refused(r), r)
    r = write(A, [link(P.upper(), place("Collection").replace("-", ""), "in")])
    C.add("4 %s: the same with the ids in other forms: refused" % kind, refused(r), r)

    key = "place-%s" % kind; P = write(OP, [{"op": "node", "key": key, "body": {"kind": kind, "name": "k", "version": 1}, "as": "p"}, link(A, "p", "change")])[0]["id"]
    t = tool(PLAIN, B); write(A, [link(t, P, "in")]); C.add("   %s: a place at a key" % kind, done(write(OP, [{"op": "end", "id": P}])) and inside(t, P))
    r = write(B, [{"op": "edit", "id": t, "rev": 1, "body": GIVES}]); C.add("   %s: the edit nobody there sees" % kind, done(r), r)
    context.AGENT.repress = frozenset([key])   # as tools/call.py run_writes says it for a step with existing "unend"
    r = write(OP, [{"op": "node", "key": key, "body": {"kind": kind, "name": "k", "version": 1}}]); context.AGENT.repress = frozenset()
    C.add("4 %s: brought back by its key: refused, and still ended" % kind, refused(r) and w.one("SELECT core_ended_at(%s) IS NOT NULL", (P,)), r)

def run(who, name):
    try: return call.call_tool(who, name, {})
    except errors.Fail as f: return "%s %s" % (f.status, f.msg)

P, t = place("Setup"), tool(dict(PLAIN, name="made_here"), B); r = write(A, [link(t, P, "in")]), write(OP, [link(OP, P, 110)]); C.add("   a Setup with a tool is landed", done(r[0]) and done(r[1]), r)
r = run(OP, "made_here"); C.add("4 the plain tool runs for whom its Setup is landed on", not isinstance(r, str), r)
r = write(B, [{"op": "edit", "id": t, "rev": 1, "body": dict(GIVES, name="made_here", calls=[{"op": "node", "body": {"kind": "Item"}, "as": "x"}, {"op": "link", "src": A, "dst": "x", "kind": "see"}])}])
C.add("   it is edited unseen", done(r), r)
r = run(OP, "made_here"); C.add("4 now that it gives a right, it is refused when it runs", refused(r), r)

# ---- 5: the cost
P = place("Collection")
for i in range(6): write(A, [o for k in range(500) for o in ({"op": "node", "body": {"kind": "Note", "n": k}, "as": "n%d" % k}, link("n%d" % k, P, "in"))])
w.su.execute("ANALYZE link"); read = []   # as on a brain in use: with nothing known of the table a small one is read whole
def reads(c, _out):
    read.append(c.execute("SELECT sum(coalesce(seq_tup_read, 0) + coalesce(idx_tup_fetch, 0)) FROM pg_stat_xact_all_tables WHERE relname LIKE 'link%'").fetchone()[0])
r = write(A, [{"op": "node", "body": {"kind": "Note", "name": "one more"}, "as": "n"}, link("n", P, "in")], post=reads)
C.add("5 a filing into a Collection of 3,000 reads few links", done(r) and w.one("SELECT count(*) FROM link WHERE dst = %s AND kind = 5", (P,)) == 3001 and read[0] < 300, (r, read))

postgres.pool.close(); su.close(); app.close()
finish("94_shared_tools", C, "a tool that gives rights is not shared by any way into a Setup or Collection of the operator's, nor by a right on the place; a filing does not read what lies there",
       {"links read by one filing beside 3,000": int(read[0])}, "records/batch.py write and tools/declared_tools.py after_write as the API runs them; core_app through the walls")
