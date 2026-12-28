"""A package's releases past its newest three, none in force, keep their heads only, and so do their earlier texts
(core/sql/packages/release/ends.sql, core_releases_trim, called at the end of core_apply). What is in force stays whole however old;
a person's own record is never cut, and nobody but that function can mark a record for it (records/earlier-texts.sql, core_trimming)."""

from lib import *
import json

C = Checks(); J = json.dumps; DB = "core_release_trim"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9981, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ANA = w.person(9982, J({"kind": "Person", "name": "Ana"}))
BIG = ["type %d " % i + "x" * 200 for i in range(40)]          # what a release carries, and its head does not


def release(pkg, v, in_force):
    rel = "%s@%d.0.0" % (pkg, v); s = "setup:%s:%d" % (pkg, v)
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": pkg, "version": "%d.0.0" % v, "digest": rel, "types": BIG, "names": {},
                                           "members": [], "public": [], "contributions": [], "uses": {}}, "grants": [{"kind": "see", "holder": ALL}]},
        {"key": "installed:" + pkg.lower(), "body": {"kind": "Installed", "package": pkg, "version": "%d.0.0" % in_force, "release": "%s@%d.0.0" % (pkg, in_force),
                                                     "digest": "%s@%d.0.0" % (pkg, in_force)}, "grants": [{"kind": "see", "holder": ALL}]}]}]


def apply(rel):
    try:
        return w.run(OP, "SELECT core_apply(%s::json, only_these => ARRAY['new', 'changed', 'gone', 'gains', 'loses'])", (J(rel),))[0][0]
    except psycopg.Error as e:
        return ("refused", e.sqlstate, e.diag.message_primary, e.diag.message_detail)


def body(pkg, v):
    n = w.one("SELECT core_apply_id(%s, NULL, %s)", (OP, "release:%s@%d.0.0" % (pkg, v)))
    return n, json.loads(w.one("SELECT body FROM node WHERE id = %s", (n,)))


# a person's own records, made by hand: one shaped like a release, one plain; the operator's own hand-made one too
mine = [w.run(ANA, "SELECT core_node_new(%s)", (J({"kind": "PackageRelease", "package": "Notes", "version": "0.1.0", "digest": "x", "types": BIG}),))[0][0],
        w.run(ANA, "SELECT core_node_new(%s)", (J({"kind": "Page", "name": "Ana's page", "text": "y" * 3000}),))[0][0],
        w.run(OP, "SELECT core_node_new(%s)", (J({"kind": "PackageRelease", "package": "Notes", "version": "0.2.0", "digest": "z", "types": BIG}),))[0][0]]
before = {str(n): w.one("SELECT body FROM node WHERE id = %s", (n,)) for n in mine}

for v in range(1, 7):
    a = apply(release("Notes", v, v))
    if not isinstance(a, dict): raise SystemExit("apply refused: %s" % (a,))
    C.add("Notes %d.0.0 applied" % v, isinstance(a, dict) and not a.get("in_the_way"), a)
for v in range(1, 6):                                                  # Pin: its first release stays in force while four more come
    a = apply(release("Pin", v, 1))
    if not isinstance(a, dict): raise SystemExit("apply refused: %s" % (a,))
    C.add("Pin %d.0.0 applied, 1.0.0 still in force" % v, isinstance(a, dict) and not a.get("in_the_way"), a)

whole = lambda b: b.get("types") == BIG
cut = lambda b: set(b) == {"kind", "package", "version", "digest", "trimmed"} and b["trimmed"] is True
notes = {v: body("Notes", v) for v in range(1, 7)}
pins = {v: body("Pin", v) for v in range(1, 6)}
C.add("Notes: the newest three are whole", all(whole(notes[v][1]) for v in (4, 5, 6)), {v: sorted(notes[v][1]) for v in (4, 5, 6)})
C.add("Notes: the three older keep their head only, digest and version as they were",
      all(cut(notes[v][1]) and notes[v][1]["digest"] == "Notes@%d.0.0" % v and notes[v][1]["version"] == "%d.0.0" % v for v in (1, 2, 3)),
      {v: notes[v][1] for v in (1, 2, 3)})
C.add("Pin: 1.0.0, in force, stays whole although four are newer", whole(pins[1][1]), sorted(pins[1][1]))
C.add("Pin: 2.0.0, neither newest nor in force, keeps its head; 3 to 5 whole",
      cut(pins[2][1]) and all(whole(pins[v][1]) for v in (3, 4, 5)), {v: sorted(pins[v][1]) for v in (2, 3, 4, 5)})
ids = [str(notes[v][0]) for v in (1, 2, 3)] + [str(pins[2][0])]
C.add("no earlier text of a cut release holds its body", w.one("SELECT count(*) FROM node_rev WHERE node = ANY(%s::uuid[]) AND prev LIKE '%%type 0 %%'", (ids,)) == 0,
      w.rows("SELECT node::text, rev, length(prev) FROM node_rev WHERE node = ANY(%s::uuid[])", (ids,)))
C.add("each edit still has its earlier text, one to one", w.one("SELECT core_node_rev_check()") == 0)
C.add("no mark is left behind", w.one("SELECT count(*) FROM core_trimming") == 0)
C.add("a person's own records, and the operator's hand-made one, are whole",
      {str(n): w.one("SELECT body FROM node WHERE id = %s", (n,)) for n in mine} == before)

a = apply(release("Notes", 6, 6))
C.add("the same release again is the same: nothing in the way, nothing more cut", isinstance(a, dict) and not a.get("in_the_way")
      and cut(body("Notes", 3)[1]) and whole(body("Notes", 4)[1]), a)


def refused(caller, sql, p=None):
    try:
        w.run(caller, sql, p); return False
    except psycopg.Error as e:
        return e.sqlstate == "42501"


C.add("a person may not call the trim, not even on themselves", refused(ANA, "SELECT core_releases_trim(%s)", (ANA,)) and refused(OP, "SELECT core_releases_trim(%s)", (OP,)))
C.add("a person may neither mark a record for it nor read the marks",
      refused(ANA, "INSERT INTO core_trimming VALUES (pg_current_xact_id(), %s)", (mine[1],)) and refused(ANA, "SELECT count(*) FROM core_trimming"))
finish("release_trim", C, "a package's old releases keep their heads; what is in force and a person's own records stay whole")
