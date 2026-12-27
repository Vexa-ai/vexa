"""An open write makes nobody wait who does not change the same record.

Two transactions are open side by side, as two people (or one person in two windows) write at once, each doing two things, the second
one in the opposite order to the other's: X does a then b, Y does b then a. Each pair is a kind of write that many people do at the same
moment in a brain: new records of one kind and of two kinds, of one package's kind, with the same new words, filed in one collection,
shared with one group, by one person in two windows, a right on two records given to one holder, joins of two groups, and an install, an
erase and the worker's drain beside ordinary writes. None of them changes a record the other changes.
For each pair it says who waited, on what lock (pg_locks), in which statement and how long; each transaction waits at most WAIT_S.
What waits today is named in WAITS with its lock and why. That list may only grow shorter: a pair that waits and is not on it fails, and
so does one on it that no longer waits."""
import json, os, sys, threading, time
import psycopg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packages"))
from any_depth import ALL_CHANGES, package
from release_written import *

WAIT_S = 2
WAITS = {   # pair: (the lock it waits on, why); a repair takes its line out
    "records filed in two empty boxes": ("transactionid ShareLock",
        "the first record in a box locks the box's row, for the box becomes a collection (reading/index-collections.sql); the two cross"),
    "an erase beside ordinary writes": ("relation link RowExclusiveLock",
        "an erase locks the tables link and fact in share mode for its whole transaction (records/erase.sql), so every write in the brain waits"),
}

B = Brain("core_waits_open"); w = B.w; op = B.op; C = Checks(); J = json.dumps
P = [w.person(9701 + i, J({"kind": "Person", "name": "w%d" % i})) for i in range(8)]
new = lambda me, body: str(w.run(me, "SELECT core_node_new(%s)", (J(body),))[0][0])
G1, G2 = B.groups[0], B.groups[1]
own = {p: [new(p, {"kind": "Card", "name": "of %s %d" % (p[-4:], i)}) for i in range(4)] for p in P}
box1, box2 = new(op, {"kind": "Collection", "name": "one"}), new(op, {"kind": "Collection", "name": "two"})
for p in P[:2]:
    for b in (box1, box2): w.link(op, p, b, CHANGE)
for b in (box1, box2): w.link(op, new(op, {"kind": "Card", "name": "already in"}), b, IN)   # the first record in a box changes the box itself
empty1, empty2 = new(op, {"kind": "Collection", "name": "three"}), new(op, {"kind": "Collection", "name": "four"})
for p in P[:2]:
    for b in (empty1, empty2): w.link(op, p, b, CHANGE)
holder = P[7]
release = lambda ver: [package("Waits", "Signal", ver=ver)]
put = lambda ver: ("SELECT core_apply(%s::json, only_try => false, only_these => %s, at => %s)", (J(release(ver)), ALL_CHANGES, ALL))
sql, args = put("1.0.0"); w.run(op, sql, args)

def card(me, name): return (me, "SELECT core_node_new(%s)", (J({"kind": "Card", "name": name}),))
def kind(me, k): return (me, "SELECT core_node_new(%s)", (J({"kind": k, "name": "one"}),))
def words(me, a, b): return (me, "SELECT core_node_new(%s)", (J({"kind": "Note", "name": a, "text": b}),))
def file(me, rec, box): return (me, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (rec, box))
def share(me, rec, g): return (me, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (g, rec))
def edit(me, rec, n): return (me, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "name": "edited %d" % n}), rec))
def give(me, rec): return (me, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (holder, rec))
def join(me, g): return (me, "SELECT core_join(%s, %s, %s, %s)", (me, g, me, op))   # both signed: the person and the group's owner
def drain(): return (op, "SELECT * FROM core_search_drain(200, 300)", None)
def erase(me): return (me, "SELECT core_erase_self(%s)", ("waits",))
a, b = P[0], P[1]
PAIRS = {
    "new records of one kind": ([card(a, "x1"), card(a, "x2")], [card(b, "y1"), card(b, "y2")]),
    "new records of two kinds": ([kind(a, "Collection"), kind(a, "Plain")], [kind(b, "Plain"), kind(b, "Collection")]),
    "new records of one package's kind": ([(a, "SELECT core_node_new(%s)", (J({"kind": "Signal", "line": "x"}),))] * 2,
                                          [(b, "SELECT core_node_new(%s)", (J({"kind": "Signal", "line": "y"}),))] * 2),
    "new records with the same new words": ([words(a, "quokkaword", "zebraword")] * 1 + [words(a, "zebraword", "quokkaword")],
                                            [words(b, "zebraword", "quokkaword"), words(b, "quokkaword", "zebraword")]),
    "records filed in one collection": ([file(a, own[a][0], box1), file(a, own[a][1], box2)], [file(b, own[b][0], box2), file(b, own[b][1], box1)]),
    "records filed in two empty boxes": ([file(a, own[a][2], empty1), file(a, own[a][3], empty2)], [file(b, own[b][2], empty2), file(b, own[b][3], empty1)]),
    "records shared with one group": ([share(a, own[a][0], G1), share(a, own[a][1], G2)], [share(b, own[b][0], G2), share(b, own[b][1], G1)]),
    "one person in two windows": ([card(a, "w1"), edit(a, own[a][2], 1)], [edit(a, own[a][3], 2), card(a, "w2")]),
    "a right on two records to one holder": ([give(a, own[a][0]), give(a, own[a][1])], [give(b, own[b][0]), give(b, own[b][1])]),
    "joins of two different groups": ([join(P[2], G1), join(P[3], G2)], [join(P[4], G2), join(P[5], G1)]),
    "an install beside ordinary writes": ([(op,) + put("1.0.1"), card(op, "after the install")], [card(b, "beside 1"), edit(b, own[b][2], 3)]),
    "an erase beside ordinary writes": ([erase(P[6]), card(a, "after")], [card(b, "beside"), edit(b, own[b][3], 4)]),
    "the worker's drain beside ordinary writes": ([drain(), drain()], [card(b, "drained 1"), edit(b, own[b][2], 5)]),
}

LOCK = """SELECT l.locktype, coalesce(l.relation::regclass::text, ''), coalesce(l.classid::text || ',' || l.objid::text, ''), coalesce(l.mode, '')
            FROM pg_locks l WHERE l.pid = %s AND NOT l.granted LIMIT 1"""

def pair(name, xs, ys):
    """X and Y open; the steps go X1, Y1, X2, Y2. -> [(who, step, lock, statement, seconds)] of every wait"""
    cs = {"X": app_conn(w.db), "Y": app_conn(w.db)}; dead = set(); seen = []; failed.clear()
    for c in cs.values(): c.execute("BEGIN"); c.execute("SET LOCAL lock_timeout = '%ds'" % WAIT_S)
    for i, (who, (me, sql, args)) in enumerate([("X", xs[0]), ("Y", ys[0]), ("X", xs[1]), ("Y", ys[1])]):
        if who in dead: continue
        c = cs[who]; pid = c.info.backend_pid; out = {}
        def go():
            try: c.execute("SELECT set_config('core.caller', %s, true)", (str(me),)); c.execute(sql, args)
            except psycopg.Error as e: out["e"] = str(e).split("\n")[0][:120]
        t = threading.Thread(target=go); t0 = time.monotonic(); t.start(); lock = None; waited = 0.0
        while t.is_alive():
            r = w.su.execute(LOCK, (pid,)).fetchone()
            if r: lock = lock or " ".join(x for x in r if x); waited = time.monotonic() - t0
            time.sleep(0.02)
        t.join()
        if lock: seen.append((who, i // 2 + 1, lock, sql.split("(")[0][:60], round(waited, 2), out.get("e", "")))
        elif "e" in out: failed.append("%s step %d: %s" % (who, i // 2 + 1, out["e"]))
        if "e" in out: dead.add(who)
    for c in cs.values(): c.rollback(); c.close()
    return seen

found = {}; failed = []
for name, (xs, ys) in PAIRS.items():
    found[name] = pair(name, xs, ys)
    C.add("%s: every step ran or waited" % name, not failed, failed[:2])
    for x in found[name]: print("  %s: %s, step %d, waited %.2f s on %s in %s %s" % ((name,) + x[:2] + (x[4], x[2], x[3], x[5])), flush=True)
    C.add("%s: %s" % (name, "waits, as listed" if name in WAITS else "nobody waits"), bool(found[name]) == (name in WAITS),
          [x[2] for x in found[name]] or WAITS.get(name))
finish("waits", C, "open writes side by side: %d of %d pairs wait" % (sum(1 for v in found.values() if v), len(found)),
       {k: [list(x) for x in v] for k, v in found.items()})
