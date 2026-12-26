"""packages/setup_conformance.py · what a fresh database can prove about installing and running a package.
packages/install_landing.py already proves that only an install lands on "all"; shared/deploy/proofs/test/worker_test.py proves
the automations end to end with brain-api and the worker thread. This file proves them against the real schema in-process, in
seconds, so a regression shows without the image:
  1  only a live Setup's automations run: the worker's listing reads the Setups landed on "all" and not ended; an Automation whose
     run_as no live Setup holds is unfit ("not installed"); ending the Setup takes it back; an Automation filed `in` a live Setup is
     loaded without being in worker:automations; the worker never ends an automation itself
  2  a refused install writes nothing: an install batch refused at its last op leaves zero new nodes, links and landings
  3  a failed install says why: a malformed install op is answered 400 with a reason, never a 5xx
  4  an unlanded kind is refused outside an install, checked only where the database has the function core_install_begin;
     elsewhere it is reported as not checked
write() runs in-process over a pool of one core_app connection, as install_landing.py does."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
from core.api.records import keys
from core.api.records import limits
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import worker
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
from psycopg_pool import ConnectionPool
from lib import *
J = json.dumps

DB = "core_held_conformance"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=1, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())   # the golden Limits record
assert loading.LIMS, "the golden Limits record is invalid"
r_ = batch.write(OP, [{"op": "node", "key": "operator:limits", "as": "l", "body": limits_record()},
                  {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])   # read as "all" (limits.read: pub_node)
assert isinstance(r_, list), r_                                   # reads refuse 503 without it (the limits are the operator's record)
LAND = {"op": "link", "src": ALL, "dst": "s", "kind": 110}

def run(who, ops, agent=None, **kw):
    context.AGENT.v = agent
    try: return batch.write(who, ops, **kw)
    except errors.Fail as e: return "%s %s" % (e.status, e.msg)
    finally: context.AGENT.v = None
def ident(n):
    """an automation identity as pkg makes one: a node the operator writes at its own key (a Setup may hold it; a sign-in identity it may not)"""
    r = run(OP, [{"op": "node", "key": "automation-identity:held-%d" % n, "body": {"kind": "Identity", "name": "automation identity %d" % n}}])
    assert isinstance(r, list), r
    return r[0]["id"]
def install(name, holds, extra=()):
    """a member's install batch: a Setup holding `holds`, landed on "all", plus extra ops (they may name the Setup as "s")"""
    r = run(OP, [{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1", "holds": holds}}]
            + list(extra) + [LAND])
    assert isinstance(r, list), (name, r)
    return r[1]["id"]
def auto(name, run_as):
    return {"kind": "Automation", "name": name, "run_as": run_as, "scope": OP, "trigger": {"on": "create", "kind": "HeldK"},
            "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "held"}}]}

# ---- 1: only a live Setup's automations run ------------------------------------------------------------------------------------
wk = worker.Worker(OP, tick=1.0)
HELD, LOOSE = ident(9910), ident(9911)
su_id = install("held held", [HELD])
live = wk.listing()
C.add("1 the worker's listing reads the Setup landed on \"all\" and its holds", su_id in live and HELD in loading.HELD[0] and LOOSE not in loading.HELD[0], (live, loading.HELD[0]))
held_n = {"id": "x-held", "by": OP, "rev": 1, "body": J(auto("held", HELD))}
loose_n = {"id": "x-loose", "by": OP, "rev": 1, "body": J(auto("loose", LOOSE))}
C.add("1 an Automation whose run_as a live Setup holds is not refused as uninstalled", loading.unfit(held_n) != loading.UNINSTALLED, loading.unfit(held_n))
C.add("1 an Automation whose run_as no live Setup holds is refused \"not installed\"", loading.unfit(loose_n) == loading.UNINSTALLED, loading.unfit(loose_n))
C.add("1 ...and its reason word is \"not installed\", first of the worker's reasons", outcomes.reason_word(loading.UNINSTALLED, "refused") == "not installed")

r = run(OP, [{"op": "end", "id": su_id}])
wk.listing()
C.add("1 ending the Setup takes its holds back: the Automation it held is now \"not installed\"", isinstance(r, list) and HELD not in loading.HELD[0]
      and loading.unfit(held_n) == loading.UNINSTALLED, (r, loading.HELD[0]))

PK = ident(9912)
pk_setup = install("held package", [PK], [{"op": "node", "as": "a", "body": auto("packaged", PK)}, {"op": "link", "src": "a", "dst": "s", "kind": "in"}])
pk_auto = w.one("SELECT l.src::text FROM link l WHERE l.dst = %s AND l.kind = 5", (pk_setup,))
wk.load()
C.add("1 an Automation filed only `in` its live Setup (not in worker:automations) is loaded", pk_auto in wk.autos, (pk_auto, sorted(wk.autos), wk.over.get(pk_auto)))
C.add("1 ...and nothing in worker:automations was needed for it", pk_auto not in [r_[0] for r_ in
      su.execute("SELECT src::text FROM link WHERE dst = %s AND kind = 5", (wk.coll,)).fetchall()])
run(OP, [{"op": "end", "id": pk_setup}]); wk.load()
C.add("1 ending that Setup unloads its Automation", pk_auto not in wk.autos, sorted(wk.autos))
C.add("1 the worker never ends an automation itself: the packaged one is not ended", not w.one("SELECT count(*) FROM node_end WHERE node = %s", (pk_auto,)))

# ---- 2: a refused install writes nothing --------------------------------------------------------------------------------------
def counts(): return w.one("SELECT (SELECT count(*) FROM node) || '/' || (SELECT count(*) FROM link) || '/' || (SELECT count(*) FROM link WHERE src = %s AND kind = 110)", (ALL,))
before = counts()
r = run(OP, [{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "refused at the end", "version": 1, "shape": "Setup/1"}},
             {"op": "node", "as": "k", "body": {"kind": "Kind", "name": "P149Late", "shape": "Kind/2", "mode": "refuse", "fields": {"title": {}}}},
             {"op": "link", "src": "k", "dst": "s", "kind": "in"}, LAND, {"op": "link", "src": "s", "dst": "00000000-0000-0000-0000-0000000000ff", "kind": "in"}])
C.add("2 an install refused at its last op is refused", isinstance(r, str), r)
C.add("2 ...and leaves zero new nodes, links and landings", counts() == before, (before, counts()))

# ---- 3: a failed install says why ---------------------------------------------------------------------------------------------
for ops, what in (([{"op": "install", "as": "x"}], "an install op with fields"), ([{"op": "node", "body": {"kind": "Setup"}}, {"op": "install"}], "an install op not first"),
                  ([{"op": "install"}, {"op": "install"}], "two install ops")):
    r = run(OP, ops)
    C.add("3 %s is answered 400 with a reason" % what, isinstance(r, str) and r.startswith("400") and len(r) > 4, r)

# ---- 4: an unlanded kind is refused outside an install ----------------------------------------------------------------------
if w.one("SELECT to_regprocedure('public.core_install_begin()') IS NOT NULL"):
    r = run(OP, [{"op": "node", "body": {"kind": "P149Unlanded", "title": "x"}}])
    C.add("4 a write of an unlanded kind outside an install is refused", isinstance(r, str) and r[:3] in ("403", "409", "400"), r)
else:
    C.add("4 NOT CHECKED: this database has no function core_install_begin, so an unlanded kind is not tried", True,
          "reported, not a failure")

finish("setup_conformance", C, "only a live Setup's automations run; a refused install writes nothing and says why",
       {"live_setups": len(wk.listing())}, "worker listing and load in-process; brain-api write() over a pool of one core_app connection")
