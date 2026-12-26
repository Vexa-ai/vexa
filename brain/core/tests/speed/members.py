"""members.py · how long it takes to put many into a group. A measurement, not a check.

  python3 members.py [how many]        prints one line of JSON
In one statement: that many new members; then the group itself, with all of them in it, joining another group; then it leaves. Beside each
time, the triggers that took the most of it.
"""
import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

N = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
w = World("speed_members"); J = json.dumps
me = w.person(9600, J({"kind": "Person", "name": "owner"}))
new = lambda name: w.run(me, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": name}),))[0][0]
team, all_of_us = new("team"), new("all of us")
for i in range(0, N, 1000): w.run(me, "SELECT count(core_node_new('{\"kind\": \"Unit\", \"name\": \"u' || g || '\"}')) FROM generate_series(1, %s) g", (min(1000, N - i),))
w.su.execute("VACUUM ANALYZE")

def timed(sql, args):
    with As(w.su, me) as c:                                     # EXPLAIN names the triggers; the acting caller is the same
        t = time.perf_counter(); rows = [r[0] for r in c.execute("EXPLAIN (ANALYZE, COSTS OFF) " + sql, args)]; t = time.perf_counter() - t
    trig = sorted(((float(r.split("time=")[1].split()[0]), r.split()[1].rstrip(":")) for r in rows if r.startswith("Trigger")), reverse=True)
    return {"s": round(t, 2), "most of it, ms": {n: round(ms) for ms, n in trig[:6]}}

out = {"members": N}
out["join, one statement"] = timed("INSERT INTO link (src, dst, kind) SELECT id, %s, 1 FROM node WHERE body LIKE '{\"kind\": \"Unit\"%%'", (team,))
out["the group joins another"] = timed("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (team, all_of_us))
out["and leaves it"] = timed("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (team, all_of_us))
print(J(out))
