"""Every way back gives back the schema it came from.

A brain at step 118 (brain-at-118.sql.gz) with a few records moves on, one step at a time, each in one transaction as migrate applies
it. Before each step from FIRST on that has an undo file, a copy of the brain is made; the copy takes the step and then its undo file,
and its digest (tables, columns, functions with their text, language, owner, volatility, security, settings and grants, triggers,
policies, views, indexes, constraints, sequences and schemas), and the rows of core_setting with the defaults core_setting_defaults()
gives, are compared with the brain still at the step before. What an undo leaves on purpose stands in NEW_LEFT, by step and by object,
each with its reason; anything else that differs is red, and so is a named object that is not left.
Not seen: no fill runs between a step and its undo, so a fill's place written later (in core_setting or in a fill's own table) is not
compared here; the way-back test runs the fills, and the program before, on a moved brain."""
import gzip, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from lib import *
from harness import psql
from files import ledger

FIRST = int(os.environ.get("UNDO_FIRST", "131"))
DB, COPY = "core_undos", "core_undos_copy"
STEPS = os.path.join(REPO, "core", "sql", "steps")
KEPT = "kept answers: core_receipt_back writes them back as facts after the undo; then the receipt objects go by hand"
COUNTED = "day counters keep what they counted, unused after the undo; they go by hand"
NEW_LEFT = {   # step: {object the step made that its undo leaves: why}; nothing the step before had may differ
    158: {**{o: KEPT for o in (
        "tables public.receipt", "tables public.receipt_fill", "indexes public.receipt_at", "indexes public.receipt_fill_pkey",
        "indexes public.receipt_once", "constraints public.receipt.receipt_once", "constraints public.receipt_fill.receipt_fill_one_check",
        "constraints public.receipt_fill.receipt_fill_pkey", "functions public.core_receipt_back()", "functions public.core_receipt_check()",
        "functions public.core_receipt_diff()", "functions public.core_receipt_fact(caller uuid, rid text)",
        "functions public.core_receipt_fill_more(ms numeric)", "functions public.core_receipt_rebuilt()",
        "functions public.core_receipt_repair()", "functions public.core_receipts_end(lim integer)", "functions public.receipt_erased()",
        "triggers public.node.node_receipt_erased", "triggers public.node.node_receipt_gone")},
          **{o: COUNTED for o in (
        "tables public.meter_limit_diff", "functions public.core_meter_add(node uuid, key text, a bigint)",
        "functions public.core_meter_day(key text)", "functions public.core_meters_end(most integer)")}},
}
C = Checks()


def digest(db):
    r = subprocess.run([sys.executable, os.path.join(REPO, "shared", "checks", "gates", "schema.py"), dsn(db)], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr)
    d = json.loads(r.stdout)
    c = connect(db)
    d["setting rows"] = {k: json.dumps(v, sort_keys=True) for k, v in c.execute("SELECT key, value FROM core_setting").fetchall()}
    d["setting defaults"] = ({r[0]: json.dumps(r[1:], default=str) for r in c.execute("SELECT * FROM core_setting_defaults()").fetchall()}
                             if c.execute("SELECT to_regproc('core_setting_defaults') IS NOT NULL").fetchone()[0] else {})
    d["fill_may grants"] = {"acl": str(c.execute("SELECT proacl FROM pg_proc WHERE proname = 'core_fill_may'").fetchone())}
    c.close()
    return d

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
        named = NEW_LEFT.get(n, {})
        diff = differences(before, after)
        left = [d for d in diff if d not in named]
        gone = [d for d in named if d not in diff]
        C.add("%d.undo.sql gives back the schema and settings of step %d" % (n, n - 1), not left and not gone,
              {"differs": {d: (before[d.split(" ", 1)[0]].get(d.split(" ", 1)[1]), after[d.split(" ", 1)[0]].get(d.split(" ", 1)[1]))
                           for d in left[:6]}, "named but not left": gone, "core_fill_may": after["fill_may grants"]["acl"]}); seen += 1
    run(DB, os.path.join(STEPS, "%d.sql" % n))
finish("undos", C, "%d undo files from step %d, each against the step before" % (seen, FIRST), {"undo_files": seen}, "invented records")
