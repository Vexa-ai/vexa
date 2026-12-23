"""Schema step 71 (core/sql/54-worker-id.sql, core_worker_record): the worker's run facts on an Automation filed only `in` a live
Setup. Such an automation runs (worker.py setups()/live_ids() load it) but the worker's change right comes from worker:automations
alone, so its run fact was refused and Worker.last_run filed it on the item. Now the worker may write its records on a node that is
an Automation filed `in` a Setup landed on "all" and not ended, and nowhere else it may not change: not on an Automation filed in no
Setup, in a Setup that never landed, or in an ended Setup, nor on a non-Automation node filed in a live Setup. Facts only: the
worker gets no change right on the node. Every worker record goes this way (run, cursor, the resume cursor): § 4 is a two-page
read's cursors kept on the automation and read back as the next page's start (kept_cursor). § 5: a person's source-worker fact\nthrough the API answers alike on a hidden node and on an id that names nothing. The operator branch (no worker identity) is unchanged: the operator is still refused once
the worker exists. Acts go through brain-api's own write (server.write) and worker.record, as core_app with core.caller set."""
import json, os, sys
import psycopg
from psycopg_pool import ConnectionPool
from lib import *
sys.path.insert(0, os.path.join(REPO, "core", "api"))
import server as S
import worker as W

C = Checks(); J = json.dumps
DB = "core_setup_runs"
su, app = fresh_db(DB); w = World(DB, su, app)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9951, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
S.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0})
S.seedkeys.OPERATOR = OP; W.S = S
import limits as L
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
LJ = json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json")))   # the golden Limits record (as 79_setup_conformance)
W.LIMS, W.CEILS, _ = L.check(LJ)
S.write(OP, [{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
C.add("0 the worker's identity is made (core_worker_ensure)", w.run(None, "SELECT core_worker_ensure()")[0][0] is True)
WK = str(w.one("SELECT id FROM core_worker_id"))

def write(ops):
    try: return S.write(OP, ops)
    except S.Fail as e: return "%s %s" % (e.status, e.msg)
def auto(name): return {"kind": "Automation", "name": name, "run_as": OP, "scope": OP, "trigger": {"every": 3600}, "steps": []}
def setup(name, land):
    """a Setup holding one Automation and one Note, filed `in` it; landed on "all" when land"""
    r = write([{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"}},
               {"op": "node", "as": "a", "body": auto(name)}, {"op": "link", "src": "a", "dst": "s", "kind": "in"},
               {"op": "node", "as": "n", "body": {"kind": "Note", "name": name}}, {"op": "link", "src": "n", "dst": "s", "kind": "in"}]
              + ([{"op": "link", "src": ALL, "dst": "s", "kind": 110}] if land else []))
    assert not isinstance(r, str), r
    return r[1]["id"], r[2]["id"], r[4]["id"]
def rec(node, body=None):
    """worker.record as the worker (the path Worker.last_run takes): 'done' or the refusal's status"""
    try: W.record(WK, node, body or {"kind": "run", "state": "done", "ok": True}, None); return "done"
    except S.Fail as e: return str(e.status)          # 404 where the worker may not see the node, else 403
def runs(node): return w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'worker' AND body->>'kind' = 'run' AND by = %s", (node, WK))
def may_change(node): return w.run(WK, "SELECT core_may_change(%s)", (node,))[0][0]

LS, LA, LN = setup("live", True)
C.add("1 a live Setup: landed on «all», not ended (worker.py live_ids reads it)", LS in W.live_ids(OP), sorted(W.live_ids(OP)))
C.add("1 the worker may not change the Automation (no right from worker:automations)", may_change(LA) is False)
C.add("1 the Setup-only Automation's run fact lands on the Automation, written by the worker",
      rec(LA) == "done" and runs(LA) == 1, (runs(LA),))
C.add("1 and the worker still may not change it (facts only, no right given)", may_change(LA) is False)
C.add("1 a Note filed in the same live Setup: refused (an Automation only)", rec(LN) in ("403", "404") and runs(LN) == 0)


# a paged read by the Setup-only automation (worker.py request(): mark() after each piece, kept() with next.resume; kept_cursor reads
# the resume cursor back as the operator at the next slot). Two pages: page 1's cursors land on the automation, page 2 goes on from them
import types
MID, FOR = "m1", LN                                              # a mapping id and the for_each node the resume cursor is kept for
ITEM = "00000000-0000-4000-8000-000000000095"
def page(n, value):
    return (rec(LA, {"kind": "cursor", "mapping": MID, "request_id": "r%d" % n, "value": value, "item": ITEM}),
            rec(LA, {"kind": W.resume_kind(FOR, MID), "mapping": MID, "request_id": "r%d" % n, "value": value, "item": ITEM, "node": FOR}))
kept = lambda: W.Worker.kept_cursor(types.SimpleNamespace(op=OP), LA, MID, FOR)
C.add("4 before any page, no cursor is kept (page 1 starts at the first piece)", kept() is None)
C.add("4 page 1: its cursor fact and its resume cursor land on the Setup-only Automation", page(1, 50) == ("done", "done"))
k1 = kept()
C.add("4 the next slot reads page 1's resume cursor back (kept_cursor): value 50, written by the worker",
      k1 is not None and k1["body"]["value"] == 50 and k1["body"]["request_id"] == "r1", k1)
C.add("4 page 2 goes on from it: its cursors land too", page(2, k1["body"]["value"] + 50 if k1 else None) == ("done", "done"))
k2 = kept()
C.add("4 the read-back is now page 2's cursor (value 100)", k2 is not None and k2["body"]["value"] == 100 and k2["body"]["request_id"] == "r2", k2)
C.add("4 two cursor facts of kind cursor on the Automation, both by the worker",
      w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'worker' AND body->>'kind' = 'cursor' AND by = %s", (LA, WK)) == 2)

US, UA, _ = setup("unlanded", False)
C.add("2 an Automation filed in a Setup that never landed: refused", rec(UA) in ("403", "404") and runs(UA) == 0)

ES, EA, _ = setup("ended", True)
C.add("2 before its Setup ends, its run fact lands", rec(EA) == "done" and runs(EA) == 1)
C.add("2 the Setup ends", not isinstance(write([{"op": "end", "id": ES, "reason": "owner"}]), str))
C.add("2 an Automation filed in an ended Setup: refused, nothing more written", rec(EA) in ("403", "404") and runs(EA) == 1)
C.add("2 a cursor fact there: refused too", rec(EA, {"kind": "cursor", "mapping": "m1", "value": 1}) in ("403", "404"))

LONE = write([{"op": "node", "body": auto("lone")}])[0]["id"]
C.add("2 an Automation filed in no Setup: refused", rec(LONE) in ("403", "404") and runs(LONE) == 0)
C.add("2 a cursor fact there: refused too", rec(LONE, {"kind": "cursor", "mapping": "m1", "value": 1}) in ("403", "404")
      and w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'worker'", (LONE,)) == 0)

def code(caller, sql, p=None):
    try: w.run(caller, sql, p); return "done"
    except psycopg.Error as e: return e.sqlstate
C.add("3 the operator calling core_worker_record on the live Setup's Automation: refused 42501 (operator branch unchanged)",
      code(OP, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (LA,)) == "42501")
C.add("3 another source on the Automation as the worker: refused (no right on the node)",
      code(WK, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (LA, J({"kind": "x"}))) == "42501")
# ---- 5: no existence oracle: an ordinary person sending a source-worker fact through the API (op_fact) on a node it may not see
# and on an id that names nothing gets the same answer (status, message and shape), so the answer tells nothing about existence
import uuid
PERSON = w.person(9952, J({"kind": "Person", "name": "someone"}))
def as_person(node):
    try: S.write(PERSON, [{"op": "fact", "node": node, "body": {"kind": "run"}, "source": "worker"}]); return None
    except S.Fail as e: return (e.status, e.msg, sorted(k for k in e.extra if k != "id"), e.extra.get("reason"))
HID, NONE = as_person(LA), as_person(str(uuid.uuid4()))
C.add("5 the person may not see the live Setup's Automation", w.run(PERSON, "SELECT core_may_see(%s)", (LA,))[0][0] is False)
C.add("5 a source-worker fact by a person on an existing node it may not see: refused", HID is not None and HID[0] in (403, 404), HID)
C.add("5 the same on an id that names nothing: the same status, message, fields and reason (no existence oracle)", HID == NONE, (HID, NONE))
C.add("5 no source-worker fact was written by the person", w.one("SELECT count(*) FROM fact WHERE by = %s AND source = 'worker'", (PERSON,)) == 0)
S.pool.close(); S.pool = None; su.close(); app.close()
finish("95_setup_runs", C, "a Setup-only Automation's run fact lands on the Automation; elsewhere the worker is still refused", {}, "core/sql at step 71")
