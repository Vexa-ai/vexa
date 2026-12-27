"""records/locks.py · (core/sql/access/guard.sql): core_kind_locks(kinds, grants) takes the brain-wide locks a transaction will need, in one
order (ascending key: 7001 member, 7005 in, 7110 landing) and before any other lock, so two writes never wait on each other in a circle
over them. Every act under test runs as core_app with core.caller set; pg_locks and pg_stat_database
are read as the stand's superuser.
  stand: as the other core tests (lib.py); python3 core/tests/records/locks.py   exit 0 = every check holds"""
import threading, time
import psycopg
from lib import World, Checks, As, finish, ALL, IN, MEMBER

w = World("core_locks"); su = w.su; C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
U = w.person(2, "a person"); V = w.person(3, "an outsider")
X, S = "ExclusiveLock", "ShareLock"
MEM = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)"
FILE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)"


def new(caller, kind):
    with As(w.app, caller) as x: return str(x.execute("SELECT core_node_new(%s)", ('{"kind":"%s"}' % kind,)).fetchone()[0])


def held(c):
    """the advisory locks (key, mode) granted to c's session, of 7001, 7005 and 7110"""
    return sorted((int(r[0]), r[1]) for r in su.execute(
        "SELECT objid, mode FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objsubid = 1 AND objid IN (7001, 7005, 7110) "
        "AND granted AND pid = %s", (c.info.backend_pid,)).fetchall())


def taken(kinds, grants=None, caller=U):
    """the locks one call of core_kind_locks(kinds, grants) leaves on its open transaction, seen from a second session"""
    c = w.session(caller); c.execute("BEGIN")
    try:
        c.execute("SELECT core_kind_locks(%s::smallint[], %s::uuid[])", (kinds, grants)); return held(c)
    finally:
        c.execute("ROLLBACK"); c.close()


def waits_on(pid, key):
    return su.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = %s AND NOT granted AND pid = %s",
                      (key, pid)).fetchone()[0] > 0


def deadlocks():
    su.execute("SELECT pg_stat_clear_snapshot()")
    return su.execute("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()").fetchone()[0]


K = new(U, "Collection"); I1 = new(U, "Item"); w.link(U, I1, K, IN)           # a collection with contents
E = new(U, "Item")                                                             # a node with none

# 1 · which locks each call takes
r = taken([1, 5, 110]); C.add("1 · [1, 5, 110] takes 7001, 7005 and 7110 exclusive", r == [(7001, X), (7005, X), (7110, X)], r)
r = taken([5]); C.add("1 · [5] takes only 7005", r == [(7005, X)], r)
r = taken([], [K]); C.add("1 · no kinds and a grant target with contents take 7005 shared", r == [(7005, S)], r)
r = taken([], [E]); C.add("1 · a grant target with no contents takes nothing", r == [], r)
r1, r2 = taken(None, None), taken([], []); C.add("1 · NULL and empty take nothing", r1 == r2 == [], (r1, r2))


# 2 · the order under contention
def deep(caller, kind, k):
    """a group with a member, or a collection with a record in it: a tie under which there is something takes its kind's lock alone"""
    n = new(caller, kind); w.link(caller, caller if k == MEMBER else new(caller, "Item"), n, k); return n


def pair(call, rounds):
    """two sessions, at the same moment, each in one transaction: [member, in] against [in, member], each tying a record with something
    under it. -> the sqlstate of each refusal"""
    errs, a, b = [], w.session(U), w.session(U)
    for i in range(rounds):
        ga, gb = new(U, "Group"), new(U, "Group")
        ia, ib, ja, jb = (deep(U, "Group", MEMBER), deep(U, "Collection", IN), deep(U, "Group", MEMBER), deep(U, "Collection", IN))
        steps = {a: [(MEM, (ia, ga)), (FILE, (ib, K))], b: [(FILE, (jb, K)), (MEM, (ja, gb))]}
        bar = threading.Barrier(2)

        def go(c):
            bar.wait()
            try:
                c.execute("BEGIN")
                if call: c.execute("SELECT core_kind_locks('{1,5}'::smallint[], NULL)")
                c.execute(*steps[c][0]); time.sleep(0.05); c.execute(*steps[c][1])
                c.execute("COMMIT")
            except psycopg.Error as e:
                errs.append(e.sqlstate); c.execute("ROLLBACK")
        ts = [threading.Thread(target=go, args=(c,)) for c in (a, b)]
        [t.start() for t in ts]; [t.join() for t in ts]
    a.close(); b.close()
    return errs


d0 = deadlocks(); e1 = pair(True, 50); time.sleep(1.5); d1 = deadlocks()
C.add("2 · with core_kind_locks first, 50 rounds of [member, in] against [in, member]: no deadlock (pg_stat_database %s -> %s)" % (d0, d1),
      d1 == d0 and not e1, e1)
e0 = pair(False, 5)
C.add("2 · the control: the same pair without the call deadlocks (%d of 5 rounds)" % e0.count("40P01"), "40P01" in e0, e0)

# 3 · a trigger's own take after the call doesn't wait
I3 = new(U, "Item"); a, b = w.session(U), w.session(U); pb = b.info.backend_pid; out = {}
a.execute("BEGIN"); a.execute("SELECT core_kind_locks('{5}'::smallint[], NULL)")


def other():
    b.execute("BEGIN"); b.execute("SELECT core_kind_locks('{5}'::smallint[], NULL)"); out["got"] = True; b.execute("ROLLBACK")


t = threading.Thread(target=other); t.start(); time.sleep(0.3)
t0 = time.monotonic(); a.execute(FILE, (I3, K)); took = time.monotonic() - t0
parked = waits_on(pb, 7005) and "got" not in out
a.execute("COMMIT"); t.join(10); a.close(); b.close()
C.add("3 · holding 7005 from core_kind_locks, an in insert takes it again at once (%.2f s) while another session waits at its own call" % took,
      took < 1 and parked and out.get("got"), (took, parked, out))

# 4 · SECURITY DEFINER: a caller that can't see a collection's contents still takes 7005 shared for a grant on it
blind = w.act(V, "SELECT 1 FROM link WHERE dst = %s AND kind = 5", (K,))
r = taken([], [K], V)
C.add("4 · an outsider who sees none of K's contents (%s) still takes 7005 shared for a grant on K" % blind, blind == "nothing" and r == [(7005, S)], r)

finish("locks", C, "lock order: core_kind_locks takes 7001, 7005 and 7110 first, in one order, and two writes in opposite orders do not deadlock",
       {"control_deadlocks": e0.count("40P01")}, "plain SQL by core_app with core.caller; a fresh database; access/guard.sql installed")
