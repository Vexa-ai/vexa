"""What was made under a right with an end time ends with that right, also when the clock ends it.
Zoe may change some records until a time. Under that right she files one in a collection of her own, lets others in, and gives herself and her
group a right with no end. When the worker's clock has run, none of it is left; what she may still change by another right is kept. She cannot
move the end of the right herself. The check counts what was left behind before the clock did this, and the repair ends exactly that."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lapse_ends")
P = person(w, 2, "the owner"); Z = person(w, 3, "Zoe"); Y = person(w, 4, "let in by Zoe"); M = person(w, 5, "a member of a group"); K = person(w, 6, "keeps a right of her own")
WK = w.one("SELECT id::text FROM core_worker_id")
note = lambda t: new(w, P, {"kind": "Note", "text": t})
until = lambda who, n, s, kind=CHANGE: w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() + make_interval(secs => %s))", (who, n, kind, s))
# what is made under a right with an end is made while it still lasts, and the owner then gives it its end: a right that ends gives no more
# time than it has, so this is how such things came to be before that held, and how the clock still finds them
later = []
def lasting(who, n, s, kind=CHANGE): w.must(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (who, n, kind)); later.append((who, n, s, kind))
def shorten():
    for who, n, s, kind in later: w.must(P, "UPDATE link SET until = now() + make_interval(secs => %s) WHERE src = %s AND dst = %s AND kind = %s", (s, who, n, kind))
    later.clear()
clock = lambda: w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")[0][0]          # as the running service calls it
sees = lambda who, n: w.may(who, n)
renew = "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s"

filed, shared, own_see, by_group, member_filed, kept, byhand = map(note, ("filed", "shared", "own see", "own group", "filed by a member", "kept", "by hand"))
for n in (filed, shared, own_see, by_group, kept): lasting(Z, n, 3)
lasting(Z, byhand, 3600)
mine = new(w, Z, {"kind": "Collection", "name": "Zoe's"}); hers = group(w, Z, "Zoe's group")
for n in (filed, byhand): w.link(Z, n, mine, IN)
w.link(Z, Y, shared, SEE); w.link(Z, Z, own_see, SEE); w.link(Z, hers, by_group, CHANGE); w.link(Z, Y, kept, SEE)
team = group(w, P, "team"); w.join(P, Z, team); w.link(P, team, kept, CHANGE)       # another right, with no end, on `kept`
crew = group(w, P, "crew"); w.join(P, M, crew); lasting(crew, member_filed, 3)
box = new(w, M, {"kind": "Collection", "name": "the member's"}); w.link(M, member_filed, box, IN)
shorten()
C.add("while the right lives, all of it holds", all((sees(Y, shared), sees(Z, own_see), w.may(Z, by_group, CHANGE), sees(M, member_filed))))

# ---- the end is not the holder's to move
until(K, own_see, 3600); until(crew, own_see, 3600); until(team, kept, 3600, SEE)
for name, to in (("off", None), ("to a later time", "2100-01-01")):
    r = w.act(K, renew, (to, K, own_see, CHANGE)); C.add("a holder does not take the end of their right " + name, no_(r), r)
r = w.act(M, renew, (None, crew, own_see, CHANGE)); C.add("nor of the right of a group they are in", no_(r), r)
a = w.run(K, "SELECT a.allowed, a.reason FROM core_may('renew', %s, %s, 3) a", (K, own_see))[0]
C.add("asked first, the decision says the same, and why", a[0] is False and "right they hold" in a[1], a)
second = note("a second right"); lasting(crew, second, 3600)
w.link(M, M, second, CHANGE); w.link(M, second, box, IN); shorten()
r = w.act(M, renew, (None, crew, second, CHANGE))
C.add("nor after giving themselves a right with no end, or filing the record in a collection of their own", no_(r), r)
C.add("a holder makes it shorter", w.act(K, "UPDATE link SET until = now() + interval '30 minutes' WHERE src = %s AND dst = %s AND kind = 3", (K, own_see)) == "done")
C.add("who gave the right makes it longer", w.act(P, renew, ("2100-01-01", K, own_see, CHANGE)) == "done")
C.add("a group's right is made longer by a member who may change the record for good without it", w.act(Z, renew, (None, team, kept, SEE)) == "done")

# ---- the clock
time.sleep(3.2)
C.add("the check counts what is left once the time is up", w.one("SELECT core_lapse_count()") >= 5, w.one("SELECT core_lapse_count()"))
vr = dict(w.rows("SELECT name, faults FROM core_report.verify_report()"))
C.add("the report of the brain lists it, and shared/deploy/run/verify does not count it as a fault", vr.get("core_lapse_count", 0) >= 5
      and '"$f" = core_lapse_count' in open(os.path.join(REPO, "shared", "deploy", "run", "verify")).read(), vr.get("core_lapse_count"))
C.add("the clock writes the rights that ran out", clock() == 6)
C.add("the holder does not see the record through a collection of their own", not sees(Z, filed))
C.add("nor through a right to see they gave themselves", not sees(Z, own_see))
C.add("nor through a right they gave their own group", not sees(Z, by_group))
C.add("whom they let in does not see it", not sees(Y, shared))
C.add("a member of a group whose right ran out does not see what they filed under it", not sees(M, member_filed))
C.add("what the holder may still change by another right keeps what they gave", sees(Y, kept) and w.may(Z, kept, CHANGE))
C.add("a right that still runs keeps what was made under it", sees(Z, byhand) and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (byhand, mine)) == 1)
C.add("what ended is on the record, by the worker", w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'link.remove' AND by = %s", (filed, WK)) == 1)
C.add("nothing is left to count", (w.one("SELECT core_lapse_count()"), w.one("SELECT core_filing_check()")) == (0, 0))
C.add("the clock again: nothing", clock() == 0)
w.unlink(P, Z, byhand, CHANGE)
C.add("ended by a hand, the same", not sees(Z, byhand))

# ---- what was left behind before the clock did this
old, moved, fair, ours = note("left behind"), note("its end moved by its holder"), note("its end moved by its owner"), note("its end moved by a member")
for n in (old, moved, fair): lasting(Z, n, 1)
lasting(crew, ours, 1)
w.link(Z, Y, old, SEE); shorten()
with As(w.su, Z) as c:                                              # as no session can any more: past the decision
    c.execute("INSERT INTO core_sweeping VALUES (pg_current_xact_id())"); c.execute("SELECT set_config('core.sweep', '1', true)")
    c.execute(renew, (None, Z, moved, CHANGE)); c.execute("DELETE FROM core_sweeping")
with As(w.su, M) as c:
    c.execute("INSERT INTO core_sweeping VALUES (pg_current_xact_id())"); c.execute("SELECT set_config('core.sweep', '1', true)")
    c.execute(renew, (None, crew, ours, CHANGE)); c.execute("DELETE FROM core_sweeping")
w.link(Z, Y, moved, SEE)
w.must(P, renew, (None, Z, fair, CHANGE)); w.link(Z, Y, fair, SEE)
time.sleep(1.2)
C.add("the check counts what is left and an end its holder or a member moved, not one its owner moved", w.one("SELECT core_lapse_count()") == 3, w.one("SELECT core_lapse_count()"))
r = w.act(P, "SELECT core_lapse_repair()"); C.add("the application may not run the repair", no_(r), r)
w.su.execute("SET ROLE core_owner"); n = w.one("SELECT core_lapse_repair()"); w.su.execute("RESET ROLE")
C.add("the repair ends all three, and what was made under the moved one", n == 4 and not w.may(M, ours, CHANGE) and not any((sees(Y, old), sees(Y, moved), sees(Z, moved))), n)
C.add("what the owner made longer stays", w.may(Z, fair, CHANGE) and sees(Y, fair))
C.add("nothing is left to count, and a second run ends nothing", w.one("SELECT core_lapse_count()") == 0 and w.one("SELECT core_lapse_repair()") == 0)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

# ---- a right of a busy group
w.run(WK, "SELECT * FROM core_lapse_due(500)")                        # what ran out above is not counted below
busy = group(w, P, "busy"); many = [person(w, 20 + i, "member %d" % i) for i in range(12)]
for m in many: w.join(P, m, busy)
one, large = note("on a small record"), new(w, P, {"kind": "Collection", "name": "large"})
made = [r[0] for r in w.run(P, "SELECT core_node_new('{\"kind\": \"Note\", \"in\": \"large\"}')::text FROM generate_series(1, 1500)")]
w.must(P, "INSERT INTO link (src, dst, kind) SELECT n, %s, 5 FROM unnest(%s::uuid[]) n", (large, made))
lasting(busy, one, 2); lasting(busy, large, 2)
inside = [r[0] for r in w.rows("SELECT src::text FROM link WHERE dst = %s AND kind = 5 ORDER BY src", (large,))]
w.must(many[0], "INSERT INTO link (src, dst, kind) SELECT %s, n, 2 FROM unnest(%s::uuid[]) n", (Y, inside)); w.link(many[1], Y, one, SEE); shorten()
time.sleep(2.2); calls = []
while True:
    a = time.perf_counter(); n, due = w.run(WK, "SELECT lapsed, next_due <= now() FROM core_lapse_due(500)")[0]; calls.append((time.perf_counter() - a) * 1000)
    if len(calls) == 1: C.add("the rights that ran out are on the record with the first call, whatever is left to end", n == 2, n)
    if not due or len(calls) > 200: break
numbers["calls to end 1,501 grants"] = len(calls); numbers["longest call ms"] = round(max(calls))
C.add("no call takes long, however much the right reached", max(calls) < 1500 and len(calls) > 1, numbers)
C.add("in the end none of it is left", w.one("SELECT count(*) FROM link WHERE src = %s AND by = ANY (%s::uuid[]) AND kind = 2", (Y, many)) == 0 and w.one("SELECT count(*) FROM lapse_sweep") == 0)
C.add("the record and the links still agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("lapse_ends", C, "what was made under a right with an end time ends with it, by the clock as by a hand", numbers,
       "one fresh database; end times a few seconds ahead; the worker's clock run as the service runs it; acts as core_app")
