"""rights_rest.py · what the drain's lines for rights in force cost a brain at rest, in pages and ms, with 20 and with 2,000 ended rights
behind one person: after the fill, between two pieces of the compare, and in a piece.

  python3 rights_rest.py [small] [large]        prints one line of JSON; exit 1 when a tick at rest grows with the history
"""
import json, os, re, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lc import *

SMALL, LARGE = (int(a) for a in (sys.argv[1:3] if len(sys.argv) > 2 else (20, 2000)))
TICK = "SELECT CASE WHEN NOT core_rights_filled() THEN core_rights_fill_more(5000) END, core_rights_check_more(200)"

def measure(n):
    w, op = world("speed_rights_rest_%d" % n)
    P, Z = person(w, 2, "P"), person(w, 3, "Z")
    notes = [r[0] for r in w.run(P, "SELECT core_node_new('{\"kind\": \"Note\", \"text\": \"n\"}')::text FROM generate_series(1, %s)", (n,))]
    with As(w.app, P) as c:
        c.execute("INSERT INTO link (src, dst, kind) SELECT %s, x::uuid, 2 FROM unnest(%s::text[]) x", (Z, notes))
        c.execute("DELETE FROM link WHERE src = %s AND kind = 2", (Z,))
    w.su.execute("VACUUM ANALYZE")
    out = {}
    for name in ("first tick: makes its row", "second tick: a piece", "at rest: between two pieces"):
        with As(w.su, None) as c:
            t0 = time.time()
            plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + TICK))
            ms = round((time.time() - t0) * 1000, 1)
        m = re.search(r"Buffers: shared ([^\n]*)", plan)
        out[name] = [sum(int(x) for x in re.findall(r"(?:hit|read)=(\d+)", m.group(1))) if m else 0, ms]
    return out

small, large = measure(SMALL), measure(LARGE)
rest = "at rest: between two pieces"
grows = large[rest][0] > 2 * small[rest][0] + 50
print(json.dumps({"small": SMALL, "large": LARGE, "pages, ms": {k: [small[k], large[k]] for k in small}, "rest grows": grows}))
sys.exit(1 if grows else 0)
