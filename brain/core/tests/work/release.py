"""core_release (core/sql/work/queue.sql): the claimer gives back an item it claimed and has
not started, so a stopping worker strands none for the lease's hour.
  1 given back by its claimer: true; the item is claimable again at once (by the claimer or another worker who may change it), and
    the given-back lease cannot finish it;
  2 only the claimer's own live lease: another worker presenting the RIGHT lease id, a forged lease, a lease that ran out and a done
    item each answer false and write nothing; a caller who may not change the item is refused (no such item), as core_done;
  3 given back twice: the second answers false and writes nothing;
  4 the claim order is unchanged: the given-back item is the queue's first again (seq), before items queued after it.
Acts run as core_app with core.caller set (as brain-api sets it)."""
import time
from lib import *

C = Checks()
DB = "core_release"
w = World(DB)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
W = w.person(2, "worker"); W2 = w.person(3, "second worker"); V = w.person(4, "viewer")
CLAIM = "SELECT item::text, lease::text FROM core_claim(%s, %s)"
DONE = "SELECT core_done(%s, %s, '{}'::jsonb)"
REL = "SELECT core_release(%s, %s)"
facts = lambda i: w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'queue'", (i,))

Q = w.node(W, 103, "queue")
its = []
for k in range(4):
    x = w.node(W, 110 + k, "item %d" % k); w.link(W, x, Q, IN); its.append(x)
its = [r[0] for r in w.rows("SELECT id::text FROM node WHERE id = ANY(%s::uuid[]) ORDER BY seq", (its,))]
w.link(W, V, Q, SEE); [w.link(W, V, i, SEE) for i in its]                   # V sees, may change none
w.link(W, W2, Q, CHANGE); [w.link(W, W2, i, CHANGE) for i in its]          # W2 may change every item

a = w.run(W, CLAIM, (Q, 3600))[0]
C.add("setup: the first item is claimed with an hour's lease", a[0] == its[0], a)
n0 = facts(a[0])
C.add("2 another worker with the RIGHT lease id cannot give it back (false, nothing written)", w.run(W2, REL, a)[0][0] is False and facts(a[0]) == n0)
C.add("2 a forged lease answers false, nothing written", w.run(W, REL, (a[0], fid(999)))[0][0] is False and facts(a[0]) == n0)
C.refused("2 a caller who may not change the item: no such item", lambda: w.run(V, REL, a), "no such item")
C.add("1 its claimer gives it back: true, its lease gone, nothing written (a lease is no fact)", w.run(W, REL, a)[0][0] is True and facts(a[0]) == n0
      and w.one("SELECT count(*) FROM queue_open WHERE item = %s AND lease IS NOT NULL", (a[0],)) == 0)
C.add("3 given back twice: false, nothing written", w.run(W, REL, a)[0][0] is False and facts(a[0]) == n0)
C.refused("1 the given-back lease cannot finish the item", lambda: w.run(W, DONE, a), "not the item's live lease")
b = w.run(W2, CLAIM, (Q, 3600))[0]
C.add("1+4 claimable at once, by another worker, and first in the queue's order again", b[0] == its[0], (b, its[0]))
w.run(W2, DONE, b)
C.add("2 a done item: false, nothing written", w.run(W2, REL, b)[0][0] is False)

c = w.run(W, CLAIM, (Q, 1))[0]; time.sleep(1.3)
n1 = facts(c[0])
C.add("2 a lease that ran out answers false, nothing written", w.run(W, REL, c)[0][0] is False and facts(c[0]) == n1)
d = w.run(W2, CLAIM, (Q, 3600))[0]; e = w.run(W2, CLAIM, (Q, 3600))[0]
C.add("setup: the expired item is claimed again, then the next", d[0] == its[1] and e[0] == its[2], (d, e))
w.run(W2, REL, d)
f = w.run(W, CLAIM, (Q, 3600))[0]
C.add("4 a given-back item comes before items after it in the queue's order", f[0] == its[1], (f, its))
C.add("2 after it is claimed again, the old lease answers false", w.run(W2, REL, d)[0][0] is False)
finish("release", C, "core_release: the claimer gives back an unstarted item; only its own live lease; claimable at once")
