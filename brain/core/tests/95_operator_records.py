"""A tool without the operator's vouch, on a record that a member of the operator's group wrote (core/api/tools/operator_records.py,
step_limits). A package installed at a group has such tools. A member is a person too: what they wrote for themself is theirs to name.

Checked on a fresh database; the tool calls run in-process through run_declared, over a pool of core_app connections:
  1. a member uses the tool on a record of their own, of a kind the tool's package owns: a fact, an edit and a link pass, as they do for
     an ordinary person;
  2. another person names a plain record of the member's: it passes where they may change it, and the walls refuse it where they may not;
  3. every other kind is closed to change: one that no package or another one declares, one that the tool's Setup lists but a package on all has, a record with no kind, any kind for a tool of no
     package, and what decides how the brain works, also when the tool's package says that kind is its own;
  4. what a release brought stays closed: a record filed in a Setup, also when the caller does not see where it is filed;
  5. a record the first operator's own identity or an automation's wrote stays closed: no person wrote it;
  6. what a member wrote as a person, of any kind, may be pointed at: by a link from a record the same call makes or from one that
     the tool may change, and by nothing else;
  7. an ordinary person's own record of a core kind is as it was, and a tool the operator vouches for is not asked."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.tools import call
from core.api.tools import operator_records
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, uuid
from psycopg_pool import ConnectionPool
from lib import *
import lib; lib.ELEVATE = True

C = Checks(); J = json.dumps
DB = "core_operator_records"
su, app = fresh_db(DB); w = World(DB, su, app)
OP = bootstrap(DB, "owner@records.example")
G = w.run(OP, "SELECT core_key_id('operator:group')::text")[0][0]
TOM, PRIYA = w.person(9821, J({"kind": "Person", "name": "tom"})), w.person(9822, J({"kind": "Person", "name": "priya"}))
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=30)).isoformat()
w.must(PRIYA, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (PRIYA, J({"consent": "member", "group": G, "until": until})))
w.run(OP, "SELECT core_member_add(%s, %s)", (PRIYA, G))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
context.AGENT.rid, context.AGENT.dry = None, False
NAMES = {"type": "object", "properties": {"n": {"type": "string"}}, "required": ["n"]}
FACT = [{"op": "fact", "node": {"$in": "n"}, "source": "x", "body": {"a": 1}}]
EDIT = [{"op": "edit", "id": {"$in": "n"}, "rev": 1, "body": {"kind": "Note", "says": "changed"}}]
LINK = [{"op": "node", "as": "x", "body": {"kind": "Note"}}, {"op": "link", "src": "x", "dst": {"$in": "n"}, "kind": 103}]


def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0])
def tool_in(*kinds, name=None):
    """a tool that tom's package brought, whose Setup lists these kinds; everybody here sees both"""
    s = mk(TOM, {"kind": "Setup", "name": name or "p" + uuid.uuid4().hex[:8], "version": 1, "kinds": list(kinds)}); t = mk(TOM, {"kind": "Tool", "name": "t"})
    w.link(TOM, t, s, IN)
    for who in (PRIYA, OP): w.link(TOM, who, s, SEE); w.link(TOM, who, t, SEE)
    return t
def run(me, steps, node, vouched=False, by=None):
    tid = by or NOTES; steps = [{**s, "key": "tool:%s:k" % tid} if s.get("key") == "KEY" else s for s in steps]
    tool = {"id": tid, "rev": 1, "kind": "Tool", "input_schema": NAMES, "calls": steps, "vouched": vouched}
    try: return call.run_declared(me, "t", tool, False, {"n": node}, None), None
    except errors.Fail as f: return None, f
def r2(f): return f is not None and f.status == 403 and "operator-vouched" in json.dumps(f.extra)
def said(f): return f and (f.status, f.msg, f.extra)


NOTES = tool_in("Note", "Practice")
C.add("priya is a member of the operator's group, tom is not", [w.one("SELECT core_operator_member(%s)", (x,)) for x in (PRIYA, TOM)] == [True, False])

# 1
for who, name in ((TOM, "tom"), (PRIYA, "priya, a member")):
    for what, steps in (("a fact", FACT), ("an edit", EDIT), ("a link", LINK)):
        a, f = run(who, steps, mk(who, {"kind": "Note", "says": "mine"}))
        C.add("1 %s, on a plain record of their own: %s passes" % (name, what), f is None, said(f))

# 2
theirs = mk(PRIYA, {"kind": "Note", "says": "priya's"})
w.link(PRIYA, TOM, theirs, SEE)
a, f = run(TOM, LINK, theirs); C.add("2 tom links to a plain record of priya's that he may see", f is None, said(f))
a, f = run(TOM, FACT, theirs); C.add("2 a fact on it, where he may not change it: the walls refuse, not this check", f is not None and not r2(f), said(f))
w.link(PRIYA, TOM, theirs, CHANGE)
a, f = run(TOM, FACT, theirs); C.add("2 a fact on it passes once he may change it", f is None, said(f))

# 3
closed = {k: mk(PRIYA, {"kind": "Note"}) for k in sorted(operator_records.DECIDES)}
greedy = tool_in(*closed)                                 # its package says that each of them is its own
su.execute("SET session_replication_role = replica")      # the kind is set past the rules of each kind: this test asks who may name such a record
for k, n in closed.items(): su.execute("UPDATE node SET body = %s WHERE id = %s", (J({"kind": k, "name": "x"}), n))
su.execute("SET session_replication_role = origin")
for k, n in closed.items(): C.add("3 %s that a member wrote stays closed" % k, n in operator_records.closed(PRIYA, greedy, [n]))
later = mk(PRIYA, {"kind": "Later", "says": "a kind that no package here declares"}); note = mk(PRIYA, {"kind": "Note"})
for what, n, by in (("a kind the tool's package does not declare", later, NOTES), ("a kind that only another package declares", note, tool_in("Memo")), ("any kind, for a tool of no package", note, str(uuid.uuid4()))):
    a, f = run(PRIYA, FACT, n, by=by); C.add("3 %s stays closed" % what, r2(f), said(f))
a, f = run(PRIYA, FACT, later, by=tool_in("Later")); C.add("3 the same record passes for a tool whose package declares its kind", f is None, said(f))
base = mk(OP, {"kind": "Setup", "name": "Diary", "version": 1, "kinds": ["Entry"]}); w.link(OP, ALL, base, 110)
entry = mk(PRIYA, {"kind": "Entry", "says": "a kind of a package that everybody has"}); claims = tool_in("Entry", "Later")
for who, name in ((PRIYA, "the member"), (TOM, "tom, who may change it")):
    if who == TOM: w.link(PRIYA, TOM, entry, CHANGE)
    a, f = run(who, FACT, entry, by=claims); C.add("3 a kind of a package on all stays closed to %s, for a tool whose Setup lists it too" % name, r2(f), said(f))
a, f = run(PRIYA, FACT, later, by=claims); C.add("3 the same tool still changes a kind that is its package's alone", f is None, said(f))
again = mk(OP, {"kind": "Setup", "name": "Diary", "version": 2, "kinds": ["Page"]}); w.link(OP, ALL, again, 110)
a, f = run(PRIYA, FACT, entry, by=claims); C.add("3 a kind that the package on all listed once stays closed", r2(f), said(f))
a, f = run(PRIYA, FACT, entry, by=tool_in("Entry", name="Diary")); C.add("3 the package on all keeps its kind at a group too", f is None, said(f))
for body in ("just words", J(["a"]), J({"says": "no kind"}), J({"kind": 7})):
    a, f = run(PRIYA, FACT, mk(PRIYA, body)); C.add("3 a record with no kind stays closed: %s" % body, r2(f), said(f))

# 4
setup = mk(PRIYA, {"kind": "Setup", "name": "base", "version": 1})
brought = mk(PRIYA, {"kind": "Practice", "name": "how"}); w.link(PRIYA, brought, setup, IN); w.link(PRIYA, TOM, brought, CHANGE)
for who, name in ((PRIYA, "the member"), (TOM, "tom, who does not see the Setup")):
    a, f = run(who, FACT, brought); C.add("4 a record filed in a Setup stays closed to %s" % name, r2(f), said(f))
shelf = mk(PRIYA, {"kind": "Collection", "name": "mine"}); kept = mk(PRIYA, {"kind": "Note"}); w.link(PRIYA, kept, shelf, IN)
a, f = run(PRIYA, FACT, kept); C.add("4 a plain record filed in a member's own collection passes", f is None, said(f))

# 5
made = mk(OP, {"kind": "Note"}); person = w.one("SELECT body FROM node WHERE id = %s", (OP,))
C.add("5 the first operator's writer is judged by its own record", (made in operator_records.closed(OP, NOTES, [made])) == (operator_records.kind_in(person) != "Person"), person)
su.execute("SET session_replication_role = replica"); su.execute("UPDATE node SET body = %s WHERE id = %s", (J({"kind": "Identity"}), OP)); su.execute("SET session_replication_role = origin")
C.add("5 what an identity that is no Person wrote stays closed", not w.one("SELECT core_operator_member(%s)", (OP,)) or made in operator_records.closed(OP, NOTES, [made]))

# 6
dana = mk(PRIYA, {"kind": "Person", "name": "Dana Example", "email": "dana@example.test"}); w.link(PRIYA, TOM, dana, SEE)
for who, name in ((PRIYA, "the member"), (TOM, "tom, who may see it")):
    a, f = run(who, LINK, dana); C.add("6 a new record links to a contact: %s" % name, f is None, said(f))
other_ways = {"a fact": FACT, "an edit": [{**EDIT[0], "body": {"kind": "Person", "name": "changed"}}], "a link from it": [LINK[0], {**LINK[1], "src": {"$in": "n"}, "dst": "x"}],
              "a link that gives sight": [LINK[0], {**LINK[1], "kind": SEE}], "an end": [{"op": "end", "id": {"$in": "n"}}],
              "a link and a fact in one call": [*LINK, *FACT], "a link from what was pressed before": [{**LINK[0], "key": "KEY", "existing": "unend"}, LINK[1]]}
for what, steps in other_ways.items():
    a, f = run(PRIYA, steps, dana); C.add("6 %s on a contact: refused" % what, f is not None and f.status == 403, said(f))
for n, what in ((later, "of a kind no package declares"), (closed["Group"], "a Group"), (closed["Mapping"], "a Mapping")):
    a, f = run(PRIYA, LINK, n, by=greedy); C.add("6 a new record links to one %s" % what, f is None, said(f))
a, f = run(PRIYA, LINK, mk(PRIYA, "just words")); C.add("6 a record with no kind stays closed to such a link too", r2(f), said(f))
filed = mk(PRIYA, {"kind": "Person", "name": "brought"}); w.link(PRIYA, filed, setup, IN)
a, f = run(PRIYA, LINK, filed); C.add("6 a Person that a release brought stays closed to such a link too", r2(f), said(f))

from_note = [{"op": "link", "src": {"$in": "m"}, "dst": {"$in": "n"}, "kind": 103}]
def run_from(me, src, dst, kind=103, more=()):
    steps = [{**from_note[0], "kind": kind}, *more]
    tool = {"id": NOTES, "rev": 1, "kind": "Tool", "vouched": False, "calls": steps,
            "input_schema": {"type": "object", "properties": {"n": {"type": "string"}, "m": {"type": "string"}}, "required": ["n", "m"]}}
    try: return call.run_declared(me, "t", tool, False, {"n": dst, "m": src}, None), None
    except errors.Fail as f: return None, f
own_note, toms = (mk(who, {"kind": "Note"}) for who in (PRIYA, TOM))
a, f = run_from(PRIYA, own_note, later); C.add("6 a record of a kind the package declares links to one of a kind it does not", f is None, said(f))
a, f = run_from(TOM, toms, dana); C.add("6 an ordinary person's record links to a contact of the member's", f is None, said(f))
a, f = run_from(PRIYA, later, own_note); C.add("6 a link from a record the tool may not change: refused", r2(f), said(f))
a, f = run_from(PRIYA, later, later); C.add("6 a link from such a record to itself: refused", r2(f), said(f))
a, f = run_from(PRIYA, own_note, later, kind=SEE); C.add("6 a link that gives sight from a record it may change: refused", f is not None and f.status == 403, said(f))
a, f = run_from(PRIYA, own_note, later, more=FACT); C.add("6 a link to it and a fact on it in one call: refused", r2(f), said(f))
a, f = run_from(PRIYA, own_note, brought); C.add("6 what a release brought stays closed to such a link", r2(f), said(f))

# 7
mine = mk(TOM, {"kind": "Collection", "name": "tom's"})
a, f = run(TOM, FACT, mine); C.add("7 an ordinary person's own collection: as it was", f is None, said(f))
a, f = run(PRIYA, FACT, brought, vouched=True); C.add("7 a tool the operator vouches for is not asked", f is None, said(f))
finish("95_operator_records", C, "of what a member of the operator's group wrote as a person, a tool without the operator's vouch may change the kinds its own package owns and point at the rest")
