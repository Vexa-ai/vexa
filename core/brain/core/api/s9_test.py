"""core/api/s9_test.py · S9: the search index's 256 lock buckets under large concurrent batches.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/api/s9_test.py
Two batches that grant the same 300 nodes in opposite orders run at once, five times: each answers 200, or 503 "retry" (a
deadlock the database broke), never 500. Then one 5,000-node batch runs while single creates are timed: their p50/p95 are printed.
"""
import os, sys, threading, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import call, token, Checks
C = Checks()
a = str(uuid.uuid4()); ta = token(a); call("POST", "/v1/node", {"id": a, "body": {"kind": "Person"}}, tok=ta)
b = str(uuid.uuid4()); tb = token(b); call("POST", "/v1/node", {"id": b, "body": {"kind": "Person"}}, tok=tb)
ids = [r["id"] for r in call("POST", "/v1/batch", {"ops": [{"op": "node", "body": {"kind": "Note", "t": "word%d" % i}} for i in range(300)]}, tok=ta)[1]["results"]]
statuses = []
for _rnd in range(5):
    holders = [str(uuid.uuid4()) for _ in range(2)]
    for h in holders: call("POST", "/v1/node", {"id": h, "body": {"kind": "Person"}}, tok=token(h))
    out = []
    def go(order, h, out=out):
        out.append(call("POST", "/v1/batch", {"ops": [{"op": "link", "src": h, "dst": n, "kind": "see"} for n in order]}, tok=ta)[0])
    t1 = threading.Thread(target=go, args=(ids, holders[0])); t2 = threading.Thread(target=go, args=(ids[::-1], holders[1]))
    t1.start(); t2.start(); t1.join(60); t2.join(60); statuses += out
C.add("S9 two 300-grant batches in opposite orders, 5 rounds: every answer 200 or 503 (retryable), never 500", all(s in (200, 503) for s in statuses) and len(statuses) == 10, statuses)
lat, stop = [], threading.Event()
def singles():
    while not stop.is_set():
        t = time.perf_counter(); call("POST", "/v1/node", {"body": {"kind": "Note"}}, tok=tb); lat.append((time.perf_counter() - t) * 1000)
base = []
for _ in range(30):
    t = time.perf_counter(); call("POST", "/v1/node", {"body": {"kind": "Note"}}, tok=tb); base.append((time.perf_counter() - t) * 1000)
th = threading.Thread(target=singles); th.start()
t0 = time.perf_counter()
st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "body": {"kind": "Note", "t": "bulk%d" % i}} for i in range(5000)]}, tok=ta)
big_s = time.perf_counter() - t0; stop.set(); th.join(30)
lat.sort(); base.sort()
p = lambda v, q: v[min(len(v) - 1, int(len(v) * q))] if v else None
print("S9 numbers: a 5,000-node batch took %.1f s (status %s); %d single creates meanwhile: p50 %.1f ms p95 %.1f ms (alone: p50 %.1f ms p95 %.1f ms)"
      % (big_s, st, len(lat), p(lat, .5) or 0, p(lat, .95) or 0, p(base, .5), p(base, .95)))
C.add("S9 the 5,000-node batch lands (or is refused by the 30 s bound with 503), and single creates went on beside it", st in (200, 503) and len(lat) > 0, (st, len(lat)))
C.done("s9")
