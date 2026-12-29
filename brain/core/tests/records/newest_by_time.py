"""records/newest_by_time.py · the readers that decide by a record's newest fact of a kind take it by time (at, then id), so a fact
written after a carry, whose number may lie under the carried ones, is still the newest. On each record: the carried facts hold high
numbers and the earlier time, the fact written after them a low number and the later time (the counters began again near 1).
  1 delete: start, cancel, start again across the switch: the sweep reads the new start (signin/account_end.py OWN_FACTS)
  2 erase: a begin carried, a resume after it: the resume is the latest (api/erase LATEST and core_erase_stop)
  3 verified_email: the address verified after the switch is the one read (server/who.py verified_email)
  4 a grant and any kind: the newest fact of a kind (tools/session.py NEWEST_FACT_OF_KIND, the runs' grant list)
  5 a person's node budget: the limit declared after the switch is the one a missing counter is made from (limits/budget.py)
  6 a release's stage: the stage said after the switch is the stage (core_release_stage)
  7 equal times in one transaction: the higher number is the newer, as before
  8 a base with sound numbers: the same answers as by number alone
  9 a loop's daily cap: the cap an operator declared after the switch is charged (core_cap_charge)
 10 owner.lost: a record that lost its owners before the switch and came back after it is not ended again (core_end_cascade)
 11 the trim of releases: a release made after the switch is among the newest three, not cut (core_releases_trim)
 12 a record's end: of two ends none undid, the one in force first is the end (core_node_end_from_facts)"""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import account_end
from core.api import erase as api_erase
from core.api.server import who
from core.api.tools import session
from core.api.limits import budget
from lc import *

C = Checks()
w, op = world("core_newest_by_time")
P = person(w, 2, "P")
HIGH, LOW = 9380000, 40017                       # a carried number and one given after the switch
OLD, NEW = "2026-12-27 20:00:00+00", "2026-12-28 23:00:00+00"


def put(node, body, source, by, i, at):
    """a fact with its number and time as a carry or the server gave them (setup only, as the carry copies rows)"""
    with w.su.transaction():
        w.su.execute("SET LOCAL session_replication_role = replica")
        w.su.execute("INSERT INTO fact (node, id, body, source, by, at, seq) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                     (node, i, J(body), source, by, at, i))


def one(sql, p=()):
    r = w.su.execute(sql, p).fetchone()
    return r[0] if r else None


body = lambda x: (x if isinstance(x, dict) else __import__("json").loads(x)) if x is not None else None

# 1 delete: start and cancel carried, a start again after the switch
put(P, {"kind": "delete-start", "hash": "a" * 64}, "signin", P, HIGH, OLD)
put(P, {"kind": "delete-off"}, "signin", P, HIGH + 1, OLD)
put(P, {"kind": "delete-start", "hash": "b" * 64}, "signin", P, LOW, NEW)
got = body(one(account_end.OWN_FACTS, (P, "signin", P)))
C.add("1 the sweep reads the start made after the switch, not the carried cancel", got and got.get("kind") == "delete-start" and got.get("hash") == "b" * 64, got)

# 2 erase: a begin carried, a resume after the switch
put(P, {"op": "begin"}, "erase", P, HIGH + 2, OLD)
put(P, {"op": "resume"}, "erase", P, LOW + 1, NEW)
C.add("2 the latest erase mark is the resume written after the switch", one("SELECT s.body->>'op'" + api_erase.LATEST, (P,)) == "resume")
C.add("2 ...so the person is not held as stopped", one("SELECT " + api_erase.STOPPED, (P,)) is False)

# 3 verified_email: the address verified after the switch
ID = w.person(9, J({"kind": "Thing", "name": "identity of P"}))
put(ID, {"kind": "verified_email", "email": "old@example.test"}, "signin", op, HIGH + 3, OLD)
put(ID, {"kind": "verified_email", "email": "new@example.test"}, "signin", op, LOW + 2, NEW)
who.keys.key_id = lambda o, k: ID
got = who.verified_email(w.su, op, str(P))
C.add("3 the address verified after the switch is the one read", (got.get("email") if isinstance(got, dict) else got) == "new@example.test", got)

# 4 a grant: the newest fact of the kind
put(P, {"kind": "grant", "to": "old"}, "test", P, HIGH + 4, OLD)
put(P, {"kind": "grant", "to": "new"}, "test", P, LOW + 3, NEW)
C.add("4 the newest grant is the one written after the switch", (body(one(session.NEWEST_FACT_OF_KIND, (P, "grant"))) or {}).get("to") == "new")

# 5 a person's node budget
B = w.person(11, J({"kind": "Thing", "name": "budget of P"}))
put(B, {"meter": "nodes", "limit": 5}, "signin", op, HIGH + 5, OLD)
put(B, {"meter": "nodes", "limit": 7}, "signin", op, LOW + 4, NEW)
DECLARED = getattr(budget, "DECLARED_NODES", None) or (   # before it had a name, counter_again ran this text inline
    "SELECT f.body->'limit' FROM fact f WHERE f.node = %s AND f.body->>'meter' = 'nodes' AND f.body ? 'limit' ORDER BY f.id DESC LIMIT 1")
C.add("5 the node limit declared after the switch is the one read", one(DECLARED, (B,)) == 7)

# 6 a release's stage
R = w.person(10, J({"kind": "Thing", "name": "a record that did not fit"}))
put(R, {"kind": "substrate", "stage": "marked for deletion"}, "operator", op, HIGH + 6, OLD)
put(R, {"kind": "substrate", "stage": "elaborated"}, "operator", op, LOW + 5, NEW)
C.add("6 the stage said after the switch is the stage", one("SELECT core_release_stage(%s)", (R,)) == "elaborated")

# 7 equal times in one transaction: the higher number is the newer
Q = person(w, 3, "Q")
put(Q, {"kind": "grant", "to": "first"}, "test", Q, 100, NEW)
put(Q, {"kind": "grant", "to": "second"}, "test", Q, 101, NEW)
C.add("7 equal times: the higher number is the newer", (body(one(session.NEWEST_FACT_OF_KIND, (Q, "grant"))) or {}).get("to") == "second")

# 8 sound numbers: time and number agree, the answer is the one by number
S = person(w, 4, "S")
put(S, {"kind": "delete-start", "hash": "c" * 64}, "signin", S, 200, OLD)
put(S, {"kind": "delete-off"}, "signin", S, 201, NEW)
by_number = body(one("SELECT body FROM fact WHERE node = %s AND source = 'signin' AND by = %s ORDER BY id DESC LIMIT 1", (S, S)))
C.add("8 sound numbers: the same answer as by number", body(one(account_end.OWN_FACTS, (S, "signin", S))) == by_number)

# 9 a loop's daily cap
L = new(w, op, {"kind": "Thing", "name": "a loop"})
put(L, {"kind": "loop-cap", "limit": 5}, "test", op, HIGH + 7, OLD)
put(L, {"kind": "loop-cap", "limit": 9}, "test", op, LOW + 6, NEW)
w.run(op, "SELECT core_cap_charge(%s, 'loop-changes-2026-12-29')", (L,))
C.add("9 the cap declared after the switch is the one charged", one("SELECT lim FROM meter WHERE node = %s AND key = 'loop-changes-2026-12-29'", (L,)) == 9)

# 10 owner.lost: lost before the switch, back after it
X = w.node(op, 12, "a record with no owner link")
C.add("10 (setup) the record has no owner link", one("SELECT count(*) FROM link WHERE src = %s AND kind = 6", (X,)) == 0)
put(X, {"op": "owner.lost"}, "core", op, HIGH + 8, OLD)
put(X, {"op": "node.unend", "reason": "owner"}, "core", op, LOW + 7, NEW)
WK = w.run(op, "SELECT core_key_id('core:worker')::text")[0][0]
w.su.execute("INSERT INTO core_carry (node) VALUES (%s) ON CONFLICT DO NOTHING", (X,))
w.run(WK, "SELECT core_end_cascade(500)")
C.add("10 a record back after the switch is not ended by its loss before it", one("SELECT count(*) FROM node_end WHERE node = %s", (X,)) == 0)

# 11 the trim of releases: three carried (high numbers, the earlier time), one made after the switch; the first stays in force
def release(v):
    rel = "Trim@%d.0.0" % v
    return [{"package": "Trim", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": "Trim", "version": "%d.0.0" % v, "digest": rel, "types": ["t"],
                                           "names": {}, "members": [], "public": [], "contributions": [], "uses": {}}, "grants": [{"kind": "see", "holder": ALL}]},
        {"key": "installed:trim", "body": {"kind": "Installed", "package": "Trim", "version": "1.0.0", "release": "Trim@1.0.0", "digest": "Trim@1.0.0"},
         "grants": [{"kind": "see", "holder": ALL}]}]}]
apply = lambda v: w.run(op, "SELECT core_apply(%s::json, only_these => ARRAY['new', 'changed', 'gone', 'gains', 'loses'])", (J(release(v)),))[0][0]
rid = lambda v: w.one("SELECT core_apply_id(%s, NULL, %s)", (op, "release:Trim@%d.0.0" % v))
for v in (1, 2, 3):
    apply(v)
    with w.su.transaction():                            # as the carry left them: the high number, the earlier time
        w.su.execute("SET LOCAL session_replication_role = replica")
        w.su.execute("UPDATE node SET seq = %s WHERE id = %s", (HIGH + 10 + v, rid(v)))
        w.su.execute("UPDATE node_now SET seq = %s WHERE node = %s", (HIGH + 10 + v, rid(v)))   # its made copy, as the carry makes it
        w.su.execute("UPDATE fact SET at = %s WHERE node = %s AND source = 'core' AND body->>'op' = 'node.create'", (OLD, rid(v)))
apply(4)
b4 = body(w.one("SELECT body FROM node WHERE id = %s", (rid(4),)))
C.add("11 the release made after the switch is whole", b4.get("types") == ["t"] and not b4.get("trimmed"), b4)

# 12 a record's end: two ends none undid, the carried one first in time
E = new(w, op, {"kind": "Thing", "name": "ended twice"})
put(E, {"op": "node.end", "reason": "test"}, "core", op, HIGH + 9, OLD)
put(E, {"op": "node.end", "reason": "test"}, "core", op, LOW + 8, NEW)
C.add("12 the end in force first is the end", one("SELECT fact FROM core_node_end_from_facts() WHERE node = %s", (E,)) == HIGH + 9)

finish("core_newest_by_time", C, "the newest fact of a kind is taken by time, then number")
