"""The worker itself on a database: an event and a slot become runs in the runs' own table (core/api/runs/rows.py, core/sql/work/runs.sql).
  1 a card is made: its automation runs once and writes once, and nothing of the run is among the records;
  2 the worker starts again and reads the same changes: nothing runs a second time; a slot that ran is known after the restart;
  3 a run queued by the code of before is taken by this one and ends as it did;
  4 two processes that both claim: every run once, and a run whose process died is taken by the other when its lease is over;
  5 a run refused for a right is queued once more when rights were added, found by the automation's own runs;
  6 what a service answered is a fact on the record it is about, and starts the automation that waits for it; the list of automations is
    read to its last page;
  7 a chain that is stopped is told in one record, not in one a run."""
import contextlib, io, json, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
BRAIN = os.path.join(REPO)
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "stand")]
from psycopg_pool import ConnectionPool
from core.api.records import batch, keys, nodes, settings
from core.api.limits import limits
from core.api.request import postgres
from core.api.runs import loading, outcomes, queue, rows, schedules, state, worker
from core.tests.api import stand_in   # noqa: F401  stand_in hands each folder what it asks of the ones above
from fixtures.limits import limits_record

C = Checks(); J = json.dumps; DB = "core_run_worker"
su, app = fresh_db(DB); w = World(DB, su, app); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OP = w.person(9961, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=2, max_size=6, open=True, kwargs={"prepare_threshold": 0}); keys.OPERATOR = OP
write = lambda ops: batch.write(OP, ops)
LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
write([{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
for k in ("worker:queue", "worker:automations", "worker:stops"):
    w.link(OP, WK, write([{"op": "node", "key": k, "body": {"kind": "Collection", "name": k}}])[0]["id"], CHANGE)
w.run(OP, "SELECT core_setting_set('worker_on', 'true')")
BOX = write([{"op": "node", "body": {"kind": "Collection", "name": "cards"}}])[0]["id"]
NOTED = write([{"op": "node", "body": {"kind": "Card", "name": "the slots'"}}])[0]["id"]

def automation(name, trigger, steps):
    """an automation with an identity of its own that may change the cards, held by a live setup"""
    a = write([{"op": "install"}, {"op": "node", "as": "a", "body": {"kind": "Automation", "name": name}}])[-1]["id"]
    me = write([{"op": "node", "key": "automation-identity:" + a, "body": {"kind": "Identity", "automation": a}}])[0]["id"]
    w.link(OP, me, BOX, CHANGE); w.link(OP, me, NOTED, CHANGE)
    n = nodes.get_node(OP, a)
    write([{"op": "install"}, {"op": "edit", "id": a, "rev": n["rev"], "body": {"kind": "Automation", "name": name, "run_as": me, "scope": BOX, "trigger": trigger, "steps": steps}},
           {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1", "holds": [me]}},
           {"op": "link", "src": a, "dst": "s", "kind": "in"}, {"op": "link", "src": ALL, "dst": "s", "kind": 110}])
    return a
EVENT = automation("event", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}])

def process():
    x = worker.Worker(OP); x.L = types.SimpleNamespace(up=False, alone=lambda: True); assert x.on(), "the worker is not on"; x.active = True; return x
said = io.StringIO()
def numbered():
    """the stream numbered, as the leader does on every tick (core_change_seq): the listener is replaced here, so no leader runs"""
    with postgres.pool.connection() as cn: cn.execute("SELECT core_change_seq(10000)")
def turn(x):
    """one turn of what a process does: reads the changes, looks at the clock, and runs what waits"""
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        for _ in range(3): numbered(); x.changed = True; x.triggers()
        x.schedules(); n = 0
        while (r := x.claim_one()): x.run_held(r[0], r[1]); n += 1
    return n
card = lambda name: write([{"op": "node", "as": "c", "body": {"kind": "Card", "name": name}}, {"op": "link", "src": "c", "dst": BOX, "kind": "in"}])[0]["id"]
seen = lambda n: w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'seen'", (n,))
ran = lambda a: w.rows("SELECT body->>'trigger', said->>'state', ended IS NOT NULL FROM run WHERE automation = %s ORDER BY seq", (a,))
work = lambda: w.one("SELECT count(*) FROM node WHERE body LIKE '%%\"kind\":%%\"Work\"%%'")

a = process(); turn(a); c = card("one"); n = turn(a)
C.add("1 a card is made: its run is done and wrote once", n == 1 and seen(c) == 1 and [r[1:] for r in ran(EVENT)] == [("done", True)], (n, seen(c), ran(EVENT), said.getvalue()[-900:]))
C.add("1 nothing of it is a record, and the automation shows its last run", work() == 0 and w.one("SELECT count(*) FROM fact WHERE node = %s AND source IN ('worker', 'queue')", (EVENT,)) == 0
      and [f["body"]["state"] for f in nodes.node_or_none(OP, EVENT, ["run"])["facts"]] == ["done"])
b = process(); b.win = {"lo": "3", "frm": 0, "t": "2000-01-01", "hi": None}   # every change again
C.add("2 started again, every change read again: nothing runs twice", turn(b) == 0 and seen(c) == 1 and len(ran(EVENT)) == 1, ran(EVENT))
SLOT = automation("slot", {"every": 3600, "retry": 600}, [{"action": "write_fact", "on": NOTED, "body": {"kind": "seen"}}])
turn(b); C.add("2 a slot that came due runs once", seen(NOTED) == 1 and [r[1:] for r in ran(SLOT)] == [("done", True)], (seen(NOTED), ran(SLOT), w.rows("SELECT said FROM run WHERE automation = %s", (SLOT,)), said.getvalue()[-600:]))
a = process(); n = turn(a); n += turn(a)
C.add("2 after a restart it is known: not queued, not run again", n == 0 and seen(NOTED) == 1 and len(ran(SLOT)) == 1 and SLOT in a.slots, (n, ran(SLOT), a.slots))

# ---- 3: a run queued twice, by the trigger and again by hand, is one run and runs once
c = card("two"); ev = w.one("SELECT max(id) FROM fact WHERE node = %s AND body->>'op' = 'node.create'", (c,)); rev = nodes.get_node(OP, EVENT)["rev"]
b = {"kind": "Work", "automation": EVENT, "automation_rev": rev, "trigger": "create/%d" % ev, "input": {"node": c, "event": ev, "on": "create"}, "depth": 1, "chain": {"id": "event:%d" % ev, "by": OP, "seen": []}}
n = turn(a); again = rows.queue(WK, EVENT, b); n += turn(a)   # the trigger queued it; by hand it is the same run
C.add("3 a run queued again for the same event is the same run, run once, though this process read its event too", n == 1 and seen(c) == 1 and not again
      and w.one("SELECT count(*) FROM run WHERE automation = %s AND body->>'trigger' = %s AND ended IS NOT NULL", (EVENT, b["trigger"])) == 1,
      (n, seen(c), again, w.rows("SELECT id::text, said, ended FROM run WHERE body->>'trigger' = %s", (b["trigger"],)), said.getvalue()[-900:]))

# ---- 4: two processes
lease, queue.lease, margin, queue.LEASE_MARGIN_S = queue.lease, lambda: {"seconds": 2}, queue.LEASE_MARGIN_S, 0   # a lease that runs out within the test, with no margin before its end
cards = [card("many %d" % i) for i in range(20)]; other = process()
with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
    for _ in range(3): numbered(); a.changed = True; a.triggers()
    dead = other.claim_one()                              # this process dies here: it holds a run and never ends it
    def go(x):
        for _ in range(60):
            r = x.claim_one()
            if r: x.run_held(r[0], r[1])
            elif not w.one("SELECT count(*) FROM run WHERE ended IS NULL"): return
            else: time.sleep(0.1)
    b = process(); ts = [threading.Thread(target=go, args=(x,)) for x in (a, b)]; [x.start() for x in ts]; [x.join() for x in ts]
C.add("4 two processes and a third that died with a run in its hand: each card once", [seen(x) for x in cards] == [1] * 20 and w.one("SELECT count(*) FROM run WHERE ended IS NULL") == 0 and dead is not None,
      ([seen(x) for x in cards], said.getvalue()[-900:]))
try: rows.done(WK, {"item": dead[0]["item"], "lease": dead[0]["lease"], "result": {}}); late = "done"
except Exception as e: late = getattr(e, "status", type(e).__name__)
C.add("4 and what the dead one still says is refused", late in (403, 409, 422), late)
queue.lease, queue.LEASE_MARGIN_S = lease, margin

# ---- 5: once more, when rights were added
ASKED = automation("asked", {"on": "fact", "kind": "Card", "fact_kind": "ask"}, [{"action": "write_fact", "on": "record", "body": {"kind": "answer"}}])
write([{"op": "link", "src": NOTED, "dst": BOX, "kind": "in"}]); turn(a)   # an automation is told of what lies in its scope
write([{"op": "fact", "node": NOTED, "body": {"kind": "ask"}, "source": "mcp"}])
answers = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'answer'", (NOTED,))
with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
    for _ in range(3): numbered(); a.changed = True; a.triggers()
r = a.claim_one()[0]; told = {"kind": "run", "state": "refused", "reason": outcomes.RIGHTS_WORD, "items": 1, "item": r["item"]}   # ended as a run without the right ends
w.run(WK, "SELECT core_worker_record(%s, %s)", (ASKED, J(told))); rows.done(WK, {"item": r["item"], "lease": r["lease"], "result": {"ok": False}})
with contextlib.redirect_stdout(said): n = a.again(outcomes.RIGHTS_WORD)
new = w.rows("SELECT body->>'trigger' FROM run WHERE ended IS NULL"); C.add("5 the run refused for a right is queued once more, under a new name", n == 1 and len(new) == 1 and "/again-" in new[0][0], (n, new, r))
turn(process()); C.add("5 and it then writes, once", answers() == 1, answers())

# ---- 6: an answer from outside, and a list longer than one page
MAPPED = automation("mapped", {"on": "fact", "kind": "Card", "fact_kind": "mapped"}, [{"action": "write_fact", "on": "record", "body": {"kind": "took"}}])
p = process(); turn(p); write([{"op": "fact", "node": NOTED, "body": {"kind": "mapped", "fields": {"n": 1}}, "source": "calendar"}]); turn(p); turn(p)
took = w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'took'", (NOTED,)); C.add("6 what a service answered about a record starts the automation that waits for it, once", took == 1 and len(ran(MAPPED)) == 1, (took, ran(MAPPED)))
filed = {str(r[0]) for r in w.rows("SELECT src FROM link WHERE dst = %s AND kind = 5", (BOX,))}; at_once, loading.LIMS["list_nodes"] = loading.LIMS["list_nodes"], 3
got = [r["id"] for r in loading.held_by(OP, BOX)]; loading.LIMS["list_nodes"] = at_once
C.add("6 a list of automations longer than one page is read whole", len(got) == len(set(got)) == len(filed) > 9 and set(got) == filed, (len(got), len(filed)))

# ---- 7: a chain that is stopped is told to the operator, in a record of its own: one a chain, one fact a minute, not one a run
chain = p.fresh("stopped", OP); before = w.one("SELECT (SELECT count(*) FROM node) * 1000 + (SELECT count(*) FROM fact WHERE source = 'worker')")
with contextlib.redirect_stdout(said):
    for _ in range(20): p.stop_chain(chain, MAPPED, NOTED, NOTED, "cap: too many", {})
after = w.one("SELECT (SELECT count(*) FROM node) * 1000 + (SELECT count(*) FROM fact WHERE source = 'worker')")
C.add("7 a stopped chain leaves one record and one fact, however many of its runs are stopped in a minute", after - before == 1001, after - before)
finish("run_worker", C, "the worker keeps its runs apart from the records", {}, "core/sql, core/api/runs; invented cards")
