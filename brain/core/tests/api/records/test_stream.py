"""Stream (events at read time), claim and done, over HTTP, with concurrent writers and workers.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/records/test_stream.py
Holds transactions open with psycopg as core_app (BRAIN_APP_DSN) to prove the cursor loses nothing a slow commit writes."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, threading, time, uuid
from urllib.parse import urlencode
import psycopg

C = client.Checks()
APP = os.environ.get("BRAIN_APP_DSN") or sys.exit("set BRAIN_APP_DSN to your own stand (no default)")


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def poll(tok, cur=None, nodes=None, wait=0, lim=100):
    q = {"wait": wait, "lim": lim}
    if cur: q["cursor"] = cur
    if nodes: q["nodes"] = ",".join(nodes)
    st, b = client.call("GET", "/v1/stream?" + urlencode(q), tok=tok)
    assert st == 200, b
    return b["events"], b["cursor"]


def drain(tok, cur, nodes=None, lim=100):
    out = []
    while True:
        ev, cur = poll(tok, cur, nodes, 0, lim); out += ev
        if not ev: return out, cur


O, to = person("Owen (stream test)"); V, tv = person("Vera (stream test)"); W, tw = person("Wes (stream test)")
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$a", "body": {"kind": "Note", "name": "A"}}, {"op": "node", "as": "$b", "body": {"kind": "Note", "name": "B"}},
                                         {"op": "link", "src": V, "dst": "$a", "kind": "see"}]}, tok=to)
A, B = r["results"][0]["id"], r["results"][1]["id"]

# ---- a viewer gets only what they may see ---------------------------------------------------------------------------------
_, cv = poll(tv)
for n in (A, B, A): client.call("POST", "/v1/fact", {"node": n, "body": {"n": n[-4:]}, "source": "stest"}, tok=to)
ev, cv = drain(tv, cv)
C.add("stream: the viewer gets the two facts on the shared node, none on the other", [e["node"] for e in ev] == [A, A] and all(e["source"] == "stest" for e in ev), ev)
ev_o, _ = drain(to, None)
C.add("stream: with no cursor it starts now (nothing old)", ev_o == [], ev_o)
def later(): time.sleep(1); client.call("POST", "/v1/fact", {"node": A, "body": {"late": 1}, "source": "stest"}, tok=to)
th = threading.Thread(target=later); _, cw = poll(tv); th.start(); t0 = time.time(); ev, cw = poll(tv, cw, wait=5); th.join()
C.add("stream: a long poll returns as soon as an event lands (%.1f s)" % (time.time() - t0), len(ev) == 1 and ev[0]["body"] == {"late": 1} and time.time() - t0 < 4.5, ev)
client.call("DELETE", "/v1/link", {"src": V, "dst": A, "kind": "see"}, tok=to)
client.call("POST", "/v1/fact", {"node": A, "body": {"after": "revoke"}, "source": "stest"}, tok=to)
ev, cw = drain(tv, cw)
C.add("stream: after the grant ends the viewer gets nothing on that node", not any(e["node"] == A for e in ev), ev)
ev, _ = poll(tv, nodes=[B])
C.add("stream: naming a hidden node gives nothing (no error that tells it exists)", ev == [])

# ---- the cursor's size does not grow with the node list (25 Nov): 300 nodes fit one URL ----------------
many = [A] + [str(uuid.uuid4()) for _ in range(299)]
_, cm = poll(tv, nodes=many)
C.add("stream: a cursor over 300 nodes stays small (%d chars)" % len(cm), len(cm) < 1000, len(cm))
st, b = client.call("GET", "/v1/stream?" + urlencode({"wait": 0, "lim": 100, "cursor": cm, "nodes": ",".join(many[:-1])}), tok=tv)
C.add("stream: the cursor is still bound to its node list (another list is refused)", st == 400, (st, b))
ev, cm = poll(tv, cm, many)
C.add("stream: the same 300-node list continues with its cursor", ev == [], ev)

# ---- no loss, no repeat: a slow transaction commits a lower id after a higher one ------------------------------------------
client.call("POST", "/v1/link", {"src": V, "dst": A, "kind": "see"}, tok=to)
_, cv = poll(tv, nodes=[A])
slow = psycopg.connect(APP); slow.execute("SELECT set_config('core.caller', %s, true)", (O,))
slow_id = slow.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"slow\": 1}', 'stest') RETURNING id", (A,)).fetchone()[0]
r = client.call("POST", "/v1/fact", {"node": A, "body": {"fast": 1}, "source": "stest"}, tok=to)[1]
ev1, cv = drain(tv, cv, [A])
C.add("stream: while an older transaction is open, the newer commit is held back (%d events)" % len(ev1), ev1 == [], ev1)
slow.commit(); slow.close()
ev2, cv = drain(tv, cv, [A])
C.add("stream: once it commits both come, in id order, the lower id included", [e["id"] for e in ev2] == sorted([slow_id, r["id"]]), (ev2, slow_id, r))

# many writers, a reader paging at the same time: every fact exactly once
_, cv = poll(tv, nodes=[A]); got = []; stop = threading.Event()
def reader():
    global cv
    while not stop.is_set():
        ev, cv = poll(tv, cv, [A], 0, 7); got.extend(e["id"] for e in ev)
def writer(i):
    for j in range(25): client.call("POST", "/v1/fact", {"node": A, "body": {"w": i, "j": j}, "source": "burst"}, tok=to)
rt = threading.Thread(target=reader); rt.start()
ws = [threading.Thread(target=writer, args=(i,)) for i in range(8)]; [w.start() for w in ws]; [w.join() for w in ws]
time.sleep(1); stop.set(); rt.join()
ev, cv = drain(tv, cv, [A], 7); got += [e["id"] for e in ev]
with psycopg.connect(APP) as c:
    c.execute("SELECT set_config('core.caller', %s, false)", (O,))
    want = [r[0] for r in c.execute("SELECT id FROM fact WHERE node = %s AND source = 'burst' ORDER BY id", (A,)).fetchall()]
C.add("stream: 200 facts from 8 writers, read in pages of 7 while written: each exactly once (%d read)" % len(got), sorted(got) == want and len(got) == len(set(got)) == 200, (len(got), len(set(got)), len(want)))

# a transaction that started before a window opened but held no xid and no snapshot then (read committed, between two
# statements) writes its fact later, with at = its start: the window's scan start must not pass over it (defect 20 Nov)
_, cv = poll(tv, nodes=[A])
idle = psycopg.connect(APP); idle.execute("SELECT set_config('core.caller', %s, true)", (O,))   # started, no xid, idle
time.sleep(0.3); ev0, cv = drain(tv, cv, [A])                                                       # a window opens now
idle_id = idle.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"idle\": 1}', 'stest') RETURNING id", (A,)).fetchone()[0]
idle.commit(); idle.close()
ev3, cv = drain(tv, cv, [A])
C.add("stream: a fact of a transaction idle (no xid) when the window opened is not lost", [e["id"] for e in ev3] == [idle_id], (ev3, idle_id))

# a transaction X that started first, took its xid AFTER an older-xid transaction H and committed before a window opened while
# H still runs: X's xid is above the window's start (H's xid), but X started before H, so before the window's scan time t
_, cv = poll(tv, nodes=[A]); drain(tv, cv, [A])
X = psycopg.connect(APP); X.execute("SELECT set_config('core.caller', %s, true)", (O,)); time.sleep(0.2)   # X starts first
Hc = psycopg.connect(APP); Hc.execute("SELECT set_config('core.caller', %s, true)", (O,))
h_id = Hc.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"H\": 1}', 'stest') RETURNING id", (A,)).fetchone()[0]
x_id = X.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"X\": 1}', 'stest') RETURNING id", (A,)).fetchone()[0]
X.commit(); X.close()
_, cv = poll(tv, nodes=[A])                                       # a window opens: lo = H's xid, t = H's start (X is gone)
Hc.commit(); Hc.close()
ev4, cv = drain(tv, cv, [A])
C.add("stream: a fact committed above the window's xid floor by a transaction older than t is not lost", sorted(e["id"] for e in ev4) == sorted([h_id, x_id]), (ev4, h_id, x_id))

# hammer: many writers (single facts, batches, transactions idle between statements) and readers paging small, many rounds
HW, HR, HROUNDS = int(os.environ.get("HAMMER_WRITERS", "24")), int(os.environ.get("HAMMER_READERS", "2")), int(os.environ.get("HAMMER_ROUNDS", "50"))
H = A                                                         # the node the viewer may see
miss = dup = total = 0; bad = []
for rnd in range(HROUNDS):
    tag = "h%d" % rnd; curs = [poll(tv, nodes=[H])[1] for _ in range(HR)]; gots = [[] for _ in range(HR)]; stop = threading.Event()
    wrote = []; lk = threading.Lock()
    def hreader(k, curs=curs, gots=gots, stop=stop):
        while not stop.is_set():
            ev, curs[k] = poll(tv, curs[k], [H], 0, 5); gots[k].extend(e["id"] for e in ev)
    def hwriter(i, tag=tag, lk=lk, wrote=wrote):
        mine = []
        for j in range(4):
            kind = (i + j) % 3
            if kind == 0:
                st, r = client.call("POST", "/v1/fact", {"node": H, "body": {"r": tag, "w": i, "j": j}, "source": tag}, tok=to)
                if st in (200, 201): mine.append(r["id"])
            elif kind == 1:
                with psycopg.connect(APP) as c:                       # idle between statements, then writes (no xid until the insert)
                    c.execute("SELECT set_config('core.caller', %s, true)", (O,)); time.sleep(0.02)
                    mine += [c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (H, json.dumps({"r": tag, "w": i, "j": j, "k": k}), tag)).fetchone()[0] for k in range(3)]
            else:
                with psycopg.connect(APP) as c:                       # savepoints, as the batched gate writes
                    c.execute("SELECT set_config('core.caller', %s, true)", (O,))
                    for k in range(3):
                        with c.transaction(): mine.append(c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (H, json.dumps({"r": tag, "k": k}), tag)).fetchone()[0])
        with lk: wrote.extend(mine)
    rts = [threading.Thread(target=hreader, args=(k,)) for k in range(HR)]; [t.start() for t in rts]
    ws = [threading.Thread(target=hwriter, args=(i,)) for i in range(HW)]; [w.start() for w in ws]; [w.join() for w in ws]
    time.sleep(0.5); stop.set(); [t.join() for t in rts]
    want = set(wrote); total += len(want)
    for k in range(HR):
        ev, curs[k] = drain(tv, curs[k], [H], 5); g = [x for x in gots[k] + [e["id"] for e in ev] if x in want]
        m, d = len(want - set(g)), len(g) - len(set(g)); miss += m; dup += d
        if m or d: bad.append((rnd, k, m, d))
print("hammer: %d rounds x %d writers, %d readers: %d facts, %d misses, %d duplicates (rounds with loss: %s)" % (HROUNDS, HW, HR, total, miss, dup, bad[:10]))
C.add("stream hammer: %d facts from %d writers over %d rounds, %d readers in pages of 5: %d missed, %d repeated" % (total, HW, HROUNDS, HR, miss, dup), miss == 0 and dup == 0, bad[:10])

# ---- claim and done -------------------------------------------------------------------------------------------------------
W2, tw2 = person("Wim (stream test)")
ops = [{"op": "node", "as": "$q", "body": {"kind": "Queue"}}, {"op": "link", "src": W, "dst": "$q", "kind": "change"}, {"op": "link", "src": W2, "dst": "$q", "kind": "change"}]
for i in range(20): ops += [{"op": "node", "as": "$i%d" % i, "body": {"kind": "Work", "n": i}}, {"op": "link", "src": "$i%d" % i, "dst": "$q", "kind": "in"}]
st, r = client.call("POST", "/v1/batch", {"ops": ops}, tok=to); Q = r["results"][0]["id"]
items = [x["id"] for o, x in zip(ops, r["results"], strict=False) if o["op"] == "node" and o["as"].startswith("$i")]
C.add("queue setup: a queue of 20 items, two workers holding change on it", st == 200 and len(items) == 20, r)
C.add("claim: a stranger cannot claim (404, like missing)", client.call("POST", "/v1/claim", {"queue": Q, "seconds": 60}, tok=tv)[0] == 404)

# one item, two workers at once: exactly one wins
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$q", "body": {"kind": "Queue"}}, {"op": "link", "src": W, "dst": "$q", "kind": "change"},
    {"op": "link", "src": W2, "dst": "$q", "kind": "change"}, {"op": "node", "as": "$x", "body": {"kind": "Work"}}, {"op": "link", "src": "$x", "dst": "$q", "kind": "in"}]}, tok=to)
Q1, X1 = r["results"][0]["id"], r["results"][3]["id"]
res = {}
def grab(tok, k): res[k] = client.call("POST", "/v1/claim", {"queue": Q1, "seconds": 30}, tok=tok)
ts = [threading.Thread(target=grab, args=(t, k)) for k, t in (("w", tw), ("w2", tw2))]; [t.start() for t in ts]; [t.join() for t in ts]
codes = sorted(v[0] for v in res.values())
C.add("claim: two workers on one item at once -> exactly one wins (200, 204)", codes == [200, 204], res)

# a worker dies mid-task: its lease runs out, the item is claimed again and done exactly once
st, a = client.call("POST", "/v1/claim", {"queue": Q, "seconds": 1}, tok=tw)
C.add("claim: a lease on the first item", st == 200 and a["item"] == sorted(items)[0], a)
st, b2 = client.call("POST", "/v1/claim", {"queue": Q, "seconds": 30}, tok=tw2)
C.add("claim: while it lives, the next worker gets the next item", st == 200 and b2["item"] == sorted(items)[1], b2)
time.sleep(1.5)
st, c2 = client.call("POST", "/v1/claim", {"queue": Q, "seconds": 30}, tok=tw2)
C.add("claim: after the lease runs out the first item is claimable again", st == 200 and c2["item"] == a["item"], c2)
C.add("done: the dead worker's old lease is refused (409)", client.call("POST", "/v1/done", {"item": a["item"], "lease": a["lease"], "result": {"by": "w"}}, tok=tw)[0] == 409)
C.add("done: the new holder finishes it", client.call("POST", "/v1/done", {"item": c2["item"], "lease": c2["lease"], "result": {"by": "w2"}}, tok=tw2)[0] == 200)
C.add("done: a second done -> 409", client.call("POST", "/v1/done", {"item": c2["item"], "lease": c2["lease"], "result": {}}, tok=tw2)[0] == 409)
client.call("POST", "/v1/done", {"item": b2["item"], "lease": b2["lease"], "result": {"by": "w2"}}, tok=tw2)

# four workers drain the rest: every item done exactly once
def work(tok):
    while True:
        st, x = client.call("POST", "/v1/claim", {"queue": Q, "seconds": 30}, tok=tok)
        if st != 200: return
        client.call("POST", "/v1/done", {"item": x["item"], "lease": x["lease"], "result": {"ok": 1}}, tok=tok)
ts = [threading.Thread(target=work, args=(t,)) for t in (tw, tw2, tw, tw2)]; [t.start() for t in ts]; [t.join() for t in ts]
with psycopg.connect(APP) as c:
    c.execute("SELECT set_config('core.caller', %s, false)", (O,))
    per = dict(c.execute("SELECT node::text, count(*) FROM fact WHERE node = ANY(%s::uuid[]) AND source = 'queue' AND body->>'op' = 'done' GROUP BY 1", (items,)).fetchall())
C.add("queue: 4 workers at once, all 20 items done, each exactly once", len(per) == 20 and set(per.values()) == {1}, per)
C.add("claim: an empty queue -> 204", client.call("POST", "/v1/claim", {"queue": Q, "seconds": 60}, tok=tw)[0] == 204)
st, n = client.call("GET", "/v1/node/" + items[5], tok=to)
C.add("done: the result is a fact on the item, stamped by the worker", st == 200 and any(f["source"] == "queue" and f["body"].get("op") == "done" and f["by"] in (W, W2) for f in n["facts"]), n.get("facts"))
C.done("stream")
