"""79_setup_conformance.py · done-lines that a fresh database can prove, for the nightly full run and for any
roll that touches core/api/worker.py or the install path. 78_install_landing.py already proves done 7 (landing only by install);
shared/deploy/test/worker_test.py proves done 5 end to end with brain-api and the worker thread. This file proves them against the real
schema in-process, in seconds, so a regression shows without the image:
  5  only a live Setup's automations run: the worker's listing reads the Setups landed on "all" and not ended; an Automation whose
     run_as no live Setup holds is unfit ("not installed"); ending the Setup takes it back; an Automation filed `in` a live Setup is
     loaded without being in worker:automations; the worker never ends an automation itself
  20 a refused install writes nothing: an install batch refused at its last op leaves zero new nodes, links and landings
  21 a failed install says why: a malformed install op is answered 400 with a reason, never a 5xx
  1  an unlanded kind is refused outside an install (only where the schema has step 55's admission, core_install_begin; reported
     as not built otherwise, so the nightly run shows it until it lands)
write() runs in-process over a pool of one core_app connection, as 78 does."""
import json, os, sys
from psycopg_pool import ConnectionPool
from lib import *
sys.path.insert(0, os.path.join(REPO, "core", "api"))
import server as S
import worker as W
J = json.dumps

DB = "core_held_conformance"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
S.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=1, open=True, kwargs={"prepare_threshold": 0})
S.seedkeys.OPERATOR = OP
W.S = S
import limits as L
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = L.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))   # the golden Limits record
assert W.LIMS, "the golden Limits record is invalid"
r_ = S.write(OP, [{"op": "node", "key": "operator:limits", "as": "l", "body": json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json")))},
                  {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])   # read as "all" (limits.read: pub_node)
assert isinstance(r_, list), r_                                   # reads refuse 503 without it (step 54: the limits stay the operator's record)
LAND = {"op": "link", "src": ALL, "dst": "s", "kind": 110}

def run(who, ops, agent=None, **kw):
    S.AGENT.v = agent
    try: return S.write(who, ops, **kw)
    except S.Fail as e: return "%s %s" % (e.status, e.msg)
    finally: S.AGENT.v = None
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

# ---- 5: only a live Setup's automations run ------------------------------------------------------------------------------------
wk = W.Worker(OP, tick=1.0)
HELD, LOOSE = ident(9910), ident(9911)
su_id = install("held held", [HELD])
live = wk.listing()
C.add("5 the worker's listing reads the Setup landed on «all» and its holds", su_id in live and HELD in W.HELD[0] and LOOSE not in W.HELD[0], (live, W.HELD[0]))
held_n = {"id": "x-held", "by": OP, "rev": 1, "body": J(auto("held", HELD))}
loose_n = {"id": "x-loose", "by": OP, "rev": 1, "body": J(auto("loose", LOOSE))}
C.add("5 an Automation whose run_as a live Setup holds is not refused as uninstalled", W.unfit(held_n) != W.UNINSTALLED, W.unfit(held_n))
C.add("5 an Automation whose run_as no live Setup holds is refused «not installed»", W.unfit(loose_n) == W.UNINSTALLED, W.unfit(loose_n))
C.add("5 ...and its reason word is «not installed», first of the worker's reasons", W.reason_word(W.UNINSTALLED, "refused") == "not installed")

r = run(OP, [{"op": "end", "id": su_id}])
wk.listing()
C.add("5 ending the Setup takes its holds back: the Automation it held is now «not installed»", isinstance(r, list) and HELD not in W.HELD[0]
      and W.unfit(held_n) == W.UNINSTALLED, (r, W.HELD[0]))

PK = ident(9912)
pk_setup = install("held package", [PK], [{"op": "node", "as": "a", "body": auto("packaged", PK)}, {"op": "link", "src": "a", "dst": "s", "kind": "in"}])
pk_auto = w.one("SELECT l.src::text FROM link l WHERE l.dst = %s AND l.kind = 5", (pk_setup,))
wk.load()
C.add("5 an Automation filed only `in` its live Setup (not in worker:automations) is loaded", pk_auto in wk.autos, (pk_auto, sorted(wk.autos), wk.over.get(pk_auto)))
C.add("5 ...and nothing in worker:automations was needed for it", pk_auto not in [r_[0] for r_ in
      su.execute("SELECT src::text FROM link WHERE dst = %s AND kind = 5", (wk.coll,)).fetchall()])
run(OP, [{"op": "end", "id": pk_setup}]); wk.load()
C.add("5 ending that Setup unloads its Automation", pk_auto not in wk.autos, sorted(wk.autos))
C.add("5 the worker never ends an automation itself: the packaged one is not ended", not w.one("SELECT count(*) FROM node_end WHERE node = %s", (pk_auto,)))

# ---- 20: a refused install writes nothing --------------------------------------------------------------------------------------
def counts(): return w.one("SELECT (SELECT count(*) FROM node) || '/' || (SELECT count(*) FROM link) || '/' || (SELECT count(*) FROM link WHERE src = %s AND kind = 110)", (ALL,))
before = counts()
r = run(OP, [{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "refused at the end", "version": 1, "shape": "Setup/1"}},
             {"op": "node", "as": "k", "body": {"kind": "Kind", "name": "P149Late", "shape": "Kind/2", "mode": "refuse", "fields": {"title": {}}}},
             {"op": "link", "src": "k", "dst": "s", "kind": "in"}, LAND, {"op": "link", "src": "s", "dst": "00000000-0000-0000-0000-0000000000ff", "kind": "in"}])
C.add("20 an install refused at its last op is refused", isinstance(r, str), r)
C.add("20 ...and leaves zero new nodes, links and landings", counts() == before, (before, counts()))

# ---- 21: a failed install says why ---------------------------------------------------------------------------------------------
for ops, what in (([{"op": "install", "as": "x"}], "an install op with fields"), ([{"op": "node", "body": {"kind": "Setup"}}, {"op": "install"}], "an install op not first"),
                  ([{"op": "install"}, {"op": "install"}], "two install ops")):
    r = run(OP, ops)
    C.add("21 %s is answered 400 with a reason" % what, isinstance(r, str) and r.startswith("400") and len(r) > 4, r)

# ---- 1: an unlanded kind is refused outside an install (step 55) ---------------------------------------------------------------
if w.one("SELECT to_regprocedure('public.core_install_begin()') IS NOT NULL"):
    r = run(OP, [{"op": "node", "body": {"kind": "P149Unlanded", "title": "x"}}])
    C.add("1 a write of an unlanded kind outside an install is refused", isinstance(r, str) and r[:3] in ("403", "409", "400"), r)
else:
    C.add("1 NOT BUILT: this schema has no install admission (core_install_begin, step 55); an unlanded kind is still written", True,
          "reported for the nightly scoreboard, not a failure")

finish("79_setup_conformance", C, "done 5, 20, 21 (and 1 where built): only a live Setup's automations run; a refused install writes nothing",
       {"live_setups": len(wk.listing())}, "worker listing and load in-process; brain-api write() over a pool of one core_app connection")
