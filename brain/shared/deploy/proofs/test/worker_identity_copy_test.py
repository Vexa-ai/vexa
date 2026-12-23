"""shared/deploy/proofs/test/worker_identity_copy_test.py · W3 (the worker's own identity): the migration on a copy of a live database.
Never production: WORKER_COPY_DSN is a restored copy on your own Postgres (its superuser); the test refuses a DSN that names no copy.
  8  migrate's upgrade path brings the copy to W3's step, which writes no data (nodata): before core_worker_ensure() core_worker() is
     NULL and the operator's worker record is still written (rolled back); brain-api's start calls core_worker_ensure() once (here
     as core_app, as the listener's session does), a second call changes nothing; then: one node at core_worker(), one core_worker_id row, change on worker:queue,
     worker:automations and worker:stops (the last where the copy has it: W0b's tree), core_worker_check() 0; and the worker claims
     worker:queue's open items (core_claim as the worker, inside a transaction rolled back: the copy is left as it was).
Settings, each required (no default): WORKER_COPY_DSN, WORKER_TREE (a checkout with W3 applied: its shared/deploy/run/migrate, migrations
and core/sql). Run values.worker_on false on the copy's side: nothing else attached to it.

  python3 shared/deploy/proofs/test/worker_identity_copy_test.py"""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
DSN, TREE = os.environ.get("WORKER_COPY_DSN"), os.environ.get("WORKER_TREE")
if not DSN or not TREE: sys.exit("set WORKER_COPY_DSN (a restored copy on your own Postgres) and WORKER_TREE (no default)")
if "copy" not in DSN: sys.exit("WORKER_COPY_DSN must name a copy (its dbname carries «copy»); never production")
import psycopg
from client import Checks
C = Checks()

# migrate as in the image, with SQL_SHA computed the way shared/deploy/Dockerfile L33 computes it (the tree is mounted read-only)
mig = open(os.path.join(TREE, "shared", "deploy", "run", "migrate")).read().replace(
    "$(cat shared/deploy/SQL_SHA)", "$(sha256sum core/sql/[0-9]*.sql | sha256sum | cut -c1-16)")
r = subprocess.run(["docker", "run", "--rm", "--network", "host", "-v", os.path.abspath(TREE) + ":/app:ro", "-w", "/app",
                    "-e", "MIGRATE_DSN=" + DSN, "postgres:16", "bash", "-c", mig], capture_output=True, text=True)
C.add("8 migrate's upgrade path reaches W3's step on the copy", r.returncode == 0, (r.stdout + r.stderr)[-600:])

with psycopg.connect(DSN) as c:                                  # step 42 writes no data: nothing of the identity before ensure
    c.execute("SET statement_timeout = '30s'")
    op = c.execute("SELECT core_operator()::text").fetchone()[0]
    C.add("8 after migrate, before ensure: core_worker() is NULL (the step wrote no row)", c.execute("SELECT core_worker()").fetchone()[0] is None
          and c.execute("SELECT count(*) FROM core_worker_id").fetchone()[0] == 0)
    q0 = c.execute("SELECT core_key_id_of(%s, 'worker:queue')", (op,)).fetchone()[0]
    c.execute("SET LOCAL ROLE core_app"); c.execute("SELECT set_config('core.caller', %s, true)", (op,))
    try: c.execute("SELECT core_worker_record(%s, '{}')", (q0,)); old_ok = True
    except psycopg.Error: old_ok = False
    C.add("8 before ensure: the operator's worker record is still written (code of step 41 runs on step 42; rolled back)", old_ok)
    c.rollback()
    c.execute("SET LOCAL ROLE core_app")
    made = c.execute("SELECT core_worker_ensure()").fetchone()[0]; c.commit()
    c.execute("SET LOCAL ROLE core_app")
    again = c.execute("SELECT core_worker_ensure()").fetchone()[0]; c.commit()
    C.add("8 core_worker_ensure() makes the identity once (true), a second call changes nothing (false)", made is True and again is False, (made, again))
    c.execute("SET statement_timeout = '30s'")
    c.execute("SELECT set_config('core.caller', %s, true)", (op,))
    wk, chk = c.execute("SELECT core_worker()::text, core_worker_check()").fetchone()
    want = c.execute("SELECT core_key_id('core:worker')::text").fetchone()[0]
    C.add("8 core_worker() is the operator's key core:worker, the check 0", wk == want and chk == 0, (wk, want, chk))
    C.add("8 one node at that id, its own creator", c.execute("SELECT count(*) FROM node WHERE id = %s AND by = %s", (wk, wk)).fetchone()[0] == 1)
    C.add("8 one core_worker_id row", c.execute("SELECT count(*) FROM core_worker_id").fetchone()[0] == 1)
    cols = {k: c.execute("SELECT core_key_id(%s)::text", (k,)).fetchone()[0] for k in ("worker:queue", "worker:automations", "worker:stops")}
    have = {k for k, n in cols.items() if c.execute("SELECT count(*) FROM node WHERE id = %s", (n,)).fetchone()[0]}
    got = {k for k in have if c.execute("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (wk, cols[k])).fetchone()[0] == 1}
    C.add("8 change on each of its collections the copy has (worker:stops on W0b's tree only)",
          {"worker:queue", "worker:automations"} <= have and got == have, (sorted(have), sorted(got)))
    C.add("8 a member of nothing", c.execute("SELECT count(*) FROM link WHERE src = %s AND kind <> 3", (wk,)).fetchone()[0] == 0)
    q = cols["worker:queue"]
    n_open = c.execute("SELECT count(*) FROM queue_open WHERE queue = %s", (q,)).fetchone()[0]
    c.execute("SET LOCAL ROLE core_app"); c.execute("SELECT set_config('core.caller', %s, true)", (wk,))
    claimed = c.execute("SELECT item FROM core_claim(%s, 60)", (q,)).fetchall()
    C.add("8 the worker claims worker:queue's open items (one, when there are any; rolled back)", bool(claimed) == bool(n_open), (n_open, claimed))
    c.rollback()
C.done("worker identity copy")
