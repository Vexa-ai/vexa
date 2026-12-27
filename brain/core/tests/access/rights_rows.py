"""Rights in force as rows (access/rights-now.sql) agree with the change record after every act that ends a right: a member who leaves, a
grant taken away, a grant that runs out, a permission ended or changed, a group erased; several acts in one transaction, a transaction
rolled back, and a fill that runs while twelve writers end rights."""
import threading, time
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_rows")
WK = w.one("SELECT id::text FROM core_worker_id")
agree = lambda: w.one("SELECT core_rights_now_check()")
row = lambda h, n, k: w.rows("SELECT removed_at IS NOT NULL, lapsed_until FROM right_end WHERE holder = %s AND node = %s AND kind = %s", (h, n, k))

P, Z, Y = person(w, 2, "P"), person(w, 3, "Z"), person(w, 4, "Y")
g = group(w, P, "team")
w.join(P, Z, g)
w.unlink(Z, Z, g, MEMBER)
C.add("a member who leaves: one row, and rows and history agree", row(Z, g, MEMBER) == [(True, None)] and agree() == 0, row(Z, g, MEMBER))
w.join(P, Z, g)
C.add("a member who comes back: the row still says the right was taken away once", row(Z, g, MEMBER) == [(True, None)] and agree() == 0
      and w.one("SELECT core_right_ended(%s, %s, 1::smallint)", (Z, g)))

note = new(w, P, {"kind": "Note", "text": "shared"})
w.link(P, Z, note, SEE); w.unlink(P, Z, note, SEE)
C.add("a grant taken away", row(Z, note, SEE) == [(True, None)] and agree() == 0)

w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() - interval '1 second')", (Y, note))
C.add("a grant written already past its end is lapsed at once", len(row(Y, note, SEE)) == 1 and row(Y, note, SEE)[0][1] is not None and agree() == 0)
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, clock_timestamp() + interval '1 second')", (Z, note))
opnote = new(w, op, {"kind": "Note", "text": "for everybody"})
w.must(op, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (ALL, opnote))
time.sleep(1.5)
n = w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")[0][0]
C.add("the clock's lapses and its place; everybody's lapse, marked so by the clock, is everybody's row", n == 2 and len(row(Z, note, CHANGE)) == 1
      and len(row(ALL, opnote, SEE)) == 1
      and w.one("SELECT count(*) FROM clock_place") == 1 and agree() == 0, [n, row(ALL, opnote, SEE)])

# a lapse whose holder is erased: the node's half is left alone, and is no lapse of everybody, in the rows and when they are made again
H = person(w, 8, "H"); hnote = new(w, P, {"kind": "Note", "text": "for H"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (H, hnote))
time.sleep(1.5); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
r = erase(w, H)
C.add("a holder erased after a lapse: no row says everybody lost it, rows or rebuilt", r[0] == "done" and row(ALL, hnote, SEE) == []
      and w.one("SELECT count(*) FROM core_right_end_rebuilt() WHERE node = %s", (hnote,)) == 0 and agree() == 0, [r[0], row(ALL, hnote, SEE)])

# the two halves of one end, written node's half first in one statement: paired by their number, not by their order
R = person(w, 9, "R")
with As(w.su, P) as c:
    c.execute("SET LOCAL ROLE core_rec")
    c.execute("""INSERT INTO fact (node, body, source) VALUES
                 (%s, '{"op": "link.remove", "lid": 900000001, "kind": 2, "side": "dst"}', 'core'),
                 (%s, '{"op": "link.remove", "lid": 900000001, "kind": 2, "side": "src"}', 'core')""", (hnote, R))
C.add("halves in either order pair by their number", row(R, hnote, SEE) == [(True, None)] and agree() == 0, row(R, hnote, SEE))

# a permission's sight: a mark, then the permission ends and the sight link with it
perm = new(w, P, {"kind": "Grant", "name": "connection"})
w.link(P, g, note, SEE)
mark = lambda body: w.run_owner(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'grant-sight')", (note, J(body)))
mark({"kind": "grant-sight", "group": g, "grant": perm})
C.add("a sight mark is a row", w.one("SELECT count(*) FROM sight_mark WHERE grant_id = %s AND NOT dropped", (perm,)) == 1 and agree() == 0)
mark({"kind": "grant-sight", "group": g, "grant": perm, "dropped": True})
C.add("a permission changed: the newer mark replaces it", w.one("SELECT count(*) FROM sight_mark WHERE grant_id = %s AND NOT dropped", (perm,)) == 0
      and agree() == 0)
mark({"kind": "grant-sight", "group": g, "grant": perm})
w.run_owner(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connections')", (perm, J({"kind": "grant", "state": "revoked"})))
C.add("a permission ended takes its sight, and the end is a row", row(g, note, SEE) == [(True, None)] and agree() == 0, row(g, note, SEE))

# several acts in one transaction, and one rolled back
A, B = person(w, 5, "A"), person(w, 6, "B")
for x in (A, B): w.join(P, x, g)
with As(w.app, P) as c:
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2), (%s, %s, 2)", (A, note, B, note))
    c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src IN (%s, %s)", (note, A, B))
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (A, note))
    c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src = %s", (note, A))
C.add("several acts in one transaction", len(row(A, note, SEE)) == 1 and len(row(B, note, SEE)) == 1 and agree() == 0)
before = w.one("SELECT count(*) FROM right_end")
c = app_conn(w.db); c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (P,))
c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (A, g)); c.execute("ROLLBACK"); c.close()
C.add("a transaction rolled back leaves no row", w.one("SELECT count(*) FROM right_end") == before and agree() == 0)
c = app_conn(w.db); c.execute("SELECT set_config('core.right_half', %s || ' 1', false)", (P,))
c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (A,))
c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (A, g)); c.execute("COMMIT"); c.close()
C.add("a forged note pairs nothing", row(P, g, MEMBER) == [] and row(A, g, MEMBER) == [(True, None)] and agree() == 0)

# an erase takes the rows its facts stood for
E = person(w, 7, "E"); eg = group(w, E, "E's"); w.join(E, Y, eg); w.unlink(Y, Y, eg, MEMBER)
r = erase(w, E)
C.add("an erase: rows follow the facts that stay", r[0] == "done" and row(Y, eg, MEMBER) == [] and agree() == 0, [r[0], agree()])

# the fill from nothing, raced by twelve writers who each end rights
w.su.execute("DELETE FROM sight_mark; DELETE FROM right_end; DELETE FROM clock_place; DELETE FROM rights_fill")
C.add("emptied, the check counts no missing row as a fault while the fill runs", agree() == 0 and
      w.one("SELECT count(*) FROM core_rights_now_diff() WHERE what = 'missing'") > 0)
w.su.execute("SELECT core_rights_fill_more(1)")                 # the first call places the fill
people = [person(w, 100 + i, "w%d" % i) for i in range(12)]
for x in people: w.join(P, x, g)
stop = threading.Event(); errors = []
def writer(x):
    c = w.session(x); k = 0
    try:
        while not stop.is_set() and k < 40:
            n = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Note", "text": "n"}),)).fetchone()[0]
            c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (P, n)); c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (P, n))
            k += 1
        c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (x, g))
    except Exception as e: errors.append(str(e)[:120])
    finally: c.close()
ts = [threading.Thread(target=writer, args=(x,)) for x in people]; [t.start() for t in ts]
t0, calls = time.time(), 0
while not w.one("SELECT core_rights_filled()") and calls < 10000:
    w.su.execute("SELECT core_rights_fill_more(3)"); calls += 1
stop.set(); [t.join() for t in ts]
numbers.update(fill_calls=calls, fill_s=round(time.time() - t0, 2), writer_errors=errors[:3])
C.add("a fill raced by twelve writers ends with rows and history agreeing", not errors and w.one("SELECT core_rights_filled()") and agree() == 0,
      [errors[:2], w.rows("SELECT * FROM core_rights_now_diff() LIMIT 5")])

# a fill that meets an open erase gives way at once, so the drain never stands behind it, and later puts back nothing the erase took
w.su.execute("DELETE FROM sight_mark; DELETE FROM right_end; DELETE FROM clock_place; DELETE FROM rights_fill")
w.su.execute("SELECT core_rights_fill_more(1)")
X = person(w, 10, "X"); xg = group(w, X, "X's"); w.join(X, Y, xg); w.unlink(Y, Y, xg, MEMBER)
e = app_conn(w.db); e.execute("BEGIN"); e.execute("SELECT set_config('core.caller', %s, true)", (X,))
e.execute("SELECT core_erase_self(%s)", ("lc-erase:" + X,))
hold = threading.Thread(target=lambda: e.execute("SELECT pg_sleep(10)")); hold.start()   # busy, not idle, while it is held
t_open, calls = time.time(), []
while time.time() - t_open < 9.5:
    t = time.time(); got = w.su.execute("SELECT core_rights_fill_more(100000)").fetchone()[0]
    d = time.time(); w.su.execute("SELECT queued FROM core_search_drain(200, 150)"); calls.append((got, d - t, time.time() - d))
hold.join(); e.execute("COMMIT"); e.close()
n = 0
while not w.one("SELECT core_rights_filled()") and n < 1000:
    w.su.execute("SELECT core_rights_fill_more(1000)"); n += 1
numbers.update(erase_open_calls=len(calls), fill_call_max_s=round(max(c[1] for c in calls), 3), drain_call_max_s=round(max(c[2] for c in calls), 3))
C.add("beside an erase held open 10 s each call of the fill and of the drain ends within 0.5 s, the fill doing nothing",
      all(c[0] == 0 and c[1] < 0.5 and c[2] < 0.5 for c in calls), numbers)
C.add("after the erase the fill goes on to its end and puts back no row of the erased", w.one("SELECT core_rights_filled()")
      and row(Y, xg, MEMBER) == [] and w.one("SELECT count(*) FROM core_rights_now_diff() WHERE what = 'extra'") == 0 and agree() == 0, [n])

C.add("closed to the application", w.act(P, "SELECT count(*) FROM right_end").startswith("refused")
      and w.act(P, "SELECT core_rights_fill_more(1)").startswith("refused"))
finish("rights_rows", C, "rights in force as rows agree with the change record after every act that ends one", numbers)
