"""A right that runs out is on the record of both ends, once. No row changes when a time passes, so nothing is written at that moment: the
worker's clock writes it at its next turn."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lapse")
P = person(w, 2, "P"); Z = person(w, 3, "Z"); WK = w.one("SELECT id::text FROM core_worker_id")
note = new(w, P, {"kind": "Note", "text": "P's note"})
for kind in (SEE, CHANGE): w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() + interval '1 second')", (Z, note, kind))
told = lambda n: w.rows("SELECT (body->>'kind')::int, by::text, (body->>'until')::timestamptz FROM fact WHERE node = %s AND source = 'core' AND body ? 'lapsed' ORDER BY 1", (n,))
clock = lambda: w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")[0][0]
C.add("before the end the clock writes nothing", clock() == 0 and told(note) == [])
time.sleep(1.5)
C.add("the clock counts both rights", clock() == 2)
ends = dict(w.rows("SELECT kind::int, until FROM link WHERE src = %s AND dst = %s", (Z, note)))
want = [(k, WK, ends[k]) for k in (SEE, CHANGE)]
C.add("each is on the record that was shared, by the worker, with its end time", told(note) == want, told(note))
C.add("and on the holder's", told(Z) == want, told(Z))
C.add("once: the next turn writes nothing", clock() == 0 and len(told(note)) == 2)
r = w.act(Z, "SELECT * FROM core_lapse_due(500)"); C.add("only the worker runs the clock", "refused" in r, r)

# a grant whose end passes before it is committed: the clock has gone past that end meanwhile, and writes it at the first turn after the commit
Y, X = person(w, 4, "Y"), person(w, 5, "X"); late = new(w, P, {"kind": "Note", "text": "shared in a long transaction"})
give = "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + %s)"
with As(app_conn(w.db), P) as slow:
    slow.execute(give, (Y, late, "1 second"))
    w.must(P, give, (X, note, "1.5 seconds")); time.sleep(2)
    C.add("a grant not yet committed is not seen, one that ends later is written", clock() == 1 and told(late) == [])
C.add("a grant committed after the clock passed its end is written then", clock() == 1 and [r[0] for r in told(late)] == [SEE], told(late))
C.add("and once", clock() == 0 and len(told(late)) == 1)

finish("lapse", C, "a right that runs out is on the record of both ends once the worker's clock has run", numbers,
       "one fresh database; end times one second ahead; the clock called as the running service calls it")
