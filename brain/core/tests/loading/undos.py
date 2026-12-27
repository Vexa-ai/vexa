"""Every way back gives back the schema it came from.

A brain at step 118 (brain-at-118.sql.gz) with a few records moves on, one step at a time, each in one transaction as migrate applies
it. Before each step from FIRST on that has an undo file, a copy of the brain is made; the copy takes the step and then its undo file,
and its digest (tables, columns, functions with their text, language, owner, volatility, security, settings and grants, triggers,
policies, views, indexes, constraints, sequences and schemas) is compared with the brain still at the step before. What an undo leaves
on purpose stands in NEW_LEFT, by step, with its reason; anything else that differs is red."""
import gzip, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from lib import *
from harness import psql
from files import ledger

FIRST = int(os.environ.get("UNDO_FIRST", "131"))
DB, COPY = "core_undos", "core_undos_copy"
STEPS = os.path.join(REPO, "core", "sql", "steps")
NEW_LEFT = {   # step: why its undo leaves what the step made (nothing the step before had may differ)
}
C = Checks()


def digest(db):
    r = subprocess.run([sys.executable, os.path.join(REPO, "shared", "checks", "gates", "schema.py"), dsn(db)], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr)
    return json.loads(r.stdout)

def differences(a, b): return ["%s %s" % (k, n) for k in a if isinstance(a[k], dict) for n in {**a[k], **b[k]} if a[k].get(n) != b[k].get(n)]

def run(db, path): psql("BEGIN; SET LOCAL lock_timeout = '5s';\n" + open(path).read() + "\n;RESET ROLE; COMMIT;", db=db)

adm = connect("spike")
for d in (DB, COPY): adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % d)
adm.execute("CREATE DATABASE %s" % DB)
with gzip.open(os.path.join(HERE, "brain-at-118.sql.gz"), "rt") as f: psql(f.read(), db=DB)
w = World(DB, connect(DB), app_conn(DB))
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
people = [w.person(n, json.dumps({"kind": "Person", "name": "person %d" % n})) for n in range(1, 4)]
for n in range(12): w.node(people[n % 3], 100 + n, json.dumps({"kind": "Note", "name": "Note %d" % n}))
w.su.close(); w.app.close()

seen = 0
for n, _ in [s for s in ledger() if s[0] > 118]:
    undo = os.path.join(STEPS, "%d.undo.sql" % n)
    if n >= FIRST and os.path.exists(undo):
        before = digest(DB)
        adm.execute("CREATE DATABASE %s TEMPLATE %s" % (COPY, DB))
        run(COPY, os.path.join(STEPS, "%d.sql" % n)); run(COPY, undo)
        after = digest(COPY); adm.execute("DROP DATABASE %s WITH (FORCE)" % COPY)
        left = [d for d in differences(before, after) if not (n in NEW_LEFT and d.split(" ", 1)[1] not in before[d.split(" ", 1)[0]])]
        C.add("%d.undo.sql gives back the schema of step %d" % (n, n - 1), not left,
              {d: (before[d.split(" ", 1)[0]].get(d.split(" ", 1)[1]), after[d.split(" ", 1)[0]].get(d.split(" ", 1)[1])) for d in left[:6]}); seen += 1
    run(DB, os.path.join(STEPS, "%d.sql" % n))
finish("undos", C, "%d undo files from step %d, each against the step before" % (seen, FIRST), {"undo_files": seen}, "invented records")
