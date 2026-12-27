"""No work that was due is lost without a word (core/api/runs, core/sql/work/due.sql).
  1 a daily slot whose automation an install writes again after its hour, before the slot was queued, runs that day, once;
  2 an «every» slot that passes while its queueing is refused for a lock is queued late, once, and says so;
  3 an event that waits for a lock is never left out, however long; one cut off at its bound only past the longest release;
  4 the list of what a package holds is read whole with 1,200 records in it;
  5 a request's place is found by its key behind 1,000 others on the same automation, and so is the last run;
  6 a run refused for a right is queued again when the fact beside its event was written in the event's own transaction;
  7 a run that can no longer run says so on its automation, for whoever sees it.
Each run that is made is made once, by two processes, and with a process that died between its claim and its end."""
import contextlib, io, json, os, sys, threading, time, types, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
BRAIN = os.path.join(REPO)
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "stand")]
from psycopg_pool import ConnectionPool
from core.api.records import batch, keys, limits, nodes
from core.api.request import errors, postgres
from core.api.runs import loading, outcomes, rows, schedules, state, triggers, worker
from core.tests.api import stand_in   # noqa: F401
from fixtures.limits import limits_record

C = Checks(); J = json.dumps; DB = "core_nothing_lost"
su, app = fresh_db(DB); w = World(DB, su, app); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OP = w.person(9971, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=2, max_size=8, open=True, kwargs={"prepare_threshold": 0}); keys.OPERATOR = OP
write = lambda ops: batch.write(OP, ops)
LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
write([{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
for k in ("worker:queue", "worker:automations", "worker:stops"):
    w.link(OP, WK, write([{"op": "node", "key": k, "body": {"kind": "Collection", "name": k}}])[0]["id"], CHANGE)
w.run(OP, "SELECT core_setting_set('worker_on', 'true')")
BOX = write([{"op": "node", "body": {"kind": "Collection", "name": "cards"}}])[0]["id"]
NOTED = write([{"op": "node", "body": {"kind": "Card", "name": "the slots'"}}])[0]["id"]
HAS_DUE = w.one("SELECT to_regclass('run_due') IS NOT NULL")

def automation(name, trigger, steps):
    """an automation with an identity of its own that may change the cards, held by a live setup -> (automation, setup)"""
    a = write([{"op": "install"}, {"op": "node", "as": "a", "body": {"kind": "Automation", "name": name}}])[-1]["id"]
    me = write([{"op": "node", "key": "automation-identity:" + a, "body": {"kind": "Identity", "automation": a}}])[0]["id"]
    w.link(OP, me, BOX, CHANGE); w.link(OP, me, NOTED, CHANGE)
    n = nodes.get_node(OP, a)
    got = write([{"op": "install"}, {"op": "edit", "id": a, "rev": n["rev"], "body": {"kind": "Automation", "name": name, "run_as": me, "scope": BOX, "trigger": trigger, "steps": steps}},
                 {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1", "holds": [me]}},
                 {"op": "link", "src": a, "dst": "s", "kind": "in"}, {"op": "link", "src": ALL, "dst": "s", "kind": 110}])
    return a, got[2]["id"]

def install_again(a, change):
    """an install writes the automation again: its body with `change`, its schedule as it was"""
    n = nodes.get_node(OP, a); write([{"op": "install"}, {"op": "edit", "id": a, "rev": n["rev"], "body": dict(nodes.body_of(n), **change)}])

def process():
    x = worker.Worker(OP); x.L = types.SimpleNamespace(up=False, alone=lambda: True); assert x.on(), "the worker is not on"; x.active = True; return x
said = io.StringIO()
CLOCK = [None]   # the schedules' clock, when a test sets it: Unix seconds
schedules.time = types.SimpleNamespace(time=lambda: CLOCK[0] or time.time(), monotonic=time.monotonic)
def turn(x, _=True):
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        for _ in range(3): x.changed = True; x.triggers()
        x.schedules(); n = 0
        while (r := x.claim_one()): x.run_held(r[0], r[1]); n += 1
    return n
def two_and_a_dead(a, b, dead):
    """a and b claim at once, after dead took one run and never ended it -> the run dead held, or None"""
    state.EVERYWHERE, state.LEASE_S, state.RENEW_S = True, 2, 0.5
    try:
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            held = dead.claim_one()
            def go(x):
                for _ in range(80):
                    r = x.claim_one()
                    if r: x.run_held(r[0], r[1])
                    elif not w.one("SELECT count(*) FROM run WHERE ended IS NULL"): return
                    else: time.sleep(0.1)
            ts = [threading.Thread(target=go, args=(x,)) for x in (a, b)]; [t.start() for t in ts]; [t.join() for t in ts]
        return held
    finally: state.EVERYWHERE = False
card = lambda name: write([{"op": "node", "as": "c", "body": {"kind": "Card", "name": name}}, {"op": "link", "src": "c", "dst": BOX, "kind": "in"}])[0]["id"]
seen = lambda n, k="seen": w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = %s", (n, k))
ran = lambda a: w.rows("SELECT body->>'trigger', body->'input', said->>'state' FROM run WHERE automation = %s AND body IS NOT NULL ORDER BY seq", (a,))
NOW = time.time()
def backdate(n, at):
    """the record's revision was written at `at` (Unix seconds): set beside the core's own triggers, as a test of time may"""
    su.execute("SET session_replication_role = replica"); su.execute("UPDATE node SET at = to_timestamp(%s) WHERE id = %s", (at, n)); su.execute("SET session_replication_role = DEFAULT")

# ---- 1: a daily slot and an install after its hour
hm = time.strftime("%H:%M", time.gmtime(NOW - 3600))
DAILY, _ = automation("daily", {"daily": hm, "zone": "UTC"}, [{"action": "write_fact", "on": NOTED, "body": {"kind": "daily"}}])
backdate(DAILY, NOW - 10800)   # made long before its hour
p = process(); CLOCK[0] = NOW - 5400; turn(p, False)   # the worker knows it before its hour: nothing due yet
since0 = w.one("SELECT since FROM run_due WHERE automation = %s", (DAILY,)) if HAS_DUE else None
install_again(DAILY, {"name": "daily, installed again"})   # after its hour, before its slot was queued
CLOCK[0] = None; turn(p, False)
C.add("1 a daily slot runs on the day an install wrote its automation again after its hour", seen(NOTED, "daily") == 1, (seen(NOTED, "daily"), ran(DAILY), said.getvalue()[-600:]))
q = process(); turn(q, False); two_and_a_dead(p, q, process()); turn(process(), False)
C.add("1 and once, never twice: by two processes, after a restart, and with one that died", seen(NOTED, "daily") == 1 and len(ran(DAILY)) == 1, (seen(NOTED, "daily"), ran(DAILY)))
since1 = w.one("SELECT since FROM run_due WHERE automation = %s", (DAILY,)) if HAS_DUE else None
C.add("1 an install that does not change the schedule does not touch when it is due", HAS_DUE and since0 is not None and since0 == since1, (HAS_DUE, since0, since1))

# ---- 2: an «every» slot that passes while its queueing waits for a lock
E = 600; K = int(NOW // E) - 6
EVERY, _ = automation("every", {"every": E}, [{"action": "write_fact", "on": NOTED, "body": {"kind": "every"}}])
backdate(EVERY, K * E - 60)
p = process(); CLOCK[0] = K * E + 10; turn(p, False)
queue_was = rows.queue
def held_lock(*_a): raise errors.Fail(503, "waited for another write's lock until the bound", reason="lock_wait")
rows.queue = held_lock; CLOCK[0] = (K + 1) * E + 10; turn(p, False); rows.queue = queue_was   # a release holds the lock through slot K + 1
CLOCK[0] = (K + 2) * E + 10; turn(p, False)
late = [r for r in ran(EVERY) if r[0] == "every/%d/%d" % (E, K + 1)]
C.add("2 the slot that passed under the lock is queued late, once, and says it was late",
      len(late) == 1 and isinstance(late[0][1], dict) and late[0][1].get("late", 0) > 0 and seen(NOTED, "every") == 3, (ran(EVERY), said.getvalue()[-600:]))
q = process(); turn(q, False); two_and_a_dead(p, q, process()); turn(process(), False)
C.add("2 and never twice: by two processes, after a restart, and with one that died", seen(NOTED, "every") == 3 and len(ran(EVERY)) == 3, (seen(NOTED, "every"), ran(EVERY)))
CLOCK[0] = None

# ---- 3: an event that waits for a lock a release holds for 55 s
p = process(); p.firing, p.firing_node = {"id": EVERY, "rev": 2}, False
t = [time.monotonic()]; triggers.time = types.SimpleNamespace(monotonic=lambda: t[0], time=time.time, sleep=time.sleep)
refused = lambda: w.one("SELECT count(*) FROM run WHERE automation = %s AND said->>'state' = 'refused'", (EVERY,))
r0, out = refused(), []
for i in range(12): t[0] += 10; out.append(p.busy_past((10**9, OP), OP, {"id": 10**9}, errors.Fail(503, "lock", reason="lock_wait")))
C.add("3 an event that waits 120 s for a lock is never left out, nor filed as refused", not any(out) and refused() == r0, (out, refused() - r0))
p.fire_busy.clear(); out = []
for i in range(9): t[0] += 10; out.append(p.busy_past((10**9 + 1, OP), OP, {"id": 10**9 + 1}, errors.Fail(503, "cut", reason="bound")))
C.add("3 one cut off at its bound waits past the longest release (55 s) before it is said and left out", not any(out[:6]), out)
triggers.time = time

# ---- 4: what a package holds, 1,200 records
PKG = write([{"op": "node", "body": {"kind": "Collection", "name": "a package"}}])[0]["id"]
for k in range(0, 1200, 100):
    write([x for i in range(k, k + 100) for x in ({"op": "node", "as": "n%d" % i, "body": {"kind": "Card", "name": "held %d" % i}}, {"op": "link", "src": "n%d" % i, "dst": PKG, "kind": "in"})])
got = [r["id"] for r in loading.held_by(OP, PKG)]
C.add("4 a package with 1,200 records is read whole, page after page", len(got) == len(set(got)) == 1200, (len(got), loading.LIMS["list_nodes"]))

# ---- 5: a place behind 1,000 others
REQ, _ = automation("places", {"on": "fact", "kind": "Card", "fact_kind": "place"}, [{"action": "write_fact", "on": "record", "body": {"kind": "x"}}])
mine = str(uuid.uuid4()); say = lambda b: w.run(WK, "SELECT core_worker_record(%s, %s)", (REQ, J(b)))
say({"kind": "run", "state": "done", "at": "2026-12-26T00:00:00Z", "ok": True, "item": str(uuid.uuid4())})
say({"kind": "cursor", "mapping": "m", "item": mine, "value": "mine"}); say({"kind": "cursor", "mapping": "m", "value": "the mapping's"})
say({"kind": outcomes.resume_kind(NOTED, "m"), "mapping": "m", "node": NOTED, "value": "resumed"})
for i in range(1000):
    say({"kind": "cursor", "mapping": "m", "item": str(uuid.uuid4()), "value": i}); say({"kind": outcomes.resume_kind(str(uuid.uuid4()), "m"), "mapping": "m", "value": i})
p = process()
C.add("5 a request's place is found by its key, with 1,000 other places on its automation", p.kept_cursor_value(REQ, "m", None, True, mine) == "mine", p.kept_cursor_value(REQ, "m", None, True, mine))
C.add("5 and so is the place of the mapping itself", p.kept_cursor_value(REQ, "m", None, False, None) == "the mapping's", p.kept_cursor_value(REQ, "m", None, False, None))
C.add("5 and the place a slot left for a node", (p.kept_cursor(REQ, "m", NOTED) or {}).get("body", {}).get("value") == "resumed", p.kept_cursor(REQ, "m", NOTED))
last = (nodes.node_or_none(OP, REQ, ["run"]) or {}).get("facts") or []
C.add("5 the last run of the automation is found behind 2,000 newer statements", bool(last) and last[0]["body"].get("state") == "done", last[:1])

# ---- 6: a run refused for a right, its event written with another fact in one transaction
ASK, _ = automation("asked", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": "record", "body": {"kind": "answer"}}])
p = process(); turn(p)
c = write([{"op": "node", "as": "c", "body": {"kind": "Card", "name": "with a note"}}, {"op": "link", "src": "c", "dst": BOX, "kind": "in"},
           {"op": "fact", "node": "c", "body": {"kind": "note"}, "source": "mcp"}])[0]["id"]
with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
    for _ in range(3): p.changed = True; p.triggers()
r = None
while (x := p.claim_one()):
    if (x[0].get("body") or {}).get("automation") == ASK: r = x[0]
    else: p.run_held(x[0], x[1])
w.run(WK, "SELECT core_worker_record(%s, %s)", (ASK, J({"kind": "run", "state": "refused", "reason": outcomes.RIGHTS_WORD, "items": 1, "item": r["item"]})))
rows.done(WK, {"item": r["item"], "lease": r["lease"], "result": {"ok": False}})
with contextlib.redirect_stdout(said): n = p.again(outcomes.RIGHTS_WORD)
C.add("6 a run refused for a right is queued again though a fact was written with its event", n == 1, (n, said.getvalue()[-400:]))
q = process(); two_and_a_dead(p, q, process()); turn(process())
C.add("6 and it then writes once: two processes, and one that died", seen(c, "answer") == 1, seen(c, "answer"))

# ---- 7: what cannot run any more says so
GONE, SETUP = automation("gone", {"on": "fact", "kind": "Card", "fact_kind": "gone"}, [{"action": "write_fact", "on": "record", "body": {"kind": "x"}}])
p = process(); turn(p); write([{"op": "fact", "node": NOTED, "body": {"kind": "gone"}, "source": "mcp"}])
with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
    for _ in range(3): p.changed = True; p.triggers()
s = nodes.get_node(OP, SETUP); write([{"op": "install"}, {"op": "edit", "id": SETUP, "rev": s["rev"], "body": dict(nodes.body_of(s), holds=[])}])   # no longer installed
turn(process(), False)
told = (nodes.node_or_none(OP, GONE, ["run"]) or {}).get("facts") or []
C.add("7 a run of an automation no longer installed says so, and why, on the automation", bool(told) and told[0]["body"].get("state") == "refused", (told[:1], ran(GONE)))

# ---- 8: the fill of schedules' rows goes past a page of automations that have no schedule
if HAS_DUE:
    plain = J({"kind": "Automation", "name": "plain", "trigger": {"on": "create", "kind": "Card"}})
    for i in range(600): w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, %s)", ("00000000-0000-4000-8000-%012d" % i, plain))
    su.execute("DELETE FROM run_due WHERE automation = %s", (DAILY,))   # as on a database from before the table: its fill begins
    su.execute("DELETE FROM core_setting WHERE key IN ('run_due_fill', 'run_due_filled')")
    for _ in range(5):
        if rows.due_fill(WK, 500) is None: break
    C.add("8 the fill gives a schedule its row though the first 500 automations by id have none",
          w.one("SELECT count(*) FROM run_due WHERE automation = %s", (DAILY,)) == 1)
finish("nothing_lost", C,"no work that was due is lost without a word", {}, "core/api/runs, core/sql/work/due.sql; invented cards")
