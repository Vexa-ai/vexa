"""Lift rows (core/sql/access/rules.sql): the shape of rule row that the two exceptions to the limits on open sessions need. No class is
switched on here.
  1 link_rights passes the link's target to the rule; the table ships empty;
  2 holder "connections": the core setting broker_identity, read at every use; none, garbage or a broker with operator rights: nobody;
  3 dst "own_record": the caller made it (core_creator), may change it, nothing is filed in it, of the rule's node kind; no target: false;
  4 dst "unheld_by_connections": the connections identity holds no live see or change on it or on a collection it is in; no target: false;
  5 the CHECKs: an unknown holder or dst, own_record without a node kind, a node kind on any other dst, are refused; a duplicate too;
  6 through link_rights: a lift row never narrows and is not read there (core/sql/access/rules.sql): the core's answer stands and nothing is
    said, on an own key and on a record of another kind alike; asked itself, the rule tells the two apart by the link's target."""
import json, re
from lc import *

C = Checks()
DB = "core_write_rule_lifts"
w, OP = world(DB)                 # a brain as an install makes it: with its operator, whom no broker may be
heard = []
w.app.add_notice_handler(lambda d: heard.append(d.message_primary))
SQL = os.path.join(REPO, "core", "sql")

# 1 · a new brain
C.add("1 the table ships empty", w.one("SELECT count(*) FROM core_write_row") == 0)

A, B, BRK = w.person(2, "A"), w.person(3, "B"), w.person(4, "the broker")
KEY = w.node(A, 10, json.dumps({"kind": "KeyConnection"}))
OTHER = w.node(A, 11, json.dumps({"kind": "Note"}))
NOTJSON = w.node(A, 12, "not json")
BKEY = w.node(B, 13, json.dumps({"kind": "KeyConnection"}))
FULL = w.node(A, 14, json.dumps({"kind": "KeyConnection"}))
INSIDE = w.node(A, 15, json.dumps({"kind": "Note"}))
w.link(A, INSIDE, FULL, IN)
COLL, TOP, LEAF = w.node(A, 20, "a collection"), w.node(A, 21, "its parent"), w.node(A, 22, "a record")
w.link(A, COLL, TOP, IN); w.link(A, LEAF, COLL, IN)


def broker(v):
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', %s::jsonb) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                 (json.dumps(v),))
def rules(*rows):
    w.su.execute("DELETE FROM core_write_row")
    for r in rows: w.su.execute("INSERT INTO core_write_row (class, kind, op, holder, dst, node_kind) VALUES (%s, %s, %s, %s, %s, %s)", r)
def says(cls, k, src, d, three=False, who=A):
    """every rule of the class, asked as the core asks it (core_write_rule_eval, role all), with no record when three"""
    with As(w.su, who) as c:
        c.execute("SELECT set_config('core.class', %s, true)", ("%s:%s" % (cls, who),))
        return c.execute("SELECT core_write_rule_eval(%s, %s, %s, true, 'all', false)", (k, src, None if three else d)).fetchone()[0]

# 2 · holder connections
rules(("open", 2, "add", "connections", "any", ""))
broker(BRK)
C.add("2 the broker named: its source holds, another's does not", (says("open", 2, BRK, KEY), says("open", 2, B, KEY)) == (True, False))
broker(None)
C.add("2 no broker named: nobody holds", says("open", 2, BRK, KEY) is False)
broker("not an id")
C.add("2 garbage in the setting: nobody holds", says("open", 2, BRK, KEY) is False)
broker(A); w.su.execute("SELECT 1")
op_like = w.one("SELECT core_broker_ok(%s)", (A,))
C.add("2 read at every use: the setting moved, the answer moved", says("open", 2, A, KEY) is op_like)

# 3 · own_record
broker(BRK)
rules(("open", 2, "add", "connections", "own_record", "KeyConnection"))
got = {n: says("open", 2, BRK, d) for n, d in (("own key", KEY), ("another kind", OTHER), ("not json", NOTJSON), ("B's key", BKEY), ("something filed in it", FULL))}
C.add("3 own_record: only the caller's own record of the kind, with nothing filed in it",
      got == {"own key": True, "another kind": False, "not json": False, "B's key": False, "something filed in it": False}, got)
C.add("3 B asking about A's key: false", says("open", 2, BRK, KEY, who=B) is False)
C.add("3 no target (the three-argument form): false, never «any»", says("open", 2, BRK, KEY, three=True) is False)

# 4 · unheld_by_connections
rules(("connector", 5, "add", "any", "unheld_by_connections", ""))
C.add("4 nothing held: holds", says("connector", 5, LEAF, COLL) is True)
w.link(A, BRK, COLL, SEE)
C.add("4 the broker sees the collection: refused", says("connector", 5, LEAF, COLL) is False)
w.unlink(A, BRK, COLL, SEE); w.link(A, BRK, TOP, CHANGE)
C.add("4 the broker holds change on a collection it is in: refused", says("connector", 5, LEAF, COLL) is False)
w.unlink(A, BRK, TOP, CHANGE)
w.link(A, BRK, COLL, SEE, "2000-01-01T00:00:00Z")
C.add("4 an ended grant: holds", says("connector", 5, LEAF, COLL) is True)
w.unlink(A, BRK, COLL, SEE)
broker(None)
C.add("4 no broker named: holds", says("connector", 5, LEAF, COLL) is True)
C.add("4 no target: false", says("connector", 5, LEAF, COLL, three=True) is False)
C.add("4 another class: no rule, no answer", says("open", 5, LEAF, COLL) is None)

# 5 · the CHECKs
def refused(row):
    try:
        with w.su.transaction():
            w.su.execute("INSERT INTO core_write_row (class, kind, op, holder, dst, node_kind) VALUES (%s, %s, %s, %s, %s, %s)", row)
        return False
    except psycopg.Error: return True
rules()
bad = {"unknown holder": ("open", 2, "add", "broker", "any", ""), "unknown dst": ("open", 2, "add", "any", "held", ""),
       "own_record without a kind": ("open", 2, "add", "any", "own_record", ""), "a kind on any": ("open", 2, "add", "any", "any", "KeyConnection"),
       "a kind that is no word": ("open", 2, "add", "any", "own_record", "Key Connection;")}
C.add("5 every bad row is refused", all(refused(r) for r in bad.values()), {n: refused(r) for n, r in bad.items()})
rules(("open", 2, "add", "connections", "own_record", "KeyConnection"))
C.add("5 a duplicate is refused", refused(("open", 2, "add", "connections", "own_record", "KeyConnection")))
C.add("5 core_app may not run the connections reader", "permission denied" in w.act(A, "SELECT core_rule_connections()"))

# 6 · through link_rights
broker(BRK)
def add(d):
    del heard[:]
    try:
        with w.app.transaction():
            w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.class', %s, true)", (A, "open:" + A))
            w.app.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BRK, d, SEE))
            raise psycopg.Rollback()
    except psycopg.Rollback: pass
    except psycopg.Error as e: return e.sqlstate, list(heard)
    return "done", list(heard)
C.add("6 a see from the broker on an own key: allowed, nothing said, and the rule says yes", add(KEY) == ("done", []) and says("open", 2, BRK, KEY) is True, add(KEY))
C.add("6 the same on a record of another kind: refused, as a see for anyone else, nothing said, and the rule asked itself says no",
      add(OTHER) == ("42501", []) and says("open", 2, BRK, OTHER) is False, add(OTHER))
rules(); broker(None)
finish("rules_lifts", C, "lift rows: the exceptions for open sessions as rule rows (holder connections, dst own_record and unheld_by_connections); no class is switched on")
