"""The worker moves between the old stream and the stream by position (core/api/runs/by_position.py) and back, with no run lost and none
started twice. Run for real in the worker against a database, an automation on the edit of a card:
  on     the setting turns on between two turns: the edits before and after each run once
  open   a transaction holds a fact open on another record while the cards are edited and the setting turns off: the worker stays on
         positions until the old stream would give it no row it read, and every edit runs once
  back   the setting on again, a new process starting from the place kept by position: every edit runs once
Before the stream by position exists, `on` fails: that is the test red."""
import contextlib, io, json, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
BRAIN = os.path.join(REPO)
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "stand")]
from psycopg_pool import ConnectionPool
from core.api.records import batch, keys, limits, nodes
from core.api.request import postgres
from core.api.runs import loading, worker
from core.tests.api import stand_in   # noqa: F401
from fixtures.limits import limits_record

C = Checks(); J = json.dumps; DB = "core_stream_switch"
said = io.StringIO()
def process(op):
    x = worker.Worker(op); x.L = types.SimpleNamespace(up=False, alone=lambda: True); assert x.on(), "the worker is not on"; x.active = True; return x
def turn(x):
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
su, app = fresh_db(DB); w = World(DB, su, app); su.autocommit = True
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OP = w.person(9981, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=2, max_size=6, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP; write = lambda ops: batch.write(OP, ops)
LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
write([{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
for k in ("worker:queue", "worker:automations", "worker:stops"):
    w.link(OP, WK, write([{"op": "node", "key": k, "body": {"kind": "Collection", "name": k}}])[0]["id"], CHANGE)
w.run(OP, "SELECT core_setting_set('worker_on', 'true')")
BOX = write([{"op": "node", "body": {"kind": "Collection", "name": "cards"}}])[0]["id"]
on_edit(w, write, OP, BOX, "edited", "seen")
HAS = w.one("SELECT to_regprocedure('core_change_on()') IS NOT NULL")
def seq(): return w.one("SELECT core_change_seq(10000)") if HAS else 0
def switch(on):   # what the operator does, and what the step's own upkeep says before it may: the fill ended, the comparison clean a day
    if not HAS: return
    su.execute("INSERT INTO core_setting (key, value) VALUES ('change_read', %s), ('change_fill', '{\"done\": true}'), "
               "('change_compare', jsonb_build_object('faults', 0, 'clean_since', now() - interval '2 days')) "
               "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(bool(on)),))
def go(p, n=3):
    for _ in range(n): seq(); turn(p)
c = write([{"op": "node", "as": "c", "body": {"kind": "Card", "name": "v0"}}, {"op": "link", "src": "c", "dst": BOX, "kind": "in"}])[0]["id"]
seen = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'seen'", (c,))
edits = [0]
def edit():
    edits[0] += 1; write([{"op": "edit", "id": c, "rev": nodes.get_node(OP, c)["rev"], "body": {"kind": "Card", "name": "v%d" % edits[0]}}])
place = lambda: w.one("SELECT k.body FROM run_kept k WHERE k.slot = 'stream_place' ORDER BY k.id DESC LIMIT 1") if w.one("SELECT to_regclass('run_kept') IS NOT NULL") else None
numbers = {}

p = process(OP); go(p)
edit(); go(p); edit(); go(p)
switch(True); edit(); go(p); edit(); go(p)
numbers["on"] = {"edits": edits[0], "runs": seen(), "window": {k: v for k, v in (p.win or {}).items() if k in ("pos", "lo", "floor")}}
C.add("on: the setting turns on between two turns: %d edits, each run once" % edits[0], HAS and seen() == edits[0] and (p.win or {}).get("pos"), numbers["on"])

other = write([{"op": "node", "body": {"kind": "Note", "name": "held"}}])[0]["id"]
hold = w.session(OP); hold.execute("SET idle_in_transaction_session_timeout = 0"); hold.execute("BEGIN")
hold.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"kind\": \"note\"}', 'mcp')", (other,))
edit(); go(p); switch(False); edit(); go(p); edit(); go(p)
numbers["open"] = {"stays_on_positions_while_open": bool((p.win or {}).get("pos"))}
hold.execute("COMMIT"); hold.close(); edit(); go(p, 5)
numbers["open"].update(edits=edits[0], runs=seen(), back_to_tx=not (p.win or {}).get("pos"))
C.add("open: off with a transaction open, edits beside it: %d edits, each run once" % edits[0], HAS and seen() == edits[0], numbers["open"])
C.add("open: back on the old stream once the transaction ended", HAS and numbers["open"]["back_to_tx"], numbers["open"])

switch(True); edit(); go(p); p.keep_place(); edit()
q = process(OP); go(q, 5)
numbers["back"] = {"edits": edits[0], "runs": seen(), "place": place()}
C.add("back: a new process starts from the place kept by position: %d edits, each run once" % edits[0], HAS and seen() == edits[0], numbers["back"])
print("numbers", numbers, flush=True)
finish("stream_switch", C, "the worker moves between the two streams: %s edits, %s runs" % (edits[0], seen()), numbers, "invented cards; one test server")
