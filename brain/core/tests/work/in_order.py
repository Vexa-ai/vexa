"""Work claimed in order, and a lease its claimer renews (core/sql/work/queue.sql).
  1 what has the same "order" goes one after the other, in the queue's order, and the rest beside it; core_claim knows nothing of it
  2 an earlier item holds the later ones while it is leased, given back or not the caller's to change, until it is done
  3 forty items of eight orders and six workers at once: each done once, and never two of one order at the same moment
  4 a renewal moves the end of the caller's own live lease, never back, and writes nothing into the change record
  5 it is refused as finishing is: another's lease, one that ran out, one given back, work that is done
  6 a claim costs an index range: a thousand items that wait for one do not slow the next one down much"""
import json, os, sys, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

C = Checks(); J = json.dumps; DB = "core_in_order"; w = World(DB)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ANNA, BEN = w.person(2, "anna"), w.person(3, "ben")
def queue():
    q = w.run(ANNA, "SELECT core_node_new(%s)::text", (J({"kind": "Queue"}),))[0][0]; w.link(ANNA, BEN, q, SEE); return q
def work(q, order=None, by=ANNA, **more):
    x = w.run(by, "SELECT core_node_new(%s)::text", (J(dict({"kind": "Work"}, **({} if order is None else {"order": order}), **more)),))[0][0]
    if by != ANNA: w.link(by, ANNA, x, CHANGE)
    w.link(ANNA, x, q, IN); return x
def claim(q, by=ANNA, how="core_claim_in_order", secs=60): return (w.run(by, "SELECT item::text, lease::text, until FROM %s(%%s, %%s)" % how, (q, secs)) or [(None, None, None)])[0]
def done(x, by=ANNA): w.run(by, "SELECT core_done(%s, %s, '{}'::jsonb)", (x[0], x[1]))
def refused(sql, args, by=ANNA):
    try: w.run(by, sql, args); return None
    except psycopg.Error as e: return e.sqlstate

# 1
q = queue(); a1, a2, b1, free, tick, a3 = work(q, "a"), work(q, "a"), work(q, "b"), work(q), work(q, "b", trigger="every/60/1"), work(q, "a")
first = [claim(q) for _ in range(4)]
C.add("1 the first of each order and what has none", [x[0] for x in first] == [a1, b1, free, None], first)
done(first[0]); second = claim(q); C.add("1 the next of an order when the one before is done", second[0] == a2, second)
done(first[1]); third = claim(q); C.add("1 a schedule's item comes after an event's of its order", third[0] == tick, third)
done(second); C.add("1 and so on to the last", claim(q)[0] == a3)
q = queue(); xs = [work(q, "a") for _ in range(3)]
C.add("1 core_claim takes them side by side, as before", [claim(q, how="core_claim")[0] for _ in range(3)] == xs)
q = queue(); xs = [work(q, 5), work(q, 5), work(q, ""), work(q, "x" * 80 + "1"), work(q, "x" * 80 + "2")]
C.add("1 an order is a text, and counts by its first 80 characters", [claim(q)[0] for _ in range(5)] == xs[:4] + [None])

# 2
q = queue(); x, y = work(q, "a"), work(q, "a"); l = claim(q)
C.add("2 leased: the later one waits", claim(q)[0] is None)
C.add("2 given back: the earlier one comes first again", w.run(ANNA, "SELECT core_release(%s, %s)", l[:2])[0][0] is True and claim(q)[0] == x)
q = queue(); x, y = work(q, "a"), work(q, "a"); w.link(ANNA, BEN, y, CHANGE)
C.add("2 not yours to change: it still holds yours", claim(q, BEN)[0] is None and claim(q)[0] == x)

# 3
q = queue(); todo = {work(q, "o%d" % (i % 8)): "o%d" % (i % 8) for i in range(40)}; busy, both, did, lock = {}, [], [], threading.Lock(); stop = time.time() + 60
def worker():
    c = app_conn(DB)
    def ask(sql, args):
        with c.transaction(): c.execute("SELECT set_config('core.caller', %s, true)", (ANNA,)); return c.execute(sql, args).fetchall()
    while time.time() < stop and len(did) < 40:
        r = ask("SELECT item::text, lease::text FROM core_claim_in_order(%s, 60)", (q,))
        if not r: time.sleep(.005); continue
        o = todo[r[0][0]]
        with lock: both.extend([o] if busy.get(o) else []); busy[o] = True
        time.sleep(.01)
        with lock: busy[o] = False
        ask("SELECT core_done(%s, %s, '{}'::jsonb)", r[0])
        with lock: did.append(r[0][0])
    c.close()
ts = [threading.Thread(target=worker) for _ in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]
C.add("3 each done once, no two of one order at a time", sorted(did) == sorted(todo) and not both, (len(did), both))
C.add("3 each order in its own order", all([x for x in did if todo[x] == o] == [x for x in todo if todo[x] == o] for o in set(todo.values())))

# 4
RENEW = "SELECT core_renew(%s, %s, %s)"
q = queue(); x = work(q); l = claim(q, secs=2); facts = w.one("SELECT count(*) FROM fact"); u = w.run(ANNA, RENEW, (l[0], l[1], 600))[0][0]
C.add("4 the end moves on", 590 < (u - l[2]).total_seconds() < 610, (l[2], u))
C.add("4 never back", w.run(ANNA, RENEW, (l[0], l[1], 1))[0][0] == u)
C.add("4 no fact", w.one("SELECT count(*) FROM fact") == facts)
time.sleep(2.2); C.add("4 the lease lives past its first end: nobody else claims, and it can be finished", claim(q)[0] is None and refused("SELECT core_done(%s, %s, '{}'::jsonb)", l[:2]) is None)

# 5
C.add("5 work that is done", refused(RENEW, (l[0], l[1], 60)) == "23514")
q = queue(); x = work(q); w.link(ANNA, BEN, x, CHANGE); l = claim(q, secs=1)
C.add("5 another's lease", refused(RENEW, (l[0], l[1], 60), BEN) == "23514")
time.sleep(1.1); C.add("5 one that ran out", refused(RENEW, (l[0], l[1], 60)) == "23514")
l = claim(q); w.run(ANNA, RENEW, (l[0], l[1], 600)); w.run(ANNA, "SELECT core_release(%s, %s)", l[:2])
C.add("5 one given back, renewed before", refused(RENEW, (l[0], l[1], 60)) == "23514" and claim(q, BEN)[0] == x)
C.add("5 the item is not the caller's to change", refused(RENEW, (work(queue()), l[1], 60), BEN) == "42501")

# 6
q = queue(); work(q, "long"); claim(q)
for _ in range(1000): work(q, "long")
free = work(q); t = time.time(); got = claim(q); ms = (time.time() - t) * 1000
C.add("6 past a thousand that wait: %d ms" % ms, got[0] == free and ms < 250, ms)
finish("in_order", C, "work with one order is done one after the other, and a claimer may keep what it works on")
