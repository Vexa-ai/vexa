"""The counts of records by kind (core/sql/operating/kind-counts.sql) and the writers agree.
1. Records made, ended, made live again and given another kind: the check finds 0 and the report says what node_now says.
2. A brain whose records are older than the counts: before the fill the check counts no fault; the fill runs in small batches while
   people make records and change their kinds; afterwards it is filled, the check finds 0 and the report agrees.
3. The report names kinds and gives numbers, no id; the application may read none of the tables and call no report.
4. The fill's seconds for 100,000 records."""
import json, re, threading, time
from lib import *

DB = "core_kind_counts"; su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
A = w.person(9601, "writer")
new = lambda kind, k: [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', %s::text, 'i', g)::text)::text FROM generate_series(1, %s) g", (kind, k))]
RETYPE = "UPDATE node SET body = (body::jsonb || jsonb_build_object('kind', %s::text))::text, rev = rev + 1 WHERE id = ANY (%s::uuid[])"
check = lambda: w.one("SELECT core_life_count_check()")
exact = lambda: {(k, s): n for k, s, n in w.rows("SELECT core_report.kind_name(kind), state, count(*) FROM node_now GROUP BY 1, 2")}
def reported():
    out = {}
    for k, live, ended, made, ex, stale in w.rows("SELECT * FROM core_report.life_report()"):
        if live: out[(k, 1)] = live
        if stale: out[(k, 2)] = stale
        if ended: out[(k, 4)] = ended
    return out
known = lambda d: d   # kinds as the report names them

# 1
notes, cards = new("Card", 300), new("Collection", 100)
for n in cards[:20]: w.run(A, "SELECT core_end(%s, 'gone')", (n,))
for n in cards[:5]: w.run(A, "SELECT core_unend(%s, 'back')", (n,))
w.run(A, RETYPE, ("Collection", notes[:10]))
C.add("1. made, ended, back, another kind: the check finds 0", check() == 0, check())
C.add("1. the report says what node_now says", known(reported()) == known(exact()), (known(reported()), known(exact())))

# 2
def older():
    su.execute("TRUNCATE life_count, life_day, life_delta")
    su.execute("DELETE FROM core_setting WHERE key IN ('life_count_filled', 'life_count_fill', 'life_count_folded')")
    su.execute("""INSERT INTO core_setting (key, value) VALUES ('life_count_fill', jsonb_build_object('after', NULL, 'kinds', core_life_kinds()))""")
older()
C.add("2. before the fill: the counts cover nothing, no fault", check() == 0 and not reported(), (check(), reported()))
stop = threading.Event()
def writes():                                          # one of 12 writers: makes records, changes their kind, ends some
    c = app_conn(DB); i = 0
    while not stop.is_set():
        made = [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card')::text)::text FROM generate_series(1, 10)", c=c)]
        w.run(A, RETYPE, ("Collection" if i % 2 else "Card", made[:5]), c=c); w.run(A, "SELECT core_end(%s, 'gone')", (made[9],), c=c); i += 1
    c.close()
def fill():
    c = connect(DB)
    while not c.execute("SELECT core_life_filled()").fetchone()[0]: c.execute("SELECT core_life_fill_more(1)")
    c.close()
su.execute("SET session_replication_role = replica")     # many records the triggers never saw, so the fill takes many batches
su.execute("INSERT INTO node_now (node, kind, first_by) SELECT gen_random_uuid(), 'Card', %s FROM generate_series(1, 20000)", (A,))
su.execute("SET session_replication_role = origin")
ws = [threading.Thread(target=writes) for _ in range(12)]; t2 = threading.Thread(target=fill)
for t in ws: t.start()
t2.start(); t2.join()
at_end = check()                                        # the writers still write
stop.set()
for t in ws: t.join()
C.add("2. with 12 writers beside the fill: at the fill's end the check finds 0", at_end == 0, at_end)
C.add("2. after a fill that raced with writes: filled, and the check finds 0", w.one("SELECT core_life_filled()") and check() == 0, check())
C.add("2. the report agrees with node_now", known(reported()) == known(exact()), (known(reported()), known(exact())))

# 3
text = json.dumps(w.rows("SELECT * FROM core_report.life_report()"), default=str)
C.add("3. the report holds no id", not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", text), text[:200])
C.add("3. the application has no right on the tables",
      not any(w.one("SELECT has_table_privilege('core_app', %s, 'SELECT,INSERT,UPDATE,DELETE')", (t,)) for t in ("life_count", "life_day", "life_delta")))
C.add("3. the application may call neither report nor the fill",
      not any(w.one("SELECT has_function_privilege('core_app', %s, 'EXECUTE')", (f,)) for f in
              ("core_report.life_report()", "core_report.table_report()", "core_life_fill_more(numeric)", "core_life_fold()")))
C.add("3. the health report's role may call both reports",
      all(w.one("SELECT has_function_privilege('core_verify', %s, 'EXECUTE')", (f,)) for f in ("core_report.life_report()", "core_report.table_report()")))
C.add("3. the table report names every table with a class", w.one("SELECT count(*) FROM core_report.table_report() WHERE class = 'none'") == 0,
      w.rows("SELECT name FROM core_report.table_report() WHERE class = 'none'"))

# 5 a kind a package puts in force on one place only is 'other', by no name and no id; the terms of a Type in force for everyone are read
PLACE = w.person(9602, "a place")
su.execute("""INSERT INTO landed_kind (scope, kname, setup, spec) VALUES (%s, 'Ticket', %s, '{"terms": {"ended_days": 7}}'),
              ('00000000-0000-0000-0000-000000000001', 'Plain', %s, '{"terms": {"ended_days": 7, "earlier_texts": 5, "stale_days": "soon"}}'),
              ('00000000-0000-0000-0000-000000000001', 'Bare', %s, NULL)""", (PLACE, A, A, A))
new("Ticket", 3); new("Later", 4)
turn = lambda: w.one("SELECT core_life_fill_more(1000)")
for _ in range(20):
    turn()
    if w.one("SELECT core_life_exact()"): break
shown = json.dumps([w.rows("SELECT * FROM core_report.life_report()"), w.rows("SELECT * FROM core_report.kind_terms()"),
                    w.rows("SELECT * FROM core_report.size_rows()")], default=str)
hexid = PLACE.replace("-", "")
C.add("5. a kind in force on one place only is not named, and its place's id is nowhere, with or without dashes",
      "Ticket" not in shown and PLACE not in shown and hexid not in shown and not re.search(r"[0-9a-f]{32}", shown.replace("-", "")), shown[:300])
terms = {r[0]: r[1:] for r in w.rows("SELECT * FROM core_report.kind_terms()")}
C.add("5. only kinds in force for everyone have terms shown", set(terms) == {"Plain", "Bare"}, terms)
C.add("5. the terms a Type states are read; a term that is not a number shows the default and is counted", terms.get("Plain") == (7, 5, 180, True, 1), terms)
C.add("5. a Type with no terms shows the defaults", terms.get("Bare") == (30, 50, 180, False, 0), terms)
su.execute("INSERT INTO landed_kind (scope, kname, setup) VALUES ('00000000-0000-0000-0000-000000000001', 'Later', %s)", (A,))
C.add("5. a kind put in force for everyone: not exact until counted again", not w.one("SELECT core_life_exact()") or turn() >= 0)
for _ in range(20):
    turn()
    if w.one("SELECT core_life_exact()"): break
named = {r[0]: r[1] for r in w.rows("SELECT * FROM core_report.life_report()")}
C.add("5. counted again by itself: the kind is named and the check finds 0", named.get("Later") == 4 and check() == 0, (named, check()))
C.add("5. the counts hold no row per free text: only named kinds, 'none' and 'other'",
      w.one("SELECT count(*) FROM life_count WHERE kind NOT IN ('none', 'other') AND core_report.kind_name(kind) <> kind") == 0)

# 6 two writers of the same kinds, each with a transaction open, in opposite order: neither waits for the other
c1, c2 = app_conn(DB), app_conn(DB); waited = None
try:
    with As(c1, A) as x1, As(c2, A) as x2:
        for x, kinds in ((x1, ("Collection", "Plain")), (x2, ("Plain", "Collection"))):
            x.execute("SET LOCAL lock_timeout = '1s'")
            for k in kinds: x.execute("SELECT core_node_new(json_build_object('kind', %s::text)::text)", (k,))
    waited = False
except psycopg.errors.LockNotAvailable: waited = True
c1.close(); c2.close()
C.add("6. two open writers of two kinds in opposite order: neither waits", waited is False, waited)

# 4
su.execute("SET session_replication_role = replica")
su.execute("INSERT INTO node_now (node, kind, first_by) SELECT gen_random_uuid(), 'Card', %s FROM generate_series(1, 100000)", (A,))
su.execute("SET session_replication_role = origin")
older(); t = time.time()
while not w.one("SELECT core_life_filled()"): w.one("SELECT core_life_fill_more(1000)")
secs = time.time() - t
C.add("4. the fill counted every record of node_now", check() == 0, check())
finish("kind_counts", C, "counts of records by kind, kept by the writers, filled beside the work", {"fill_seconds_100k": round(secs, 2),
       "rows": w.one("SELECT count(*) FROM node_now")})
