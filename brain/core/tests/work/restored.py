"""A brain restored from a copy onto another server goes on from its worker's own place: nothing is skipped and nothing runs twice
(core/sql/reading/stream.sql: positions are data, copied with the facts). Run twice, by a script that copies the database between the two:
STAGE=copy on the first server, whose transaction numbers are high, and STAGE=restored on a fresh one, whose numbers start low.
  copy      an automation on the edit of a card; the card is edited three times and each edit runs once; the worker keeps its place;
            a fourth edit is made, and the copy is taken before the worker turns again
  restored  the worker starts from its kept place: the fourth edit runs once and none of the first three again, also as the server's
            numbers pass the copy's; an edit made on this server runs once"""
import contextlib, io, json, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
BRAIN = os.path.join(REPO)
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "stand")]
from psycopg_pool import ConnectionPool
from core.api.records import batch, keys, nodes
from core.api.limits import limits
from core.api.request import postgres
from core.api.runs import loading, worker
from core.tests.api import stand_in   # noqa: F401
from fixtures.limits import limits_record

C = Checks(); J = json.dumps; DB = "core_restored"; STAGE = os.environ.get("STAGE", "copy"); KEPT = os.path.join(os.environ.get("RESULTS", "/tmp"), "restored.json")
said = io.StringIO()
def pool(): postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=2, max_size=6, open=True, kwargs={"prepare_threshold": 0})
def process(op):
    x = worker.Worker(op); x.L = types.SimpleNamespace(up=False, alone=lambda: True); assert x.on(), "the worker is not on"; x.active = True; return x
def turn(x):
    with postgres.pool.connection() as cn: cn.execute("SELECT core_change_seq(10000)")   # the leader's sequencer: what changed gets its positions
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        for _ in range(4): x.changed = True; x.triggers()
        while (r := x.claim_one()): x.run_held(r[0], r[1])
def on_edit(w, write, op, box, name, says):
    """an automation that writes a fact of kind `says` on each card edited"""
    a = write([{"op": "install"}, {"op": "node", "as": "a", "body": {"kind": "Automation", "name": name}}])[-1]["id"]
    me = write([{"op": "node", "key": "automation-identity:" + a, "body": {"kind": "Identity", "automation": a}}])[0]["id"]; w.link(op, me, box, CHANGE)
    write([{"op": "install"}, {"op": "edit", "id": a, "rev": nodes.get_node(op, a)["rev"], "body": {"kind": "Automation", "name": name, "run_as": me, "scope": box,
           "trigger": {"on": "change", "kind": "Card"}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": says}}]}},
           {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1", "holds": [me]}},
           {"op": "link", "src": a, "dst": "s", "kind": "in"}, {"op": "link", "src": ALL, "dst": "s", "kind": 110}])
def climb(su, n):
    """this server's transaction numbers move on by n"""
    for _ in range(n): su.execute("SELECT pg_current_xact_id()")

if STAGE == "copy":
    su, app = fresh_db(DB); w = World(DB, su, app); su.autocommit = True
    climb(su, int(os.environ.get("CLIMB", "60000")))   # the copy's server has run a while: its numbers are high
    w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
    OP = w.person(9981, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
    pool(); keys.OPERATOR = OP; write = lambda ops: batch.write(OP, ops)
    LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
    write([{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
    w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
    for k in ("worker:queue", "worker:automations", "worker:stops"):
        w.link(OP, WK, write([{"op": "node", "key": k, "body": {"kind": "Collection", "name": k}}])[0]["id"], CHANGE)
    w.run(OP, "SELECT core_setting_set('worker_on', 'true')")
    BOX = write([{"op": "node", "body": {"kind": "Collection", "name": "cards"}}])[0]["id"]
    on_edit(w, write, OP, BOX, "edited", "seen")
    p = process(OP); turn(p)
    c = write([{"op": "node", "as": "c", "body": {"kind": "Card", "name": "v0"}}, {"op": "link", "src": "c", "dst": BOX, "kind": "in"}])[0]["id"]
    for i in range(1, 4): write([{"op": "edit", "id": c, "rev": nodes.get_node(OP, c)["rev"], "body": {"kind": "Card", "name": "v%d" % i}}]); turn(p)
    turn(p); n = w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'seen'", (c,))
    C.add("copy: each of three edits runs once", n == 3, (n, said.getvalue()[-600:]))
    p.keep_place(); write([{"op": "edit", "id": c, "rev": nodes.get_node(OP, c)["rev"], "body": {"kind": "Card", "name": "v4"}}])   # not run before the copy
    json.dump({"op": OP, "card": c, "box": BOX, "top": w.one("SELECT max(tx)::text FROM fact")}, open(KEPT, "w"))
    finish("restored_copy", C, "the copy is made on a server with high numbers", {"top_tx": w.one("SELECT max(tx)::text FROM fact")}, "invented cards")
else:
    k = json.load(open(KEPT)); su = connect(DB); su.autocommit = True; w = World(DB, su); OP = k["op"]; c = k["card"]
    pool(); keys.OPERATOR = OP; LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
    seen = lambda n, k="seen": w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = %s", (n, k))
    now0 = int(w.one("SELECT pg_current_xact_id()::text")); top = int(k["top"])
    C.add("restored: this server's numbers start below the copy's", now0 < top, (now0, top))
    p = process(OP); turn(p)
    on_edit(w, lambda ops: batch.write(OP, ops), OP, k["box"], "installed after the restore", "later"); turn(p)
    climb(su, top - now0 + 200)   # the numbers climb past every fact of the copy
    turn(p); turn(process(OP))
    C.add("restored: the edit the copy had not run runs once, and none of the three before it again", seen(c) == 4, (seen(c), said.getvalue()[-900:]))
    C.add("restored: an automation installed after the restore takes none of the copy's edits for news", seen(c, "later") == 0, seen(c, "later"))
    batch.write(OP, [{"op": "edit", "id": c, "rev": nodes.get_node(OP, c)["rev"], "body": {"kind": "Card", "name": "made here"}}]); turn(p)
    C.add("restored: an edit made on this server runs once, for each automation", seen(c) == 5 and seen(c, "later") == 1, (seen(c), seen(c, "later")))
    finish("restored", C, "a restored brain goes on from its own place", {"from_tx": now0, "copy_top_tx": top}, "invented cards; two servers")
