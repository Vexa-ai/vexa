"""Closure upkeep: the diff finds every planted fault (a row deleted, a row added, a wrong path count) and names exactly the wrong
rows; the cheap check says "wrong" each time; the repair fixes exactly the rows that differ, never blocks a read, and leaves fresh
statistics. Both kinds (member and in). The compare and the repair are not timed here at large sizes (speed/people times the
compare at 10,000 people)."""
import random, threading, time
import psycopg
from lib import *

su, app = fresh_db("core_upkeep"); fixture("core-company", "core_upkeep"); w = World("core_upkeep", su, app); C = Checks(); I = fid
cast = dict(su.execute("SELECT name, id::text FROM fx.cast").fetchall()); ROOT = cast["root"]
# on top of the company: a diamond per kind, so that some path counts are 2 (a -> b -> d and a -> c -> d), and a chain under it
NK = {MEMBER: {k: I(7000 + i) for i, k in enumerate("abcdefgh")}, IN: {k: I(7100 + i) for i, k in enumerate("abcdefgh")}}   # one set per kind
N = NK[MEMBER]
w.mk(ROOT, "INSERT INTO node (id, body) SELECT x, 'upkeep' FROM unnest(%s::uuid[]) x", (list(NK[MEMBER].values()) + list(NK[IN].values()),))
for k in (MEMBER, IN):
    for s, d in ("ab", "ac", "bd", "cd", "de", "fa", "ga"): w.link(ROOT, NK[k][s], NK[k][d], k)
diff = lambda: [(k, n, a, s, e) for k, n, a, s, e in su.execute(
    "SELECT coalesce(c.kind, r.kind), coalesce(c.node, r.node)::text, coalesce(c.anc, r.anc)::text, c.paths, r.paths FROM closure c"
    " FULL JOIN core_closure_from_links() r ON c.kind = r.kind AND c.node = r.node AND c.anc = r.anc WHERE c.paths IS DISTINCT FROM r.paths ORDER BY 1, 2, 3").fetchall()]
check = lambda: w.one("SELECT core_closure_check()")          # the cheap yes/no check: how many rows fail the one-step rule
repair = lambda: w.one("SELECT core_closure_rebuild()")
pairs_only = lambda: w.one("""WITH RECURSIVE up(kind, node, anc) AS (SELECT kind, src, dst FROM link WHERE kind IN (1, 5) UNION SELECT up.kind, up.node, l.dst FROM up JOIN link l ON l.kind = up.kind AND l.src = up.anc)
    SELECT (SELECT count(*) FROM (SELECT kind, node, anc FROM closure EXCEPT SELECT * FROM up) a) + (SELECT count(*) FROM (SELECT * FROM up EXCEPT SELECT kind, node, anc FROM closure) b)""")
rows0 = w.one("SELECT count(*) FROM closure")
C.add("start: 0 differences by the diff and by the check; the data has path counts above 1 in both kinds", diff() == [] and check() == 0 and closure_truth(su) == closure_stored(su) and
      su.execute("SELECT count(*) FILTER (WHERE kind = 1 AND paths > 1), count(*) FILTER (WHERE kind = 5 AND paths > 1) FROM closure").fetchone() >= (3, 3), "%d closure rows" % rows0)
C.add("a repair with nothing wrong changes 0 rows", repair() == 0 and w.one("SELECT count(*) FROM closure") == rows0)

# ---------- planted faults, one at a time, each for both kinds (planted by the stand's superuser: nothing else can write closure)
numbers = {"faults": []}
for k, nm in ((MEMBER, "member"), (IN, "in")):
    a_d = (k, NK[k]["a"], NK[k]["d"])                  # the row with 2 paths
    for fault, plant, want in [
        ("a row deleted", ("DELETE FROM closure WHERE kind = %s AND node = %s AND anc = %s", a_d), (2, None)),       # (expected, stored)
        ("a row added", ("INSERT INTO closure (kind, node, anc, paths) VALUES (%s, %s, %s, 1)", (k, NK[k]["e"], NK[k]["a"])), (None, 1)),
        ("a wrong path count", ("UPDATE closure SET paths = 3 WHERE kind = %s AND node = %s AND anc = %s", a_d), (2, 3))]:
        su.execute(plant[0], plant[1]); d = diff(); ck = check(); po = pairs_only()
        found = len(d) == 1 and d[0][0] == k and (d[0][4], d[0][3]) == want
        fixed = repair(); after = diff()
        C.add("%s, %s: the diff reports exactly that row; the check says 'wrong'; the repair changes exactly 1 row; then both say 0 and the independent walk agrees" % (nm, fault),
              found and ck >= 1 and fixed == 1 and after == [] and check() == 0 and closure_truth(su) == closure_stored(su), "diff %s; check %d; rows changed %s; left %s" % (d, ck, fixed, len(after)))
        numbers["faults"].append(dict(kind=nm, fault=fault, diff_found=len(d), check_rows_failing=ck, compare_without_counts_found=po, repair_changed=fixed))
        if fault == "a wrong path count":
            C.add("%s: a compare that ignores path counts reports 0 for the wrong count; this one reports it" % nm, po == 0 and len(d) == 1, "pairs-only compare: %d; with counts: %d" % (po, len(d)))
# several at once, across kinds
su.execute("DELETE FROM closure WHERE kind = 1 AND node = %s", (N["f"],)); gone = su.execute("SELECT count(*) FROM closure").fetchone()[0]
su.execute("UPDATE closure SET paths = paths + 5 WHERE kind = 5 AND anc = %s", (NK[IN]["e"],)); su.execute("INSERT INTO closure (kind, node, anc, paths) VALUES (5, %s, %s, 7)", (cast["company"], N["h"]))
d = diff(); ck = check(); fixed = repair()
numbers["several_at_once"] = dict(wrong_rows=len(d), check_rows_failing=ck, repair_changed=fixed, note="the check counts rows that fail the one-step rule, not wrong rows: it answers whether, the diff answers where")
C.add("several faults in both kinds at once: all reported by the diff, the check says 'wrong', all fixed, nothing else touched", ck >= 1 and check() == 0 and len(d) == fixed and fixed == (rows0 - gone) + w.one("SELECT count(*) FROM closure WHERE kind = 5 AND anc = %s", (NK[IN]["e"],)) + 1
      and diff() == [] and closure_truth(su) == closure_stored(su) and w.one("SELECT count(*) FROM closure") == rows0, "%d reported, %d fixed" % (len(d), fixed))

# ---------- what a repair locks: reads never wait; member and in writes wait until it commits
hold = connect(w.db); hold.execute("BEGIN"); hold.execute("SELECT core_closure_rebuild()")
r = w.session(cast["member_10"]); t = time.perf_counter(); n_read = r.execute("SELECT count(*) FROM closure").fetchone()[0]
seen = r.execute("SELECT id FROM node WHERE id = %s AND core_may_see(id)", (cast["dept_page_0_0"],)).fetchall(); read_ms = (time.perf_counter() - t) * 1000; r.close()
res = {}
def writer(kind, key):
    c = w.session(ROOT); c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (NK.get(kind, N)["g"], NK.get(kind, N)["h"], kind)); c.close(); res[key] = True
ts = [threading.Thread(target=writer, args=(MEMBER, "m")), threading.Thread(target=writer, args=(IN, "i")), threading.Thread(target=writer, args=(SEE, "s"))]
[x.start() for x in ts]; time.sleep(0.5); waiting = dict(member=ts[0].is_alive(), in_=ts[1].is_alive(), see=ts[2].is_alive())
hold.execute("COMMIT"); [x.join() for x in ts]; hold.close()
C.add("while a repair is open: reads of closure and gated reads do not wait; a member write and an in write wait; a grant write does not",
      read_ms < 300 and n_read > 0 and len(seen) == 1 and waiting == dict(member=True, in_=True, see=False), "reads took %.1f ms; waiting: %s" % (read_ms, waiting))
C.add("...and after it commits the waiting writes land and closure has 0 differences", res == dict(m=True, i=True, s=True) and diff() == [])
src = w.one("SELECT prosrc FROM pg_proc WHERE proname = 'core_closure_rebuild'")
C.add("the repair never empties the table (no TRUNCATE, no DELETE without a condition)", "truncate" not in src.lower() and "DELETE FROM public.closure c WHERE NOT EXISTS" in src)
before = w.one("SELECT pg_stat_get_last_analyze_time('closure'::regclass)")
time.sleep(1.1); repair(); time.sleep(1.1); su.execute("SELECT pg_stat_clear_snapshot()")
after = w.one("SELECT pg_stat_get_last_analyze_time('closure'::regclass)")
C.add("a repair ends with fresh statistics on closure (without them membership writes crawl)", after is not None and (before is None or after > before), "%s -> %s" % (before, after))

# ---------- the compare takes no lock: it stays at 0 while 4 writers change membership and containment
stop = threading.Event(); count = {"n": 0}
def churn(seed):
    c = w.session(ROOT); r = random.Random(seed); pool = list(N.values())
    while not stop.is_set():
        k = r.choice((MEMBER, IN)); pool = list(NK[k].values()); s, d = r.choice(pool), r.choice(pool)
        try:
            c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (s, d, k)); c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k)); count["n"] += 2
        except (psycopg.errors.UniqueViolation, psycopg.errors.CheckViolation, psycopg.errors.InsufficientPrivilege): pass
    c.close()
ws = [threading.Thread(target=churn, args=(s,)) for s in (1, 2, 3, 4)]; [x.start() for x in ws]
time.sleep(0.3); during = []
for _ in range(5): during.append(check() + len(diff())); time.sleep(0.3)
stop.set(); [x.join() for x in ws]
C.add("5 checks and 5 diffs while 4 writers change member and in links: 0 each time (no lock needed: one statement sees links and closure at the same moment), and writes went on", during == [0] * 5 and count["n"] > 50, "differences %s; %d writes meanwhile" % (during, count["n"]))
C.refused("the application role cannot run the rebuild", lambda: w.run(ROOT, "SELECT core_closure_rebuild()"), "permission denied")
C.refused("the application role cannot run the check", lambda: w.run(ROOT, "SELECT core_closure_check()"), "permission denied")
C.refused("the application role cannot run the repair", lambda: w.run(ROOT, "SELECT core_closure_rebuild()"), "permission denied")
C.add("end: 0 differences; no node without a lasting change link", diff() == [] and check() == 0 and unruly(su) == 0)
finish("nesting_repair", C, "upkeep: %d planted faults in two kinds, each named exactly by the diff (with path counts) and fixed by changing exactly the wrong rows; reads never wait" % len(numbers["faults"]), numbers,
       "the core-company fixture plus a diamond and a chain per kind (%d closure rows); faults planted by the stand's superuser; the compare and the repair run by the superuser as the owner would; "
       "not at size: an earlier measurement on bigint ids and one kind took 2.3 s to compare and 7.4 s to repair 659,000 rows beside readers" % rows0)
