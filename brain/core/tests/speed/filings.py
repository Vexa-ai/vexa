"""filings.py · how many writes a second file new records, by the number of writers. A measurement, not a check.

  python3 filings.py [seconds per point]        prints one line of JSON
Each write makes three records of a page of text and files them into one of 50 collections that already hold content, each seen by ten people.
"""
import json, os, random, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import World, ALL

SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 8
w = World("speed_filings"); su = w.su
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
U = w.person(2); SEERS = [w.person(10 + i) for i in range(10)]
LOCKS = su.execute("SELECT count(*) FROM pg_proc WHERE proname = 'core_write_locks'").fetchone()[0]
WORDS = ["w%d" % i for i in range(3000)]
def body(r, kind="Note"): return json.dumps({"kind": kind, "text": " ".join(r.choices(WORDS, k=200))})
def make(c, b): return str(c.execute("SELECT core_node_new(%s)", (b,)).fetchone()[0])
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
s = w.session(U); r0 = random.Random(1); spaces = []
for _ in range(50):
    s.execute("BEGIN"); k = make(s, body(r0, "Collection")); s.execute(LINK, (make(s, body(r0)), k, 5)); spaces.append(k)
    for p in SEERS: s.execute(LINK, (p, k, 2))
    s.execute("COMMIT")
out = {"locks": "shared" if LOCKS else "alone"}
for writers in (1, 4, 12):
    took, stop = [], time.monotonic() + SECS
    def go(i):
        c, r = w.session(U), random.Random(i)
        while time.monotonic() < stop:
            k = r.choice(spaces); bs = [body(r) for _ in range(3)]; t = time.perf_counter()
            c.execute("BEGIN")
            if LOCKS: c.execute("SELECT core_write_locks(%s, false)", (json.dumps([{"kind": 5, "dst": k}]),))
            else: c.execute("SELECT core_kind_locks('{5}', NULL)")
            for b in bs: c.execute(LINK, (make(c, b), k, 5))
            c.execute("COMMIT"); took.append((time.perf_counter() - t) * 1000)
        c.close()
    ts = [threading.Thread(target=go, args=(i,)) for i in range(writers)]; [t.start() for t in ts]; [t.join() for t in ts]
    took.sort(); out["%d writers" % writers] = {"writes_per_s": round(len(took) / SECS, 1), "p50_ms": round(took[len(took) // 2], 1), "p95_ms": round(took[int(len(took) * .95)], 1)}
print(json.dumps(out))
