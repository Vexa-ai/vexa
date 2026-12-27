"""Joins and filings that share their kind's lock keep closure exact, and cost what they cost alone.

A tie whose lower end has nothing under it shares the lock of its kind (records/nesting.sql). Here:
  1 an empty group nested into another while its first member joins it, in both orders: the later one waits, closure is exact;
  2 one record tied and untied by two writers at once, for member links and `in` links: the one that needs the lock alone waits;
  3 one statement of BULK members: it holds no more than about 512 keys, and beside a write that shares the lock it is refused with 40001;
  4 WRITERS writers join, leave, nest, un-nest, file, unfile and move at random for SECONDS, for each of SEEDS seeds, one of them through
    the API's own batch: afterwards core_closure_diff() is empty;
  5 one join and one filing, alone and with 16 writers beside: milliseconds and pages, printed.
SEEDS, SECONDS and BULK come from the environment (10, 6 and 20000)."""
import json, os, random, sys, threading, time
import psycopg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packages"))
from release_written import *

SEEDS, SECONDS, BULK = int(os.environ.get("SEEDS", "10")), float(os.environ.get("SECONDS", "6")), int(os.environ.get("BULK", "20000"))
WRITERS = 8
B = Brain("core_leaf_ties"); w = B.w; op = B.op; C = Checks(); J = json.dumps
B.pool = ConnectionPool(dsn("core_leaf_ties", "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
n = [0]
def mk(kind):
    n[0] += 1; return B.node(op, "t:%d" % n[0], {"kind": kind, "name": "t%d" % n[0]})
diff = lambda: w.one("SELECT count(*) FROM core_closure_diff()")

def open_tx():
    c = app_conn(w.db); c.execute("BEGIN"); c.execute("SET LOCAL lock_timeout = '5s'")
    c.execute("SELECT set_config('core.caller', %s, true)", (op,)); return c
TIE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
UNTIE = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"

def beside(first, second):
    """first runs and stays open; second runs in a thread. -> (did second wait, its error or '') once first has committed"""
    a, b = open_tx(), open_tx(); out = {}
    a.execute(*first)
    def go():
        try: b.execute(*second); b.commit()
        except psycopg.Error as e: out["e"] = (e.sqlstate or "") + " " + str(e).split("\n")[0][:100]; b.rollback()
    t = threading.Thread(target=go); t.start(); time.sleep(0.3)
    waited = bool(w.su.execute("SELECT 1 FROM pg_locks WHERE pid = %s AND NOT granted", (b.info.backend_pid,)).fetchone())
    a.commit(); t.join(); a.close(); b.close()
    return waited, out.get("e", "")

# 1 an empty group nested while its first member joins it
for order in ("nest first", "join first"):
    E, H, L = mk("Group"), mk("Group"), mk("Group")
    nest, join = (TIE, (E, H, MEMBER)), (TIE, (L, E, MEMBER))
    waited, e = beside(*((nest, join) if order == "nest first" else (join, nest)))
    C.add("1 %s: the second waits and then ties, or starts again" % order, waited and (not e or e.startswith("40001")), e)
    if e: w.must(op, *((join if order == "nest first" else nest)))
    C.add("1 %s: the member reaches the outer group, closure exact" % order,
          w.one("SELECT count(*) FROM closure WHERE node = %s AND anc = %s AND kind = 1", (L, H)) == 1 and diff() == 0)

# 1 the same, when the record is filed into a place's own box instead of the collection named. The stand-in below swaps the collection
# for the box as packages/places.sql a_box_first does, in its place among the triggers (made by the owner, taken away after)
named, box, E = mk("Collection"), mk("Collection"), mk("Collection"); r = mk("Card")
w.su.execute("CREATE FUNCTION leaf_ties_box() RETURNS trigger LANGUAGE plpgsql AS $f$BEGIN IF NEW.dst = '%s' THEN NEW.dst := '%s'; END IF; RETURN NEW; END$f$;"
             "CREATE TRIGGER a_box_stand BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION leaf_ties_box()" % (named, box))
waited, e = beside((TIE, (r, named, IN)), (TIE, (box, E, IN)))
if e.startswith("40001"): w.must(op, TIE, (box, E, IN))
w.su.execute("DROP TRIGGER a_box_stand ON link; DROP FUNCTION leaf_ties_box()")
C.add("1 an empty box filed elsewhere while a record goes into it through the swap: it waits, and the record reaches the outer collection",
      waited and (not e or e.startswith("40001")) and w.one("SELECT count(*) FROM closure WHERE node = %s AND anc = %s AND kind = 5", (r, E)) == 1 and diff() == 0, [waited, e, diff()])

# 2 one record tied and untied by two writers
for k, kind in ((MEMBER, "Group"), (IN, "Collection")):
    r, x, y = mk("Group" if k == MEMBER else "Card"), mk(kind), mk(kind)
    w.must(op, TIE, (r, y, k))
    for first, second in (((TIE, (r, x, k)), (UNTIE, (r, y, k))), ((UNTIE, (r, x, k)), (TIE, (r, y, k)))):
        waited, e = beside(first, second)
        C.add("2 kind %d: %s beside %s waits, closure exact" % (k, first[0][:6], second[0][:6]), waited and not e and diff() == 0, e)

# 3 one statement of BULK members
team, other, L2 = mk("Group"), mk("Group"), mk("Group")
for i in range(0, BULK, 1000):
    w.run(op, "SELECT count(core_node_new('{\"kind\": \"Unit\", \"name\": \"u' || g || '\"}')) FROM generate_series(1, %s) g", (min(1000, BULK - i),))
units = "SELECT id, %s, 1 FROM node WHERE body LIKE '{\"kind\": \"Unit\"%%'"
a = open_tx(); t = time.monotonic(); a.execute("INSERT INTO link (src, dst, kind) " + units, (team,)); t = time.monotonic() - t
held = w.one("SELECT count(*) FROM pg_locks WHERE pid = %s AND locktype = 'advisory'", (a.info.backend_pid,))
mode = a.execute("SELECT current_setting('core.member', true)").fetchone()[0]; a.commit(); a.close()
C.add("3 %d members in one statement: at most 2 keys for each of the first 256, then the lock alone" % BULK, held <= 2 * 256 + 4 and mode == "alone",
      [held, mode]); C.add("3 closure exact after it", diff() == 0)
a, b = open_tx(), open_tx(); a.execute(TIE, (L2, other, MEMBER)); b.execute("SET LOCAL lock_timeout = '1s'")
try: b.execute("INSERT INTO link (src, dst, kind) " + units + " LIMIT 300", (other,)); e = ""   # past 256, and short
except psycopg.Error as x: e = x.sqlstate or ""
a.rollback(); b.rollback(); a.close(); b.close()
C.add("3 beside a join that shares the lock, the statement starts again (40001), it does not wait", e == "40001", e)

# 4 random writers
def world(rnd):
    gs = [mk("Group") for _ in range(10)]; cs = [mk("Collection") for _ in range(8)]; rs = [mk("Card") for _ in range(24)]
    for g in gs[:4]: w.act(op, TIE, (g, rnd.choice(gs[4:]), MEMBER))
    for r in rs[:12]: w.act(op, TIE, (r, rnd.choice(cs), IN))
    return gs, cs, rs
def writer(seed, i, gs, cs, rs, stop, tally):
    rnd = random.Random(seed * 100 + i); c = app_conn(w.db); c.execute("SELECT set_config('core.caller', %s, false)", (op,))
    while time.monotonic() < stop:
        k = rnd.choice((MEMBER, IN)); lo = rnd.choice(gs) if k == MEMBER else rnd.choice(rs + cs); hi = rnd.choice(gs if k == MEMBER else cs)
        act = rnd.choice(("tie", "untie", "move"))
        try:
            if i == 0:                                                   # through the API's own batch
                B.write(op, [{"op": "unlink" if act == "untie" else "link", "src": lo, "dst": hi, "kind": "member" if k == MEMBER else "in"}])
            else:
                with c.transaction():
                    c.execute("SET LOCAL lock_timeout = '3s'")
                    if act in ("untie", "move"): c.execute("DELETE FROM link WHERE src = %s AND kind = %s AND dst = (SELECT dst FROM link WHERE src = %s AND kind = %s LIMIT 1)", (lo, k, lo, k))
                    if act in ("tie", "move"): c.execute(TIE, (lo, hi, k))
            s = "done"
        except Exception as e:
            s = getattr(e, "sqlstate", None) or "%s %s" % (type(e).__name__, getattr(e, "status", "") or str(e)[:60])
        s = ("batch " + s) if i == 0 else s
        tally[s] = tally.get(s, 0) + 1
    c.close()
tallies = {}
for seed in range(SEEDS):
    gs, cs, rs = world(random.Random(seed)); stop = time.monotonic() + SECONDS; tally = {"done": 0}
    ts = [threading.Thread(target=writer, args=(seed, i, gs, cs, rs, stop, tally)) for i in range(WRITERS)]
    for x in ts: x.start()
    for x in ts: x.join()
    tallies[seed] = tally; d = diff()
    C.add("4 seed %d: closure equals the walk after %d writes, %d through the batch" % (seed, tally["done"], tally.get("batch done", 0)),
          d == 0 and w.one("SELECT core_closure_check()") == 0 and tally.get("batch done", 0) > 0, [d, tally])
    C.add("4 seed %d: no write through the batch reaches its caller as a conflict (503)" % seed, not tally.get("batch Fail 503"), tally.get("batch Fail 503"))
    print("  seed %d: %s" % (seed, tally), flush=True)

# 5 what one join and one filing cost, alone and with 16 writers beside
def cost(sql, args):
    for tries in range(1, 6):                                        # a deadlock or 40001 among the writers beside: measure again
        c = open_tx(); t = time.monotonic()
        try: plan = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, args).fetchone()[0][0]; t = time.monotonic() - t; break
        except psycopg.Error as e: numbers.setdefault("measured again", []).append(e.sqlstate)
        finally: c.rollback(); c.close()
    p = plan["Plan"]; trig = sum(x.get("Time", 0) for x in plan.get("Triggers", []))
    return {"ms": round(t * 1000, 2), "triggers ms": round(trig, 2), "pages": p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0)}
G, X = mk("Group"), mk("Collection"); joiner, card = mk("Group"), mk("Card")
numbers = {"seeds": tallies}
def measure(tag):
    numbers[tag] = {"join": [cost(TIE, (joiner, G, MEMBER)) for _ in range(5)], "filing": [cost(TIE, (card, X, IN)) for _ in range(5)]}
measure("alone")
gs, cs, rs = world(random.Random(99)); stop = time.monotonic() + 5; tally = {"done": 0}
ts = [threading.Thread(target=writer, args=(99, i + 1, gs, cs, rs, stop, tally)) for i in range(16)]
for x in ts: x.start()
time.sleep(1); measure("beside 16")
for x in ts: x.join()
print(J({k: v for k, v in numbers.items() if k != "seeds"}), flush=True)
finish("leaf_ties", C, "ties beside each other: closure exact after %d seeds of %d writers" % (SEEDS, WRITERS), numbers)
