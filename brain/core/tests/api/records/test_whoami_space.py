"""GET /v1/whoami's space=0, offline: no database (psycopg, psycopg_pool and cryptography present, as in the
core's venv). The way into a transaction is replaced by a stand-in that answers each statement from memory and records it. It proves: space=0 issues no SPACE statement and answers space: []; with no parameter the space is read
and answered as before; the groups are read in one statement and answered in core_groups' order, None where the caller may not see one;
space is 1 or 0."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import nodes
from core.api.request import errors
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys


os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

C = client.Checks()
ME, G1, G2, G3, N1 = keys.fid(9911), keys.fid(9912), keys.fid(9913), keys.fid(9914), keys.fid(9915)
VISIBLE = {G3: '{"kind":"Group","name":"c"}', G1: '{"kind":"Group","name":"a"}'}   # G2: the caller may not see it
SQL = []


class FakeTx:
    def __init__(s, caller): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, a=None):
        SQL.append(sql); got = []
        if "core_groups()" in sql: got = [(g,) for g in (ME, G1, G2, transaction.ALL, G3)]
        elif sql == nodes.SPACE: got = [(N1, '{"kind":"Thing"}', 0, False)]
        elif "ANY" in sql and "FROM node" in sql: got = [(g, VISIBLE[g]) for g in sorted(VISIBLE) if g in a[0]]   # the database's order, not the groups'
        elif "FROM node WHERE id = %s" in sql: got = [('{"kind":"Person"}', 3)] if a[0] == ME else []
        class R:
            def fetchall(_): return got
            def fetchone(_): return got[0] if got else None
        return R()


transaction.tx = FakeTx


def run(q):
    del SQL[:]; return nodes.whoami(ME, q)


w = run({"space": ["0"]})
C.add("space=0: no SPACE statement", nodes.SPACE not in SQL, len(SQL))
C.add("space=0: space is []", w["space"] == [], w["space"])
C.add("space=0: caller and node still answered", w["caller"] == ME and w["node"] == {"body": '{"kind":"Person"}', "rev": 3}, w)
d = run(None); d2 = run({})
C.add("default: the SPACE statement is issued", SQL.count(nodes.SPACE) == 1, len(SQL))
C.add("default: space answered", d["space"] == [{"id": N1, "body": '{"kind":"Thing"}'}] and d2 == d, d["space"])
C.add("space=1: as the default", run({"space": ["1"]}) == d)
G = [{"id": G1, "body": VISIBLE[G1]}, {"id": G2, "body": None}, {"id": G3, "body": VISIBLE[G3]}]
C.add("groups: core_groups' order, unseen None, caller and «all» left out", d["groups"] == G and w["groups"] == G, d["groups"])
run(None)
C.add("groups: one statement for all of them", sum(1 for x in SQL if x != nodes.SPACE and "FROM node" in x and "ANY" in x) == 1
      and [x for x in SQL if "FROM node WHERE id = %s" in x] == ["SELECT body, rev FROM node WHERE id = %s AND core_may_see(id)"], SQL)
try: run({"space": ["2"]}); C.add("space=2 refused", False)
except errors.Fail as e: C.add("space=2 refused", "space" in str(e.args) or getattr(e, "status", 400) == 400)
sys.exit(C.done("whoami space=0"))
