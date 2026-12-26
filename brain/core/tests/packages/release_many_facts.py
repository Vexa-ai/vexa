"""A release that ends a record on which a great many facts lie, as the runs of an automation do: it asks who made and edited it, and reads those
facts alone (core/sql/packages/apply.sql, core_apply_diff). The runs stay, and somebody else's edit is still found."""

from lib import *
import json

C = Checks(); J = json.dumps; DB = "core_release_many_facts"; RUNS = 20000
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9971, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
WORKER, ANA = (w.person(9972 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("worker", "Ana")))


def release(v, notes):
    s = "setup:Notes:%d" % v; rel = "Notes@%d.0.0" % v
    return [{"package": "Notes", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": "Notes", "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": "Notes", "version": "%d.0.0" % v, "digest": rel, "types": [], "names": {}, "members": [], "public": [], "contributions": [], "uses": {}},
         "grants": [{"kind": "see", "holder": ALL}]},
        {"key": "installed:notes", "body": {"kind": "Installed", "package": "Notes", "version": "%d.0.0" % v, "release": rel, "digest": rel}, "grants": [{"kind": "see", "holder": ALL}]}] + [
        {"key": "notes:%d" % i, "body": {"kind": "Page", "name": "note %d" % i}, "links": [{"kind": "in", "dst_key": s}]} for i in notes]}]


def look(rel):
    """the answer, and how many rows of the change record it read"""
    with As(w.su, OP) as x:
        x.execute("SET LOCAL statement_timeout = 0"); a = x.execute("SELECT core_apply(%s::json, only_try => true)", (J(rel),)).fetchone()[0]
        return a, x.execute("SELECT idx_tup_fetch + seq_tup_read FROM pg_stat_xact_user_tables WHERE relname = 'fact'").fetchone()[0]


w.run(OP, "SELECT core_apply(%s::json, only_these => ARRAY['new', 'changed', 'gone', 'gains', 'loses'])", (J(release(1, (0, 1))),))
gone = str(w.one("SELECT node FROM fact WHERE source = 'core' AND body->>'op' = 'node.create' AND body->>'key' = 'notes:1'"))
_, few = look(release(2, (0,)))
w.su.execute("SET session_replication_role = replica")
w.su.execute("INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'run', 'state', 'done', 'n', i), 'worker', %s FROM generate_series(1, %s) i", (gone, WORKER, RUNS))
w.su.execute("SET session_replication_role = origin"); w.su.execute("VACUUM ANALYZE fact")
a, many = look(release(2, (0,)))
C.add("the record is ended", [c["key"] for c in a["changes"] if c["change"] == "gone"] == ["notes:1"] and not a["in_the_way"], a["changes"])
C.add("its runs are not read: at most the 1,000 that are counted as other people's, a few times", many - few <= 3000, (few, many))
w.run(OP, "SELECT core_apply(%s::json, only_these => ARRAY['new', 'changed', 'gone', 'gains', 'loses'])", (J(release(2, (0,))),))
C.add("they stay", w.one("SELECT count(*) FROM fact WHERE node = '%s' AND body->>'kind' = 'run'" % gone) == RUNS and w.one("SELECT count(*) FROM node_end WHERE node = '%s'" % gone) == 1)
finish("release_many_facts", C, "a release that ends a record with many facts reads those of who made and edited it")
