"""lc.py · shared by the lifecycle repro tests (core/tests/4N_lc_*.py): the lifecycle findings,
read from the code as built, turned into failing tests.

Each test sets up the smallest state, performs the removal, and asserts what the lifecycle invariants require:
  I1 no leftovers · I2 no duplicates · I3 no losses.
They are expected to FAIL on today's code: each failing check is the finding reproduced. A check that passes is a finding that
did not reproduce, and its detail says why. Not core code: no rule and no schema lives here.

Where each finding is tested, and how to run it (the build host, from the repository root):
  F1 F2 F3 F4 F5 F8 F9 F11(a,b)   core/tests/40-47_lc_*.py      CHECK_ONLY="40 41 42 43 44 45 46 47" core/check/root/stand/stand.sh run check
  F2 (test-delete) F3 F6 F7       core/api/lifecycle_test.py     on an own API stand: STAND_NAME=… PGPORT=… API_PORT=… WEBAPP_PORT=…
                                                                 core/api/stand-up.sh db, api, seed; then BRAIN_DSN, BRAIN_SU_DSN,
                                                                 BRAIN_SIGNER_KEY, BRAIN_PUBKEY set, .venv/bin/python core/api/lifecycle_test.py
  F11 (loader)                    stand-seed/load_lifecycle_test.py           .venv/bin/python stand-seed/load_lifecycle_test.py
  F12 F13 F14 F15 F17 F18         core/tests/48-53_lc_*.py      CHECK_ONLY="48 49 50 51 52 53" core/check/root/stand/stand.sh run check
  F16                             core/api/lifecycle_automations_test.py    python3 core/api/lifecycle_automations_test.py
Until the spec's delete verb (scope O2) and uninstall (Q8) are built, shared/checks fails on these on purpose: they are their acceptance
tests (F12-F18 included: evidence page revision 4)."""
import json, os
import psycopg
from lib import *
import sys; sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
LIMITS = os.path.join(seed_root(), "product", "operator", "limits.json")     # W0's seeded Limits record (REPO: core/tests/lib.py L7)

J = json.dumps


def world(db):
    """a fresh brain with only an operator: the operator's person node, "all" (its creator the operator), core_operator_id and the
    worker's identity (W3: the operator's node at key core:worker, its own creator, in core_worker_id), as core/bootstrap.sql makes them (the owner writes "all"'s one row, the caller still the operator)."""
    w = World(db)
    op = w.person(1, J({"kind": "Person", "name": "operator"}))
    w.mk(op, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
    w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (op,))
    wk = w.run(op, "SELECT core_key_id('core:worker')::text")[0][0]     # W3: the worker's identity at the operator's seed key
    w.run(wk, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),))
    w.run_owner(op, "SELECT core_worker_repair()")
    lim = w.run(op, "SELECT core_key_id('operator:limits')::text")[0][0]          # the id from the core, as the operator
    w.mk(op, "INSERT INTO node (id, body) VALUES (%s, %s)", (lim, open(LIMITS).read()))   # the seeded Limits record, as the operator
    og = w.run(op, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "Operator"}),))[0][0]
    w.link(op, op, og, MEMBER)                                                    # the operator's rights are its group's (bootstrap.sql)
    return w, op


def person(w, n, name):
    return w.person(n, J({"kind": "Person", "name": name}))


def new(w, caller, body):
    """a node the caller creates (core_node_new): the caller is its creator and holds its first change link"""
    return w.run(caller, "SELECT core_node_new(%s)::text", (J(body) if isinstance(body, dict) else body,))[0][0]


def group(w, admin, name="g"):
    """a Group the admin creates, sees itself, the admin its first member"""
    g = new(w, admin, {"kind": "Group", "name": name})
    w.link(admin, g, g, SEE)
    w.link(admin, admin, g, MEMBER)
    return g


def erase(w, who, h="lc-erase"):
    """core_erase_self as `who`, through core_app as the API runs it (doors.erase_signed). -> ("done", receipt) | ("refused", msg)"""
    try:
        with As(w.app, who) as c:
            return "done", c.execute("SELECT core_erase_self(%s)", (h + ":" + who,)).fetchone()[0]
    except psycopg.Error as e:
        return "refused", str(e).split("\n")[0][:200]


def erased(w, who):
    return w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'erase' AND body->>'op' = 'erase'", (who,)) > 0


# a holder someone can act as (rule 3 as it runs today, 25-authority.sql:42-55), minus erased people: "all", a live identity,
# or a node with at least one member
ACTOR = """(h = '00000000-0000-0000-0000-000000000001'::uuid
   OR (EXISTS (SELECT 1 FROM core_identity i WHERE i.id = h)
       AND NOT EXISTS (SELECT 1 FROM fact e WHERE e.node = h AND e.source = 'erase' AND e.body->>'op' = 'erase'))
   OR EXISTS (SELECT 1 FROM link m WHERE m.dst = h AND m.kind = 1))"""

STRANDED = """SELECT n.id::text FROM node n
 WHERE n.id <> '00000000-0000-0000-0000-000000000001'::uuid
   AND NOT EXISTS (SELECT 1 FROM fact e WHERE e.node = n.id AND e.source = 'erase' AND e.body->>'op' = 'erase')   -- a tombstone is kept by design
   AND NOT EXISTS (SELECT 1 FROM link l CROSS JOIN LATERAL (SELECT l.src AS h) x
                    WHERE l.kind = 3 AND l.until IS NULL AND %s
                      AND l.dst = ANY (ARRAY[n.id] || ARRAY(SELECT c.anc FROM closure c WHERE c.node = n.id AND c.kind = 5)))
 ORDER BY n.seq""" % ACTOR


def stranded(w):
    """nodes no one can change: no lasting change link, on the node or on a collection it is in, from a holder someone can act as
    (the erased person's tombstone and "all" are not counted)"""
    return [r[0] for r in w.rows(STRANDED)]


def changes(w, who, n):
    """may `who` change n (core_changes_as: direct, through groups, through containers)"""
    return w.one("SELECT core_changes_as(%s, %s)", (who, n))


def verify_faults(w):
    """the sum of every core_*check that verify runs (core_report.verify_report), synchronous_commit left out (the stand runs it off)"""
    return w.one("SELECT coalesce(sum(faults), 0) FROM core_report.verify_report() WHERE name <> 'synchronous_commit'")


def num(expected, actual):
    return "expected %s, actual %s" % (expected, actual)
