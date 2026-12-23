"""Speed guard, at 10,000 people: A1's gated reads and lists through the promoted core, each within 2.5 times A1's recorded
typical time at 10,000 people. A regression guard, not a benchmark: it catches a lost read shape (A1's first run was 2 to 9 times
slower, A9's walled reads thousands of times), not a few per cent. Before timing, the loaded data is proven to satisfy every rule.
The database is left in place for 08_hostile.py, which runs on the same data."""
import random, statistics, time
from lib import *
import shapes

DB = "core_people_10000"; N = 10000
A1 = dict(read_team=.408, read_other=.51, read_public=.554, read_own=.583, list_team=.498, list_own=.484)    # spikes/a1-three-tables/result.json, numbers.10000.ops.*.p50 (ms)
A9B = dict(read_team=.60, read_other=.58, read_public=.71, read_own=.73, list_team=.70, list_own=.64)         # spikes/a9b-walls-cost/RESULT.md, way (a) part 2 at 10,000, walls on (ms)
C = Checks(); numbers = {}
t = time.time(); su, app = fresh_db(DB); line = fixture("core-people", DB, "N=%d" % N); numbers["load_s"] = round(time.time() - t, 1)
C.add("core-people at 10,000: loaded and its checksum is the recorded one", "verified" in line, line)
t = time.time(); proves(C, "core-people at 10,000", su); numbers["prove_s"] = round(time.time() - t, 1)
n, teams, p0, q0 = su.execute("SELECT n, teams, p0, q0 FROM fx.meta").fetchone()
cnt = su.execute("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT count(*) FROM closure), pg_database_size(current_database())").fetchone()
numbers["data"] = dict(nodes=cnt[0], links=cnt[1], facts=cnt[2], closure=cnt[3], db_bytes=cnt[4], kb_per_person=round(cnt[4] / N / 1024, 1),
                       a1_at_10000="522,529 nodes, 1,165,556 links, 2,000,000 facts, 72.3 KB a person (bigint, no record)")
pub = [r[0] for r in su.execute("SELECT dst::text FROM link WHERE src = %s AND kind = 2 ORDER BY dst LIMIT 2000", (ALL,)).fetchall()]
person = lambda p: fid(1 + p)
own = lambda p, r: fid(p0 + (p - 1) * 50 + r.randrange(50))
def make(op, r):
    """-> (caller, sql, params). A1's six gated operations (spikes/a1-three-tables/test.py), on the promoted statements."""
    tm = lambda: r.randint(1, 20 * teams)
    if op == "read_own":    p = r.randint(1, n); return person(p), shapes.READ, {"n": own(p, r)}
    if op == "read_team":   p = tm(); return person(p), shapes.READ, {"n": fid(q0 + ((p - 1) // 20) * 500 + r.randrange(500))}
    if op == "read_other":  p = r.randint(1, n); return person(p), shapes.READ, {"n": own(r.randint(1, n), r)}
    if op == "read_public": return ALL, shapes.READ, {"n": r.choice(pub)}                 # no sign-in: the caller is "all"
    if op == "list_own":    p = r.randint(1, n); return person(p), shapes.LIST, {"c": None, "lim": 50}
    if op == "list_team":   p = tm(); return person(p), shapes.LIST, {"c": None, "lim": 50}
def call(op, r):
    caller, sql, params = make(op, r)
    app.execute("SELECT set_config('core.caller', %s, false)", (caller,))     # its own round trip, not timed (as A9b measured)
    t = time.perf_counter(); rows = app.execute(sql, params).fetchall(); return time.perf_counter() - t, rows, params

# ---------- the reads return what they should (A1's sanity checks)
r = random.Random(5)
for op in ("read_own", "read_team", "read_public"):
    _, rows, params = call(op, r); C.add("%s returns the node" % op, len(rows) == 1 and str(rows[0][0]) == params["n"])
refused = sum(1 for _ in range(200) if not call("read_other", r)[1])
C.add("read_other: other people's private pages are refused", refused >= 190, "%d of 200 refused (the rest are pages granted or public by the generator)" % refused)
_, rows, _ = call("list_team", r); C.add("list_team returns 50, newest first", len(rows) == 50 and [x[0] for x in rows] == sorted((x[0] for x in rows), reverse=True))
_, rows, _ = call("list_own", r); C.add("list_own returns 50", len(rows) == 50)
# the list equals an independent answer: the 50 newest nodes granted to the caller or its groups, from the links alone (A3's check)
bad = 0
for p in [1, 2, 21, 400, 477, 5000, 9000]:
    w = World(DB, su, app)
    got = [x[0] for x in w.run(person(p), "SELECT x::text FROM core_list(NULL, 50) x")]
    want = [x[0] for x in su.execute("""WITH RECURSIVE up(id) AS (SELECT %s::uuid UNION SELECT l.dst FROM link l JOIN up ON l.src = up.id WHERE l.kind = 1)
        SELECT DISTINCT a.dst::text FROM link a WHERE a.kind IN (2, 3) AND (a.until IS NULL OR a.until > now()) AND a.src IN (SELECT id FROM up) ORDER BY 1 DESC LIMIT 50""", (person(p),)).fetchall()]
    bad += got != want
C.add("the list equals an independent walk over the links, 7 callers (team members and people in no team)", bad == 0, "%d differ" % bad)

# ---------- the guard: three rounds of 2 s per operation, operations taking turns; the middle round's typical time counts
for op in A1:                                   # warm-up, not timed
    stop = time.perf_counter() + 0.7
    while time.perf_counter() < stop: call(op, r)
rounds = {op: [] for op in A1}; calls = {op: 0 for op in A1}
for rd in range(3):
    for op in A1:
        rr = random.Random(100 * rd + len(op)); lat = []; stop = time.perf_counter() + 2
        while time.perf_counter() < stop: lat.append(call(op, rr)[0])
        rounds[op].append(pct(lat, .5)); calls[op] += len(lat)
numbers["ops"] = {}
for op, ref in A1.items():
    p50 = statistics.median(rounds[op]); ratio = p50 / ref
    numbers["ops"][op] = dict(p50_ms=round(p50, 3), rounds_ms=[round(x, 3) for x in rounds[op]], calls=calls[op], a1_p50_ms=ref, ratio_to_a1=round(ratio, 2), a9b_way_a_walls_on_ms=A9B[op])
    C.add("%s: typical time within 2.5 times A1's at 10,000 people" % op, ratio <= 2.5, "%.3f ms against A1's %.3f ms: %.2f times (A9b measured %.2f ms with walls on)" % (p50, ref, ratio, A9B[op]))
t = time.time(); d = su.execute("SELECT core_closure_check()").fetchone()[0]; numbers["closure_compare_s"] = round(time.time() - t, 2)
worst = max(numbers["ops"].items(), key=lambda kv: kv[1]["ratio_to_a1"])
finish("07_speed", C, "speed guard at 10,000 people: worst gated read or list %.2f times A1 (%s, %.2f ms); load %d s; %.1f KB a person" %
       (worst[1]["ratio_to_a1"], worst[0], worst[1]["p50_ms"], numbers["load_s"], numbers["data"]["kb_per_person"]), numbers,
       "the core-people fixture at 10,000 people (A1's shape, on uuid ids, two kinds, with the record: every node and link change also left facts); one caller, role core_app, walls on, "
       "reads through core_may_see and core_list; the caller is set in its own round trip, not timed; typical time = the middle of three 2-second rounds; data in memory after the load; "
       "Postgres 16 in the stand's container (6 CPUs, 14 GB) on the build host, client on the same host, other work running on the host; synchronous_commit off. "
       "A1's numbers are its recorded ones (bigint ids, no walls, no record, the check inside the statement), not re-run side by side: a guard, not a comparison")
