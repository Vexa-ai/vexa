"""Step 156 there and back, each step in one transaction as migrate applies it, on a brain made by the files of step 155 (BASE_SQL).
1. After 156 the brain is the same as a new one, and the work of 155 goes on: records made, edited and ended.
2. The drain runs the fill by itself; until it ends the counts say «not exact» and the health report counts the heads.
3. 156.undo.sql leaves the brain the same as one made by the files of 155.
4. Forward again: after a new fill the counts agree with node_now."""
import json, os, subprocess, sys
from lib import *
from harness import psql

BASE = os.environ.get("BASE_SQL", os.path.join(REPO, "core", "sql155"))
STEPS = os.path.join(REPO, "core", "sql", "steps"); LOCKS = os.path.join(REPO, "shared", "deploy", "sql", "step-locks.sql")
C = Checks()

def made(db, sql_dir):
    adm = connect("spike"); adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % db); adm.execute("CREATE DATABASE %s" % db); adm.close()
    r = subprocess.run([os.path.join(sql_dir, "create-database.sh"), "--tables", db], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stdout + r.stderr)

def digest(db):
    r = subprocess.run([sys.executable, os.path.join(REPO, "shared", "checks", "gates", "schema.py"), dsn(db)], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr)
    return json.loads(r.stdout)

def same(a, b): return [k + " " + n for k in a if isinstance(a[k], dict) for n in {**a[k], **b[k]} if a[k].get(n) != b[k].get(n)]

def step(db, name):
    alone = shared = ""
    for line in open(os.path.join(STEPS, name)):
        if line.startswith("-- locks_shared:"): shared = line.split(":", 1)[1].strip()
    psql("BEGIN; SET LOCAL lock_timeout = '5s';\n" + open(LOCKS).read() + open(os.path.join(STEPS, name)).read() + "\n;COMMIT;",
         db=db, vars={"alone": alone, "shared": shared})

made("core_back_new", os.path.join(REPO, "core", "sql")); NEW = digest("core_back_new")
made("core_back_155", BASE); OLD = digest("core_back_155")
DB = "core_back"; made(DB, BASE)
su = connect(DB); su.execute("ALTER ROLE core_app PASSWORD '%s'" % APP_PW); w = World(DB, su, app_conn(DB))
su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true')")   # the drain's fills run as once switched on
A = w.person(9701, "writer")
work = lambda k: [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Collection', 'i', g)::text)::text FROM generate_series(1, %s) g", (k,))]
ids = work(3000)

# 1
w.app.close(); step(DB, "156.sql"); w.app = app_conn(DB)
C.add("1. after 156: the same tables, functions and rights as a new brain", not same(NEW, digest(DB)), same(NEW, digest(DB))[:8])
more = work(200)
w.run(A, "UPDATE node SET body = (body::jsonb || '{\"e\": 1}')::text, rev = rev + 1 WHERE id = ANY (%s::uuid[])", (ids[:100],))
for n in more[:10]: w.run(A, "SELECT core_end(%s, 'gone')", (n,))
C.add("1. the work of 155 goes on at 156", w.one("SELECT count(*) FROM node_now WHERE kind = 'Collection'") == 3200)

# 2
C.add("2. before the fill: not exact, and the health report counts the heads",
      w.one("SELECT bool_and(NOT exact) FROM core_report.life_report()") is not False and not w.one("SELECT core_life_exact()"))
heads = sorted(w.rows("SELECT * FROM core_report.size_rows() WHERE name LIKE 'core_records_%'"))
turns = 0
while not w.one("SELECT core_life_exact()") and turns < 200:
    w.run_owner(None, "SELECT * FROM core_search_drain(100, 20)"); turns += 1
C.add("2. the drain ends the fill by itself", w.one("SELECT core_life_exact()") and w.one("SELECT core_life_count_check()") == 0, turns)
kept = sorted(w.rows("SELECT * FROM core_report.size_rows() WHERE name LIKE 'core_records_%'"))
C.add("2. the health report's count from the kept counts equals its count of the heads", kept == heads, (kept[:6], heads[:6]))

# 3
w.app.close(); step(DB, "156.undo.sql"); w.app = app_conn(DB)
C.add("3. after the way back: the same as a brain made by the files of 155", not same(OLD, digest(DB)), same(OLD, digest(DB))[:8])
work(50)

# 4
w.app.close(); step(DB, "156.sql"); w.app = app_conn(DB)
while not w.one("SELECT core_life_exact()"): w.run_owner(None, "SELECT * FROM core_search_drain(100, 50)")
C.add("4. forward again: after a new fill the counts agree", w.one("SELECT core_life_count_check()") == 0 and
      w.one("SELECT live FROM core_report.life_report() WHERE kind = 'Collection'") == 3240, w.rows("SELECT * FROM core_report.life_report()"))
finish("kind_counts_back", C, "step 156 there, back and there again", {"drain_turns": turns})
