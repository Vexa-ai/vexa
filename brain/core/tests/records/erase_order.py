"""An erase begun while a fill stands inside the drain, between its ask and its read of the person, ends both without a deadlock.
The fill's transaction asks core_fill_may (core_erasing in share mode) and then reads the person's row FOR SHARE, as the consent fill
does; the erase of that person starts between the two. The erase must wait with empty hands, so that the fill's read goes through, the
fill ends and the erase ends after it. Done ROUNDS times; printed: how long the erase waited and whether either was ended by the server.
Then two people with many records each are erased at the same moment, ROUNDS times: each erase takes the search's locks of the
ties it deletes, and neither may be ended by the server."""
import os, threading, time
from lc import *

ROUNDS = int(os.environ.get("ROUNDS", "5"))
C = Checks(); numbers = {"waits": [], "errors": []}
w, op = world("core_erase_order")

for i in range(ROUNDS):
    X = person(w, 100 + i, "X%d" % i)
    for k in range(5): new(w, X, {"kind": "Note", "text": "x %d" % k})
    f = connect(w.db); f.execute("SET lock_timeout = '10s'")
    f.execute("BEGIN"); f.execute("SELECT core_fill_may(held => false)")
    out = {}
    def erase():
        e = app_conn(w.db); e.execute("SELECT set_config('core.caller', %s, false)", (X,)); t = time.time()
        try: e.execute("SELECT core_erase_self(%s)", ("erase-order:%d" % i,))
        except Exception as x: out["erase"] = str(x).split("\n")[0][:160]
        out["wait"] = time.time() - t; e.close()
    th = threading.Thread(target=erase); th.start(); time.sleep(0.5)   # the erase has begun and stands where it waits
    try: f.execute("SELECT 1 FROM node WHERE id = %s FOR SHARE", (X,)); f.execute("COMMIT")
    except Exception as x: out["fill"] = str(x).split("\n")[0][:160]; f.execute("ROLLBACK")
    f.close(); th.join()
    numbers["waits"].append(round(out["wait"], 3))
    if "erase" in out or "fill" in out: numbers["errors"].append({k: out[k] for k in ("erase", "fill") if k in out})

C.add("an erase begun beside a fill's open read ends, and the fill ends, %d of %d times" % (ROUNDS - len(numbers["errors"]), ROUNDS),
      not numbers["errors"], numbers["errors"][:3])
gone = w.one("SELECT count(*) FROM fact WHERE source = 'erase' AND body->>'op' = 'erase'")
C.add("every erase is done", gone == ROUNDS, gone)

numbers["two at once"] = []
for i in range(ROUNDS):
    pair = [person(w, 200 + 2 * i + j, "both %d %d" % (i, j)) for j in (0, 1)]
    for x in pair:
        for k in range(60): new(w, x, {"kind": "Note", "text": "of both %d" % k})
    out = [None, None]; go = threading.Barrier(2)
    def erase(j):
        e = app_conn(w.db); e.execute("SELECT set_config('core.caller', %s, false)", (pair[j],)); go.wait()
        try: e.execute("SELECT core_erase_self(%s)", ("both:%d:%d" % (i, j),)); out[j] = "ok"
        except Exception as x: out[j] = str(x).split("\n")[0][:120]
        e.close()
    ts = [threading.Thread(target=erase, args=(j,)) for j in (0, 1)]; [t.start() for t in ts]; [t.join() for t in ts]
    numbers["two at once"].append(out)
bad = [o for o in numbers["two at once"] if o != ["ok", "ok"]]
C.add("two people erased at the same moment, %d of %d times both done" % (ROUNDS - len(bad), ROUNDS), not bad, bad[:3])
finish("erase_order", C, "an erase beside a fill's read, and two erases at once: no deadlock in %d rounds each" % ROUNDS, numbers, "invented records")
