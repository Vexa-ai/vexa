"""lc.py · shared by the tests of a record's and a person's life in a brain, up to the erase (in records/, access/, work/ and
73_read_path.py). A removal must leave no leftovers, make no duplicates and lose nothing that should stay.

It gives them a fresh brain with an operator, people, records and groups, the erase as the API runs it, and the checks used after a
removal: who may still change what, which nodes are left with nobody to change them, and the faults the core's own verify reports.
Not core code: no rule and no schema lives here."""
import json, os
import psycopg
from lib import *
import sys; sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "stand"))); from fixtures.limits import limits_text   # noqa: E402 (brain/shared/stand/)

J = json.dumps


def world(db):
    """a fresh brain with only an operator: the operator's person node, "all" (its creator the operator), core_operator_id and the
    worker's identity (the operator's node at key core:worker, its own creator, in core_worker_id), as core/sql/first-operator.sql makes them (the owner writes "all"'s one row, the caller still the operator)."""
    w = World(db)
    op = w.person(1, J({"kind": "Person", "name": "operator"}))
    w.mk(op, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
    w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (op,))
    wk = w.run(op, "SELECT core_key_id('core:worker')::text")[0][0]     # the worker's identity at the operator's seed key
    w.run(wk, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),))
    w.run_owner(op, "SELECT core_worker_repair()")
    lim = w.run(op, "SELECT core_key_id('operator:limits')::text")[0][0]          # the id from the core, as the operator
    w.mk(op, "INSERT INTO node (id, body) VALUES (%s, %s)", (lim, limits_text()))   # the Limits record a fresh install writes, as the operator
    og = w.run(op, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "Operator"}),))[0][0]
    w.link(op, op, og, MEMBER)                                                    # the operator's rights are its group's (first-operator.sql)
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


# a holder someone can act as (core/sql/access/guard.sql: a node always keeps a lasting change link from such a holder), erased
# people left out: "all", a live identity, or a node with at least one member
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
