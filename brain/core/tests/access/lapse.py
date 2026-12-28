"""A right that runs out gives nothing from that moment and its row stays, with its end; the end is on the record of both ends, once.
No row changes when a time passes, so nothing is written at that moment: the worker's clock writes it at its next turn."""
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

# rights whose time passes with nothing written since the clock's last mark, for a worker that has just started, and for two workers at once
import threading
def turns(k):
    """what k workers starting at one moment write, each on a connection of its own"""
    got, gate = [], threading.Barrier(k)
    def work():
        with As(app_conn(w.db), WK) as c:
            c.execute("SELECT 1"); gate.wait(); got.append(c.execute("SELECT lapsed FROM core_lapse_due(500)").fetchone()[0])
    ts = [threading.Thread(target=work) for _ in range(k)]
    for t in ts: t.start()
    for t in ts: t.join()
    return got

quiet, sooner = new(w, P, {"kind": "Note", "text": "ends in silence"}), new(w, P, {"kind": "Note", "text": "ends first"})
many = [new(w, P, {"kind": "Note", "text": "one of many"}) for _ in range(30)]
w.must(P, give, (Y, quiet, "4 seconds")); w.must(P, give, (Y, sooner, "2 seconds"))
for n in many: w.must(P, give, (Y, n, "4 seconds"))
time.sleep(2.2); C.add("the clock marks the first end", clock() == 1 and [r[0] for r in told(sooner)] == [SEE])
last = w.one("SELECT max(seq) FROM fact"); seen = w.may(Y, quiet)
time.sleep(3)
C.add("nothing was written meanwhile, and the right no longer lets in", w.one("SELECT max(seq) FROM fact") == last and seen and not w.may(Y, quiet) and told(quiet) == [])
got = turns(2)
while sum(got) < 31 and len(got) < 6: got += turns(2)
C.add("two workers that have just started write each such end once", sum(got) == 31 and all(len(told(n)) == 1 for n in many + [quiet]), got)
C.add("and once: nothing is left for the next", turns(2) == [0, 0])

# ---- a right whose time is up gives nothing from that moment; its row stays, and the same right can be given again
P2 = person(w, 12, "P2"); Z2 = person(w, 13, "Z2"); M = person(w, 14, "a member"); G = group(w, P2, "a group"); w.join(P2, M, G)
note, seen, team = (new(w, P2, {"kind": "Note", "text": t}) for t in ("change", "see", "for the group"))
until = lambda who, n, kind: w.must(P2, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() + interval '1 second')", (who, n, kind))
until(Z2, note, CHANGE); until(Z2, seen, SEE); until(G, team, CHANGE)
reads = lambda who, n: len(w.run(who, "SELECT 1 FROM node WHERE id = %s", (n,)))
C.add("while they run, they hold", w.may(Z2, note, CHANGE) and reads(Z2, seen) == 1 and w.may(M, team, CHANGE))
time.sleep(1.5)
C.add("then the holder neither changes nor sees", not w.may(Z2, note, CHANGE) and not w.may(Z2, note) and not w.may(Z2, seen))
C.add("nor does a member of a group that held one", not w.may(M, team, CHANGE) and not w.may(M, team))
C.add("the walls say the same", (reads(Z2, note), reads(Z2, seen), reads(M, team)) == (0, 0, 0))
r = w.act(Z2, "UPDATE node SET body = 'x', rev = 2 WHERE id = %s", (note,))
C.add("an edit changes nothing", w.one("SELECT rev FROM node WHERE id = %s", (note,)) == 1, r)
r = w.act(Z2, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (M, note)); C.add("and the holder gives nobody a right", r != "done", r)
C.add("the rows stay, with their end", w.one("SELECT count(*) FROM link WHERE until <= now() AND src IN (%s, %s)", (Z2, G)) == 3)
r = w.act(P2, "UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s", (Z2, note))
C.add("the owner gives the same right again", r == "done" and w.may(Z2, note, CHANGE), r)

finish("lapse", C, "a right that runs out gives nothing at once, and is on the record of both ends once the clock has run", numbers,
       "one fresh database; end times one second ahead; the clock called as the running service calls it")
