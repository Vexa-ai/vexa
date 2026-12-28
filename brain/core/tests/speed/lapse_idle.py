"""The search for rights that ran out (core_lapse_due) runs beside every kind of write, so it must cost the same in a small brain and a large one.
  1 with 60,000 facts more, and statistics from before them, a turn in which nothing ran out reads no table of facts whole and about as many rows
  2 a right that ran out is still found, and written once
  3 the worker asks at a known end at once, and after a write no sooner than CLOCK_S after its last look, however many writes there are"""
import json, sys, threading, time, types
from lib import *
sys.path[:0] = [REPO]
from core.api.runs import upkeep

w = World("core_lapse_idle"); C = Checks(); J = json.dumps; su = w.su
bootstrap("core_lapse_idle", "operator@example.test")   # the worker's identity hangs from the first operator, as at install
A, B2 = (w.person(n, J({"kind": "Person", "name": x})) for n, x in ((1, "anna"), (2, "bo"))); w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
notes = [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Note')::text)::text FROM generate_series(1, 60)")]


def turn():
    """(rights written, whole reads of fact, rows read of it) by one call, on a new session, so that its plan is made now"""
    c = app_conn(w.db)
    try:
        with c.transaction():
            c.execute("SELECT set_config('core.caller', %s, true)", (K,)); n = c.execute("SELECT lapsed FROM core_lapse_due(500)").fetchone()[0]
            s = c.execute("SELECT seq_scan, seq_tup_read + coalesce(idx_tup_fetch, 0) FROM pg_stat_xact_user_tables WHERE relname = 'fact' AND schemaname = 'public'").fetchone()
        return n, s[0], s[1]
    finally: c.close()


for n in notes[:30]: w.must(A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (B2, n))
time.sleep(1.5); first = turn(); su.execute("ANALYZE"); small = turn()
su.execute("SET session_replication_role = replica"); su.execute("INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('side', 'dst', 'lapsed', true, 'kind', 9, 'n', g), 'made', %s FROM generate_series(1, 60000) g", (notes[59], A)); su.execute("SET session_replication_role = origin")
large = turn()
C.add("2 thirty rights that ran out are written", first[0] == 30, first)
C.add("1 a turn with nothing to write reads no table whole, small or large, and about as many rows", small[0] == large[0] == 0 and small[1] == large[1] == 0 and large[2] <= 2 * small[2] + 50, (small, large))
w.must(A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (B2, notes[40])); time.sleep(1.5); again = (turn(), turn())
C.add("2 another one among 60,000 facts is written, once", again[0][0] == 1 and again[1][0] == 0 and again[0][1] == 0, again)

now, asked = [1000.0], []
real, upkeep.time = upkeep.time, types.SimpleNamespace(time=lambda: now[0], monotonic=lambda: now[0])
class Tx:
    def __enter__(s): return types.SimpleNamespace(execute=lambda q, a: types.SimpleNamespace(fetchone=lambda: (asked.append(now[0]) or 0, end[0] and types.SimpleNamespace(timestamp=lambda: end[0]))))
    def __exit__(s, *a): return False
tx, upkeep.transaction.tx = upkeep.transaction.tx, lambda who: Tx()
me = types.SimpleNamespace(lk=threading.Lock(), clock_named=True, clock_at=0.0, next_lapse=0.0, worker_id=lambda: K); end = [None]
for i in range(240): me.clock_named = True; upkeep.Upkeep.clock(me); now[0] += 0.25          # a minute with a write each tick
busy = list(asked); asked.clear(); me.clock_named = False; me.next_lapse = now[0] + 3.0
for i in range(40): upkeep.Upkeep.clock(me); now[0] += 0.25
upkeep.time, upkeep.transaction.tx = real, tx
C.add("3 a write at every tick: a look every 10 s", len(busy) == 6 and min(b - a for a, b in zip(busy, busy[1:])) >= 10, busy)
C.add("3 a known end is met at its time", len(asked) == 1 and 0 <= asked[0] - (1000.0 + 60 + 3) < 0.3, asked)
finish("lapse_idle", C, "the search for rights that ran out costs the same however many facts there are, and runs at most each 10 s beside writes", {}, "")
