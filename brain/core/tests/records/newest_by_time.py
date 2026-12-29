"""records/newest_by_time.py · the readers that decide by a record's newest fact of a kind take it by time (at, then id), so a fact
written after a carry, whose number may lie under the carried ones, is still the newest. On each record: the carried facts hold high
numbers and the earlier time, the fact written after them a low number and the later time (the counters began again near 1).
  1 delete: start, cancel, start again across the switch: the sweep reads the new start (signin/account_end.py OWN_FACTS)
  2 erase: a begin carried, a resume after it: the resume is the latest (api/erase LATEST and core_erase_stop)
  3 verified_email: the address verified after the switch is the one read (server/who.py verified_email)
  4 a grant and any kind: the newest fact of a kind (tools/session.py NEWEST_FACT_OF_KIND, the runs' grant list)
  5 a meter's limit: the limit declared after the switch is the declared one (meter_limit_diff)
  6 a release's stage: the stage said after the switch is the stage (core_release_stage)
  7 equal times in one transaction: the higher number is the newer, as before
  8 a base with sound numbers: the same answers as by number alone"""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import account_end
from core.api import erase as api_erase
from core.api.server import who
from core.api.tools import session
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

# 5 a meter's limit
w.su.execute("INSERT INTO meter (node, key, lim) VALUES (%s, 'nodes', 7)", (P,))
put(P, {"meter": "nodes", "limit": 5}, "test", op, HIGH + 5, OLD)
put(P, {"meter": "nodes", "limit": 7}, "test", op, LOW + 4, NEW)
C.add("5 the limit declared after the switch is the declared one: no difference", one("SELECT count(*) FROM meter_limit_diff WHERE node = %s", (P,)) == 0)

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

finish("core_newest_by_time", C, "the newest fact of a kind is taken by time, then number")
