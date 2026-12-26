"""POST /v1/apply's own path on a real database (core/sql/packages/release.sql, core_apply): looked at, written, and refused.
  1 a look writes nothing and answers the digest its write is sent with; the write leaves the records, and sent again it changes nothing
  2 a brain that moved since the look, more than was named, and a release that cannot go in are each a 409 with the reason and the answer
  3 a tool that could never run and a mapping the worker's checker refuses are refused here as in a batch, in a look too, and nothing is left
  4 a request id is answered again from its receipt; whoever is no operator is refused
  5 beside another request, or another write of the same package, a look and a write are told so at once
Run: core/tests/run-as-ci.sh core/tests/api/records/test_releases_written.py"""

import json
import os
import sys
import time

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)
sys.path.insert(0, os.path.join(BRAIN, "core", "tests"))

import psycopg
from psycopg_pool import ConnectionPool

from lib import *
from core.api.records import keys
from core.api.records import releases
from core.api.request import errors
from core.api.request import postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = Checks(); DB = "api_releases"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9981, json.dumps({"kind": "Person", "name": "operator"})); P = w.person(9982, json.dumps({"kind": "Person", "name": "p"}))
w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0}); keys.OPERATOR = OP

TOOL = {"kind": "Tool", "name": "read_note", "description": "Reads a note.", "input_schema": {"type": "object", "properties": {}},
        "calls": [{"op": "whoami"}]}


def release(version, *records, package="Notes"):
    setup = {"key": "setup:%s:%s" % (package, version), "body": {"kind": "Setup", "name": package, "version": int(version.split(".")[1]), "shape": "Setup/1"}, "links": [], "grants": []}
    return {"package": package, "scope": "all", "version": version, "records": [setup] + [
        {"key": key, "body": body, "links": [{"kind": "in", "dst_key": setup["key"]}], "grants": []} for key, body in records]}


def ask(me, list_, dry=False, rid=None, **how):
    """the answer, or (status, reason, message, the answer it refuses)"""
    try: return releases.apply(me, dict(how, releases=list_), rid, dry)
    except errors.Fail as f: return f.status, f.extra.get("reason"), f.msg, f.extra.get("answer")


def stands(): return w.one("SELECT (SELECT max(id) FROM fact)::text || ' ' || (SELECT count(*) FROM link) || ' ' || (SELECT sum(rev) FROM node)")
def body(key): return w.one("SELECT body FROM node WHERE id = core_apply_id(%s, NULL, %s)", (OP, key))
def refused(answer, status, reason): return isinstance(answer, tuple) and answer[:2] == (status, reason)


# ---- 1 looked at, written, sent again
one = [release("1.1.0", ("note:a", {"kind": "Note", "text": "a"}), ("tool:read_note", TOOL))]
before = stands(); look = ask(OP, one, dry=True)
C.add("1 a look answers every part, and writes nothing", isinstance(look, dict) and look.get("dry_run") is True and len(look["changes"]) == 3 and stands() == before, look)
put = ask(OP, one, digest=look["digest"])
C.add("1 its write answers the same, and the records are there", put == {k: v for k, v in look.items() if k != "dry_run"} and json.loads(body("note:a"))["text"] == "a", put)
before = stands(); again = ask(OP, one, dry=True); wrote = ask(OP, one, digest=again["digest"])
C.add("1 sent again it changes nothing", again["changes"] == [] and isinstance(wrote, dict) and stands() == before, (again, wrote))

# ---- 2 what is refused
two = [release("1.2.0", ("note:a", {"kind": "Note", "text": "b"}), ("tool:read_note", TOOL))]
before = stands(); got = ask(OP, two, digest="0" * 64)
C.add("2 a digest that is not this answer's is 409 changed_since, with the answer", refused(got, 409, "changed_since") and len(got[3]["digest"]) == 64 and stands() == before, got)
got = ask(OP, [release("1.2.0", ("note:a", {"kind": "Note", "text": "b"}))], only=["new", "changed"])
C.add("2 more than was named is 409 not_only_these", refused(got, 409, "not_only_these") and stands() == before, got)
needs = [dict(two[0], uses={"Base": "1.0.0"})]
got = ask(OP, needs, only=["new", "changed"]); look = ask(OP, needs, dry=True)
C.add("2 one that cannot go in is 409 in_the_way", refused(got, 409, "in_the_way") and got[3]["in_the_way"][0]["what"] == "needs" and stands() == before, got)
C.add("2 ...and a look says why", isinstance(look, dict) and look["in_the_way"] == got[3]["in_the_way"] and stands() == before, look)

# ---- 3 the checks of every other write
bad = [release("1.2.0", ("note:a", {"kind": "Note", "text": "b"}), ("tool:read_note", dict(TOOL, calls=[{"op": "whoami"}, {"op": "end", "id": {"$in": "id"}}])))]
for how in ({"dry": True}, {"only": ["new", "changed"]}):
    got = ask(OP, bad, **how); C.add("3 a tool that could never run is refused: %s" % list(how)[0], refused(got, 400, "refused") and "never run" in got[2] and stands() == before, got)
bad = [release("1.2.0", ("note:a", {"kind": "Note", "text": "b"}), ("tool:read_note", TOOL), ("mapping:m", {"kind": "Mapping", "name": "m"}))]
got = ask(OP, bad, only=["new", "changed"])
C.add("3 a mapping the worker's checker refuses is refused by its name", refused(got, 409, "refused") and "the worker's checker refuses the body of m:" in got[2] and stands() == before, got)

# ---- 4 sent twice, and by whom
got = ask(OP, two, only=["new", "changed"], rid="release-1-2-0"); now = stands(); again = ask(OP, two, only=["new", "changed"], rid="release-1-2-0")
C.add("4 a request id sent again is answered from its receipt", isinstance(got, dict) and again == dict(got, replayed=True) and stands() == now and json.loads(body("note:a"))["text"] == "b", (got, again))
got = ask(OP, one, only=["new", "changed"], rid="release-1-2-0")
C.add("4 ...and with another request it is refused", refused(got, 409, "request_reused") and stands() == now, got)
for how in ({"dry": True}, {"only": ["new"]}):
    got = ask(P, [release("1.3.0")], **how); C.add("4 whoever is no operator is refused: %s" % list(how)[0], refused(got, 403, "not_allowed") and stands() == now, got)

# ---- 5 one at a time, and the second is told at once
def beside(lock):
    """what a look and a write are told while another session holds this lock, the longer of the two in seconds, and whether nothing changed"""
    with psycopg.connect(dsn(DB, "core_app", APP_PW)) as other:
        other.execute("SELECT pg_advisory_xact_lock(20261217, hashtext(%s))", (lock,))
        before, took, said = stands(), [], []
        for how in ({"dry": True}, {"only": ["new", "changed"]}):
            start = time.monotonic(); said.append(ask(OP, [release("1.3.0", ("note:a", {"kind": "Note", "text": "beside"}))], **how)); took.append(time.monotonic() - start)
        return said, max(took), stands() == before


for lock in ("apply", "apply:Notes"):
    said, took, same = beside(lock)
    C.add("5 beside another one (%s) a look and a write are 503 at once, and write nothing" % lock, all(refused(s, 503, "another_runs") for s in said) and took < 2 and same, (said, took))
said, took, same = beside("apply:Another")
C.add("5 a write of another package's own holds up neither", isinstance(said[0], dict), said)
C.add("5 when it is done the next one goes in", isinstance(ask(OP, two, dry=True), dict))

postgres.pool.close()
finish("api_releases", C, "a release is looked at and put in force through the API's one call")
