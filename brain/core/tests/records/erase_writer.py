"""An erase beside a writer that holds one search lock and then waits for a row of a record the erase takes ends both without a deadlock.
The writer's transaction takes the search lock a grant takes (search_grant: one of 256, by the tie's two ends), chosen among those the
erase will need, and then reads a record of the erased person FOR KEY SHARE, as a foreign key of its next write does; the erase starts
between the two. Done ROUNDS times; printed: how long the erase took and whether either was ended by the server."""
import os, threading, time
from lc import *

ROUNDS = int(os.environ.get("ROUNDS", "5"))
C = Checks(); numbers = {"erase s": [], "errors": []}
w, op = world("core_erase_writer")
BUCKETS = ("SELECT array_agg(DISTINCT hashtext(l.src::text || ':' || l.dst::text) & 255) FROM link l "
           "WHERE (l.src = %s OR l.dst = %s OR l.dst IN (SELECT c.node FROM core_creator c WHERE c.holder = %s)) AND l.kind IN (2, 3)")

for i in range(ROUNDS):
    X = person(w, 300 + i, "X%d" % i)
    notes = [new(w, X, {"kind": "Note", "text": "x %d" % k}) for k in range(20)]
    b = sorted(w.one(BUCKETS, (X, X, X)) or [0])[-1]   # the last the erase takes, when it takes them in order
    f = connect(w.db); f.execute("SET lock_timeout = '10s'")
    f.execute("BEGIN"); f.execute("SELECT pg_advisory_xact_lock(20261122, %s)", (b,))
    out = {}
    def erase():
        e = app_conn(w.db); e.execute("SELECT set_config('core.caller', %s, false)", (X,)); t = time.time()
        try: e.execute("SELECT core_erase_self(%s)", ("erase-writer:%d" % i,))
        except Exception as x: out["erase"] = str(x).split("\n")[0][:160]
        out["s"] = time.time() - t; e.close()
    th = threading.Thread(target=erase); th.start(); time.sleep(0.5)   # the erase has begun
    try: f.execute("SELECT 1 FROM node WHERE id = %s FOR KEY SHARE", (notes[0],)); f.execute("COMMIT")
    except Exception as x: out["writer"] = str(x).split("\n")[0][:160]; f.execute("ROLLBACK")
    f.close(); th.join()
    numbers["erase s"].append(round(out["s"], 3))
    if "erase" in out or "writer" in out: numbers["errors"].append({k: out[k] for k in ("erase", "writer") if k in out})

C.add("an erase beside a writer that holds a search lock and then reads a row of the erased ends, and the writer ends, %d of %d times"
      % (ROUNDS - len(numbers["errors"]), ROUNDS), not numbers["errors"], numbers["errors"][:3])
done = w.one("SELECT count(*) FROM fact WHERE source = 'erase' AND body->>'op' = 'erase'")
C.add("every erase is done", done == ROUNDS, done)
finish("erase_writer", C, "an erase beside a writer holding a search lock: no deadlock in %d rounds" % ROUNDS, numbers, "invented records")
