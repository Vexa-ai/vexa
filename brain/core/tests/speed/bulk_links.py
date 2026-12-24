"""How long one statement takes that files, or lets in, many at once: bulk_links.py [how many] [class of session]; no pass or fail, the times and where they go."""
import json, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

N = int(sys.argv[1]) if len(sys.argv) > 1 else 4000; CLASS = sys.argv[2] if len(sys.argv) > 2 else "plain"; J = json.dumps; w = World("core_bulk_links")
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,)); ME = w.person(2, "me")
one = lambda sql, *a: w.run(ME, sql, a)[0][0]
for name, kind, body in (("filed", 5, {"kind": "Note"}), ("groups let into a group", 1, {"kind": "Group"}), ("groups that may see a record", 2, {"kind": "Group"})):
    into = one("SELECT core_node_new(%s)::text", J({"kind": "Group" if kind == 1 else "Collection"}))
    for turn in ("first", "second"):
        ids = []
        for i in range(0, N, 1000): ids += [r[0] for r in w.run(ME, "SELECT core_node_new(%s)::text FROM generate_series(1, %s)", (J(body), min(1000, N - i)))]
        w.su.execute("ANALYZE"); w.su.execute("SELECT pg_stat_reset()")
        w.su.execute("ALTER DATABASE core_bulk_links SET track_functions = 'all'"); w.app.close(); w.app = app_conn("core_bulk_links")
        t = time.time()
        with As(w.app, ME) as c:
            c.execute("SELECT set_config('core.class', %s, true)", (CLASS + ":" + str(ME),)); c.execute("INSERT INTO link (src, dst, kind) SELECT unnest(%s::uuid[]), %s, %s", (ids, into, kind))
        s = time.time() - t
        w.app.close(); w.app = app_conn("core_bulk_links"); time.sleep(1)
        print("%s, %s %d: %.1f s" % (name, turn, N, s), flush=True)
        for r in w.rows("SELECT funcname, calls, round(self_time::numeric), round(total_time::numeric) FROM pg_stat_user_functions ORDER BY self_time DESC LIMIT 14"): print("    %-28s %7s calls %7s ms itself %7s ms in all" % r)
