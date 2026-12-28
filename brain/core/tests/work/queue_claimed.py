"""queue_open holds rows only for queues somebody has claimed from (work/queue.sql, queue_claimed): filing into a folder writes nothing there.
  1 filing into a Collection nobody claims from makes no row
  2 a queue claimed for the first time finds every item filed before that claim, and no done one
  3 two first claims at once lose none and take none twice
  4 a filing that commits while a first claim waits on the queue is not lost
  5 the made table's check is 0 throughout
python3 core/tests/work/queue_claimed.py"""
import json, threading
from lib import *

w = World("core_queue_claimed"); C = Checks(); J = json.dumps
A = w.person(7301, J({"kind": "Person", "name": "anna"}))
rows = lambda q: w.one("SELECT count(*) FROM queue_open WHERE queue = %s", (q,))
check = lambda: w.one("SELECT core_queue_open_check()")

def queue_with(n, done=0):
    q = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Collection", "name": "q"}),))[0][0]
    items = []
    for i in range(n):
        x = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Work", "i": i}),))[0][0]
        w.run(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, q)); items.append(x)
    for x in items[:done]:   # done before any claim: a result is there
        w.run_owner(A, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'queue')", (x, J({"op": "done", "result": {}})))
    return q, items

def drain(q, c=None):
    got = []
    while True:
        r = (c.execute("SELECT item::text FROM core_claim(%s, 600)", (q,)).fetchall() if c else w.run(A, "SELECT item::text FROM core_claim(%s, 600)", (q,)))
        if not r: return got
        got.append(r[0][0])

# 1 a folder
Q1, I1 = queue_with(30, done=5)
C.add("1 filing 30 records into a Collection nobody claims from makes no row", rows(Q1) == 0 and w.one("SELECT count(*) FROM queue_claimed") == 0, rows(Q1))
C.add("5 check 0 before any claim", check() == 0, check())

# 2 the first claim finds every item filed before it
got = drain(Q1)
C.add("2 the first claim finds every open item filed before it (25 of 30, the 5 done left out)", sorted(got) == sorted(I1[5:]), (len(got), len(set(got))))
C.add("2 the queue is marked once", w.one("SELECT count(*) FROM queue_claimed WHERE queue = %s", (Q1,)) == 1)
x = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Work", "late": True}),))[0][0]
w.run(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, Q1))
C.add("2 a filing after the first claim makes its row at once", w.one("SELECT count(*) FROM queue_open WHERE queue = %s AND item = %s", (Q1, x)) == 1)
C.add("5 check 0 after the first claim", check() == 0, check())

# 3 two first claims at once
Q3, I3 = queue_with(20)
c1, c2 = w.session(A), w.session(A); res = {}
def first(name, c):
    try:
        with c.transaction():
            r = c.execute("SELECT item::text FROM core_claim(%s, 600)", (Q3,)).fetchall(); res[name] = [x[0] for x in r]
    except Exception as e: res[name] = "error: %s" % e
ts = [threading.Thread(target=first, args=(n, c)) for n, c in (("a", c1), ("b", c2))]
[t.start() for t in ts]; [t.join(60) for t in ts]
both = (res.get("a") or []) + (res.get("b") or [])
rest = drain(Q3)
C.add("3 two first claims at once: each takes one item, not the same one", isinstance(res.get("a"), list) and isinstance(res.get("b"), list)
      and len(both) == 2 and len(set(both)) == 2, res)
C.add("3 ...and with them every one of the 20 is claimed exactly once", sorted(both + rest) == sorted(I3), (len(both), len(rest), len(set(both + rest))))
C.add("5 check 0 after two first claims", check() == 0, check())

# 4 a filing that commits while the first claim waits on the queue
Q4, I4 = queue_with(3)
late = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Work", "during": True}),))[0][0]
f = w.session(A); f.execute("BEGIN"); f.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (late, Q4))   # holds the queue's KEY SHARE
c4 = w.session(A); out = {}
def claim4():
    try:
        with c4.transaction(): out["got"] = [x[0] for x in c4.execute("SELECT item::text FROM core_claim(%s, 600)", (Q4,)).fetchall()]
    except Exception as e: out["got"] = "error: %s" % e
t = threading.Thread(target=claim4); t.start(); t.join(2)
waited = t.is_alive()
f.execute("COMMIT"); t.join(60)
rest4 = drain(Q4)
C.add("4 the first claim waits for a filing into its queue that is not committed yet", waited, out)
C.add("4 ...and the item that filing brought is not lost", sorted((out.get("got") or []) + rest4) == sorted(I4 + [late]), (out, rest4))
C.add("5 check 0 at the end", check() == 0, check())
finish("queue_claimed", C, "queue_open only for claimed queues: %d rows for a folder of 30" % rows(Q1) if False else "queue_open only for claimed queues")
