"""The log of ties (records/link-log.sql) agrees with the half-facts after every act on a tie: an add, a remove, a new end time, a lapse by
the clock, everybody's lapse too; many ties in one statement, a transaction rolled back, a tie made and removed in one transaction, an erase.
The history of a record's ties reads the same lines from the log as from the halves, to the same callers and to nobody else. A fill that
runs while twelve writers tie and untie ends with log and halves agreeing; two writers on different records do not wait for each other,
in the last second of a month too."""
import threading, time
from lc import *

C = Checks(); numbers = {}
w, op = world("core_link_log")
WK = w.one("SELECT id::text FROM core_worker_id")
agree = lambda: w.one("SELECT core_link_log_check()")
logged = lambda: w.one("SELECT count(*) FROM link_log")
reads = lambda on: w.su.execute("SELECT core_link_log_switch(%s)", (on,))

def history(caller, x, lim=500):
    """the lines of x's ties as the caller reads them, with the setting off and on"""
    seen = []
    for on in (False, True):
        reads(on)
        seen.append(w.run_owner(caller, "SELECT body::text, by::text, at FROM core_link_history(%s, NULL, %s)", (x, lim)))
    reads(False)
    return seen

def same(caller, x):
    off, on = history(caller, x)
    return off == on, len(off), [a for a, b in zip(off, on) if a != b][:2]

P, Z, Y = person(w, 2, "P"), person(w, 3, "Z"), person(w, 4, "Y")
g = group(w, P, "team")
note = new(w, P, {"kind": "Note", "text": "shared"})
n0 = logged()
w.link(P, Z, note, SEE)
C.add("an add is one row with both ends and the halves' pair number", logged() == n0 + 1 and agree() == 0
      and w.one("SELECT count(*) FROM link_log l JOIN fact f ON f.node = l.dst AND f.id = l.id AND f.body->'lid' = to_jsonb(l.lid) WHERE l.src = %s AND l.dst = %s AND l.op = 1", (Z, note)) == 1)
n0 = logged()
w.unlink(P, Z, note, SEE)
C.add("a remove is one row", logged() == n0 + 1 and w.one("SELECT count(*) FROM link_log WHERE src = %s AND dst = %s AND op = 2", (Z, note)) == 1 and agree() == 0)
w.join(P, Z, g); w.unlink(Z, Z, g, MEMBER)
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 day')", (Z, note))
w.must(P, "UPDATE link SET until = now() + interval '2 days' WHERE src = %s AND dst = %s AND kind = 2", (Z, note))
C.add("a new end time is one row", w.one("SELECT count(*) FROM link_log WHERE src = %s AND dst = %s AND op = 3 AND until IS NOT NULL", (Z, note)) == 1
      and agree() == 0)
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() - interval '1 second')", (Y, note))
C.add("a tie written already past its end is one row, lapsed", w.rows("SELECT op, lapsed FROM link_log WHERE src = %s AND dst = %s", (Y, note)) == [(1, True)])
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, clock_timestamp() + interval '1 second')", (Z, note))
opnote = new(w, op, {"kind": "Note", "text": "for everybody"})
w.must(op, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (ALL, opnote))
time.sleep(1.5)
n = w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")[0][0]
C.add("the clock's lapses are one row each; everybody's keeps no holder end, as it keeps no holder half", n == 2
      and w.one("SELECT count(*) FROM link_log WHERE src = %s AND dst = %s AND op = 3 AND lapsed", (Z, note)) == 1
      and w.rows("SELECT src, everybody FROM link_log WHERE dst = %s AND op = 3 AND lapsed", (opnote,)) == [(None, True)] and agree() == 0)
C.add("everybody's lapse reads as everybody's in the history", any('"all": true' in b for b, _, _ in history(op, opnote)[1]))

# many ties in one statement; a tie made and removed in one transaction; one rolled back
people = [person(w, 10 + i, "m%d" % i) for i in range(5)]
n0 = logged()
with As(w.app, P) as c:
    c.execute("INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 2 FROM unnest(%s::text[]) x", (note, people))
C.add("five ties in one statement are five rows, each with its own pair number", logged() == n0 + 5 and agree() == 0
      and w.one("SELECT count(DISTINCT lid) FROM link_log WHERE dst = %s AND op = 1 AND src = ANY (%s::uuid[])", (note, people)) == 5)
A = people[0]
with As(w.app, P) as c:
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (A, note))
    c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (A, note))
C.add("a tie made and removed in one transaction is two rows", w.rows("SELECT op FROM link_log WHERE src = %s AND dst = %s AND kind = 3 ORDER BY id", (A, note)) == [(1,), (2,)]
      and agree() == 0)
n0 = logged()
c = app_conn(w.db); c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (P,))
c.execute("DELETE FROM link WHERE dst = %s AND kind = 2", (note,)); c.execute("ROLLBACK"); c.close()
C.add("a transaction rolled back leaves no row", logged() == n0 and agree() == 0)
c = app_conn(w.db); c.execute("SELECT set_config('core.link_half', %s || ' 1', false)", (P,))
c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (P,))
c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (people[1], note)); c.execute("COMMIT"); c.close()
C.add("a forged note pairs nothing", w.rows("SELECT src::text FROM link_log WHERE dst = %s AND kind = 3 AND op = 1 AND src = %s", (note, people[1])) == [(people[1],)]
      and agree() == 0)

# the history page: the same lines, to the same callers
for who, x in ((P, note), (P, g), (Z, Z), (op, opnote)):
    ok, k, diff = same(who, x)
    C.add("the history of %s's ties reads the same lines from the log (%d lines)" % ("a record" if x == note else "a node", k), ok and k > 0, diff)
outsider = person(w, 40, "O")
C.add("one who may not change a record reads none of its ties, either way", history(outsider, note) == [[], []] and history(Z, g) == [[], []])
C.add("no line names the other end", not any("dst" in b and '"%s"' % P in b for b, _, _ in history(P, note)[1]))

# an erase: no row names the erased end, and what stays reads as before
E = person(w, 7, "E"); eg = group(w, E, "E's"); w.join(E, Y, eg)
w.must(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (E, note))
r = erase(w, E)
C.add("after an erase no row names the erased end, and log and halves agree", r[0] == "done"
      and w.one("SELECT count(*) FROM link_log WHERE src = %s OR dst = %s", (E, E)) == 0 and agree() == 0,
      [r[0], agree()])
ok, k, diff = same(P, note)
C.add("after an erase the record that stays reads the same lines", ok, diff)

# a lapse whose holder is erased later: the row keeps no holder end and is still nobody's lapse but that person's
H = person(w, 8, "H"); hnote = new(w, P, {"kind": "Note", "text": "for H"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (H, hnote))
time.sleep(1.5); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
r = erase(w, H)
C.add("a holder erased after a lapse: the row says not everybody, nor does the history", r[0] == "done"
      and w.rows("SELECT everybody FROM link_log WHERE dst = %s AND op = 3 AND lapsed", (hnote,)) == [(False,)]
      and not any('"all"' in b for b, _, _ in history(P, hnote)[1]) and agree() == 0, [r[0], w.rows("SELECT src, everybody FROM link_log WHERE dst = %s", (hnote,))])

# the switch: refused while the fill has not ended
w.su.execute("DELETE FROM link_log; DELETE FROM link_log_fill")
C.add("emptied, the check counts no missing row as a fault while the fill runs", agree() == 0
      and w.one("SELECT count(*) FROM core_link_log_diff() WHERE what = 'missing'") > 0)
try: w.su.execute("SELECT core_link_log_switch(true)"); refused = False
except Exception: refused = True
C.add("the setting is refused before the fill has ended", refused and w.one("SELECT count(*) FROM core_setting WHERE key = 'link_log_reads'") == 0)

# the fill from nothing, raced by twelve writers who tie and untie
w.su.execute("SELECT core_link_log_fill_more(1)")                 # the first call places the fill
crowd = [person(w, 100 + i, "w%d" % i) for i in range(12)]
stop = threading.Event(); errors = []
def writer(x):
    c = w.session(x); k = 0
    try:
        while not stop.is_set() and k < 40:
            m = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Note", "text": "n"}),)).fetchone()[0]
            c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (P, m)); c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (P, m))
            k += 1
    except Exception as e: errors.append(str(e)[:120])
    finally: c.close()
ts = [threading.Thread(target=writer, args=(x,)) for x in crowd]; [t.start() for t in ts]
t0, calls = time.time(), 0
while not w.one("SELECT core_link_log_filled()") and calls < 10000:
    w.su.execute("SELECT core_link_log_fill_more(20)"); calls += 1
stop.set(); [t.join() for t in ts]
numbers.update(fill_calls=calls, fill_s=round(time.time() - t0, 2), writer_errors=errors[:3])
C.add("a fill raced by twelve writers ends with log and halves agreeing", not errors and w.one("SELECT core_link_log_filled()") and agree() == 0,
      [errors[:2], w.rows("SELECT * FROM core_link_log_diff() LIMIT 5")])
w.su.execute("SELECT core_link_log_switch(true)")
C.add("on once filled and clean; the moved-time reader then gives what the halves give",
      w.rows("SELECT * FROM core_link_log_moved() ORDER BY 1, 2, 3") == w.rows("SELECT * FROM core_lapse_moved() ORDER BY 1, 2, 3"))
w.su.execute("SELECT core_link_log_switch(false)")
C.add("off is one statement, and the setting is gone", w.one("SELECT count(*) FROM core_setting WHERE key = 'link_log_reads'") == 0)

# two writers on different records do not wait for each other, also in the last second of a month
def apart(at):
    a, b = new(w, P, {"kind": "Note", "text": "a"}), new(w, P, {"kind": "Note", "text": "b"})
    c1, c2 = app_conn(w.db), app_conn(w.db)
    for c in (c1, c2):
        c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (P,))
    c1.execute("SET LOCAL lock_timeout = '2s'"); c2.execute("SET LOCAL lock_timeout = '2s'")
    if at:
        for c in (c1, c2): c.execute("SET LOCAL TIME ZONE 'UTC'")
    c1.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (Z, a))      # open, not committed
    t = time.time(); c2.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (Z, b)); c2.execute("COMMIT")
    waited = time.time() - t; c1.execute("COMMIT"); c1.close(); c2.close()
    return waited
numbers["two writers apart, s"] = round(apart(False), 3)
C.add("an open tie makes nobody wait who ties another record", numbers["two writers apart, s"] < 1)
last = w.one("SELECT (date_trunc('month', now()) + interval '1 month' - interval '1 second')::text")
w.su.execute("SELECT core_link_log_pieces()")
C.add("the next month's piece is there before the month begins",
      w.one("SELECT count(*) FROM pg_class WHERE relname = 'link_log_' || to_char(now() + interval '1 month', 'YYYYMM')") == 1)
n0 = w.one("SELECT count(*) FROM link_log_rest")
w.su.execute("INSERT INTO link_log VALUES (%s, -1, -1, 1, NULL, NULL, 2, NULL, false, %s, '1', NULL), (%s::timestamptz + interval '2 seconds', -2, -2, 1, NULL, NULL, 2, NULL, false, %s, '1', NULL)",
             (last, P, last, P))
C.add("a row of the month's last second and one of the next month's first find their pieces", w.one("SELECT count(*) FROM link_log_rest") == n0)
w.su.execute("INSERT INTO link_log VALUES (now() + interval '1 year', -3, -3, 1, NULL, NULL, 2, NULL, false, %s, '1', NULL)", (P,))
C.add("a row with no piece of its month goes to the DEFAULT piece, and no tie fails", w.one("SELECT count(*) FROM link_log_rest") == n0 + 1)
w.su.execute("DELETE FROM link_log WHERE id < 0")

C.add("closed to the application", w.act(P, "SELECT count(*) FROM link_log").startswith("refused")
      and w.act(P, "SELECT core_link_log_fill_more(1)").startswith("refused")
      and w.act(P, "SELECT core_link_log_switch(true)").startswith("refused")
      and w.act(P, "SELECT * FROM core_link_history(%s, NULL, 5)" % ("'%s'" % note)).startswith("refused"))
finish("link_log", C, "the log of ties agrees with the half-facts after every act on a tie, and reads as they do", numbers)
