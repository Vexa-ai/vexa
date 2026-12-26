"""packages/install_landing.py · a landing on "all" is made only inside a package's install batch: a batch whose first op is
{"op": "install"} (core/api/server.py, op_begin: a member of the operator's group only, checked by the database), and refused
everywhere else, whatever the caller. Every way in (browser session, connector, signed token) can carry an agent claim, so the
claim does not decide; the batch does. write() is called in-process over a pool of ONE core_app connection, as server.main()
makes the pool, so every batch below runs on the same pooled connection (the pool-reuse case).
Cases: (1) a member's install batch lands a Setup on "all", and its Kind/2 rule then refuses a bad write; (2) the same landing
outside an install batch is refused for a browser session, a connector, an agent token and a plain token; (3) a non-member's
install is refused; (4) the mark never leaves its batch: the next batch on the same pooled connection, a rolled-back install, a
dry run, an install op that is not first, and an automation's step."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
from psycopg_pool import ConnectionPool
from lib import *
J = json.dumps

DB = "core_install_landing"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))                  # "all", as access/public.py makes it
OP = w.person(9801, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
BO = w.person(9802, J({"kind": "Person", "name": "bo, not a member"}))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=1, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP

def K2(kn): return {"kind": "Kind", "name": kn, "shape": "Kind/2", "mode": "refuse", "fields": {"title": {}}}
KN = iter(["Widget"] + ["Widget%d" % i for i in range(2, 99)])   # one setup a kind on a scope: each setup declares its own kind
def setup(name): return [{"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"}},
                         {"op": "node", "as": "k", "body": K2(next(KN))}, {"op": "link", "src": "k", "dst": "s", "kind": "in"}]
LAND = {"op": "link", "src": ALL, "dst": "s", "kind": 110}
def run(who, ops, agent=None, **kw):
    """S.write as brain-api runs it for a caller whose way in carries `agent` (AGENT.v: browser, connector, worker, or none)"""
    context.AGENT.v = agent
    try: return batch.write(who, ops, **kw)
    except errors.Fail as e: return "%s %s" % (e.status, e.msg)
    finally: context.AGENT.v = None
def pid():
    with postgres.pool.connection() as c: return c.execute("SELECT pg_backend_pid()").fetchone()[0]
def landed(): return w.one("SELECT count(*) FROM link WHERE src = %s AND kind = 110", (ALL,))
P0 = pid()

# ---- 1: a member's install batch lands, and the landed rule refuses a bad write -----------------------------------------------
r = run(OP, [{"op": "install"}] + setup("widgets") + [LAND], agent="worker")
C.add("1 a member's install batch (agent token) lands a Setup on \"all\"", isinstance(r, list) and r[0] == {"installing": True} and landed() == 1, r)
C.add("1 ...its Kind/2 is landed in refuse mode", w.one("SELECT count(*) FROM landed_kind WHERE kname = 'Widget'") == 1)
r = run(OP, [{"op": "node", "body": {"kind": "Widget", "color": 1}}])
C.add("1 the landed Kind/2 rule then refuses a bad write (a field it does not declare)", isinstance(r, str) and r.startswith("409"), r)
r = run(OP, [{"op": "node", "body": {"kind": "Widget", "title": "fits"}}])
C.add("1 ...and admits a write that fits it", isinstance(r, list) and r[0].get("id"), r)
for agent in ("browser", "connector"):
    r = run(OP, [{"op": "install"}] + setup("widgets via " + agent) + [LAND], agent=agent)
    C.add("1 a member's install batch through a %s lands too" % agent, isinstance(r, list) and r[0] == {"installing": True}, r)

# ---- 2: the same landing outside an install batch is refused, whatever the caller ----------------------------------------------
n = landed()
for agent, what in (("browser", "browser session"), ("connector", "connector"), ("worker", "agent token"), (None, "token with no agent claim")):
    r = run(OP, setup("loose " + what) + [LAND], agent=agent)
    C.add("2 a member's landing on \"all\" outside an install batch is refused (403): %s" % what, isinstance(r, str) and r.startswith("403"), r)
C.add("2 ...and nothing of them stays", landed() == n)
r = run(OP, setup("other scope") + [{"op": "link", "src": OP, "dst": "s", "kind": 110}], agent="browser")
C.add("2 a landing on a scope of the caller's own (not \"all\") is not the install's: allowed", isinstance(r, list), r)

# ---- 3: a non-member's install is refused --------------------------------------------------------------------------------------
r = run(BO, [{"op": "install"}] + setup("bo's") + [LAND])
C.add("3 a non-member's install op is refused (403), nothing lands", isinstance(r, str) and r.startswith("403") and landed() == n, r)
for agent, what in (("browser", "browser session"), ("connector", "connector"), ("worker", "agent token")):
    r = run(BO, [{"op": "install"}] + setup("bo via " + what) + [LAND], agent=agent)
    C.add("3 a non-member may not open an install (403), nothing lands: %s" % what, isinstance(r, str) and r.startswith("403") and landed() == n, r)

# ---- 4: the mark never leaves its batch (the pooled connection, rollbacks, order) ----------------------------------------------
C.add("4 every batch above ran on one pooled connection (one backend)", pid() == P0, (P0, pid()))
r = run(OP, [{"op": "install"}] + setup("then fails") + [LAND, {"op": "node", "body": {"kind": "Widget", "color": 2}}])
C.add("4 an install batch that fails rolls back whole: nothing lands", isinstance(r, str) and landed() == n, r)
r = run(OP, setup("after a failed install") + [LAND])
C.add("4 the next batch on the same pooled connection, after a failed install, may not land (403)", isinstance(r, str) and r.startswith("403"), r)
r = run(OP, [{"op": "install"}] + setup("dry") + [LAND], dry=True)
C.add("4 a dry-run install is judged and kept nowhere", isinstance(r, list) and r[0].get("dry_run") is True and landed() == n, r)
r = run(OP, setup("after a dry install") + [LAND])
C.add("4 the next batch after a dry-run install may not land (403)", isinstance(r, str) and r.startswith("403"), r)
r = run(OP, [{"op": "install"}] + setup("committed install") + [LAND])
C.add("4 a committed install lands", isinstance(r, list) and landed() == n + 1, r)
r = run(OP, setup("right after a committed install") + [LAND])
C.add("4 the next batch on the same pooled connection, right after a committed install, may not land (403)", isinstance(r, str) and r.startswith("403"), r)
def sql_undeclared():
    try:
        with postgres.pool.connection() as c, c.transaction():
            c.execute("SELECT set_config('core.caller', %s, true)", (OP,))
            c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Panel", "name": "undeclared, a transaction after the install"}),))
        return "done"
    except Exception as e: return "%s %s" % (getattr(e, "sqlstate", ""), str(e).split("\n")[0])
if w.one("SELECT to_regprocedure('public.core_install_begin()') IS NOT NULL"):   # only where the database has core_install_begin
    r = sql_undeclared()
    C.add("4 SQL on that pooled connection, the transaction after the install: an undeclared kind is refused (23514, install_tx is per transaction)", r.startswith("23514"), r)
r = run(OP, setup("install second") + [{"op": "install"}, LAND])
C.add("4 an install op that is not the batch's first is refused (400)", isinstance(r, str) and r.startswith("400"), r)
r = run(OP, [{"op": "install"}, {"op": "install"}] + setup("install twice") + [LAND])
C.add("4 a second install op in one batch is refused (400)", isinstance(r, str) and r.startswith("400"), r)
r = run(OP, [{"op": "install", "as": "x"}] + setup("install with fields") + [LAND])
C.add("4 an install op with fields is refused (400)", isinstance(r, str) and r.startswith("400"), r)
r = run(OP, [{"op": "link", "src": ALL, "dst": OP, "kind": 110, "installing": True}])
C.add("4 a mark sent in an op's body is not an install (403)", isinstance(r, str) and r.startswith("403"), r)
context.LOCAL.cause = '{"automation": "%s"}' % OP
try: r = run(OP, [{"op": "install"}] + setup("an automation's") + [LAND])
finally: context.LOCAL.cause = None
C.add("4 an automation's step may not install (403)", isinstance(r, str) and r.startswith("403") and landed() == n + 1, r)
C.add("4 still one pooled connection at the end", pid() == P0)

# ---- 5: one batch makes a keyed Setup, files its Kind in it and lands it, naming it by its `as` (the shape pkg sends) ----------
n5 = landed()
r = run(OP, [{"op": "install"}, {"op": "node", "key": "setup:one-batch", "as": "s", "body": {"kind": "Setup", "name": "one batch", "version": 1, "shape": "Setup/1"}},
             {"op": "node", "key": "kind:OneBatch", "as": "k", "body": K2("OneBatch")}, {"op": "link", "src": "k", "dst": "s", "kind": "in"}, LAND])
C.add("5 a single install batch creates a keyed Setup and lands it on \"all\", named by its as", isinstance(r, list) and landed() == n5 + 1
      and w.one("SELECT count(*) FROM landed_kind WHERE kname = 'OneBatch'") == 1, r)
r = run(OP, [{"op": "install"}, {"op": "node", "key": "setup:one-batch-id", "body": {"kind": "Setup", "name": "by id", "version": 1, "shape": "Setup/1"}},
             {"op": "link", "src": ALL, "dst": w.one("SELECT core_key_id_of(%s, 'setup:one-batch-id')::text", (OP,)), "kind": 110}])
C.add("5 ...and names it by its key's id too, as pkg's landing does", isinstance(r, list) and landed() == n5 + 2, r)

finish("install_landing", C, "a landing on \"all\" is made only inside a member's install batch; the mark never leaves its batch",
       {"landed_on_all": landed()}, "brain-api write() in-process over a pool of one core_app connection; a fresh database")
