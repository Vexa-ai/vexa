"""The package readers answer from the rows of names and hands exactly as they answer from the history.
  1 a brain with records of every shape an install meets: made by the operator through releases, edited by a person, edited under an
    automation's cause, with statements by others, moved to another key by an alias, ended by a later release, made in a group's names,
    and a person's own; each reader asked of every record twice in one transaction each, from the history and from the rows
  2 whole looks of a next release, and of a release whose keys another package holds, are the same either way
  3 until both fills have ended the readers take the history, asked once a transaction; after, the rows"""
import json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import psycopg
from lib import *

C = Checks(); J = lambda o: json.dumps(o, default=str)
w = World("pkg_rows_read"); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
X = w.person(9962, J({"kind": "Person", "name": "a person"}))
N = int(os.environ.get("ROWS_READ_N", "120"))


def release(pkg, v, n, keep=lambda i: True, extra=()):
    s = "setup:%s/%d" % (pkg.lower(), v)
    recs = [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]},
            {"key": "collection:%s/box" % pkg.lower(), "body": {"kind": "Collection", "name": "box"}, "links": [{"kind": "in", "dst_key": s}]}]
    recs += [{"key": "page:%s/r%d" % (pkg.lower(), i), "body": {"kind": "Page", "name": "r%d" % i, "v": v},
              "links": [{"kind": "in", "dst_key": s}, {"kind": "in", "dst_key": "collection:%s/box" % pkg.lower()}]} for i in range(n) if keep(i)]
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records": recs + list(extra)}]

def apply(releases, only_try=False, rows=None):
    """core_apply as the operator; rows 'on' or 'off' sets how the readers read in that transaction"""
    with As(w.app, OP) as c:
        if rows: c.execute("SELECT set_config('core.pkg_rows', %s, true)", (rows,))
        try:
            d = c.execute("SELECT core_apply(%s::json, only_try => true)", (J(releases),)).fetchone()[0]
            if only_try or not d.get("changes"): return d
            return c.execute("SELECT core_apply(%s::json, looked_at => %s)", (J(releases), d["digest"])).fetchone()[0]
        except psycopg.Error as e: return ("refused", e.sqlstate, e.diag.message_primary, e.diag.message_detail)

def put(releases):
    r = apply(releases)
    if isinstance(r, tuple): raise RuntimeError("setup release refused: %s" % (r,))

def edit(who, n, cause=None):
    with As(w.app, who) as c:
        if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J({"automation": cause, "rev": 1, "item": cause, "depth": 1}),))
        c.execute("UPDATE node SET body = jsonb_set(body::jsonb, '{edited}', to_jsonb(rev))::text, rev = rev + 1 WHERE id = %s", (n,))

# ---- 1. the records
put(release("M", 1, N)); put(release("Q", 1, N // 2))
page = lambda pkg, i: w.one("SELECT core_apply_id(%s, NULL, %s)", (OP, "page:%s/r%d" % (pkg, i)))
ms = [page("m", i) for i in range(N)]
auto = w.run(OP, "SELECT core_node_new(%s)", (J({"kind": "Automation", "name": "a"}),))[0][0]
for n in ms[: N // 4]: w.link(OP, X, n, CHANGE)
for n in ms[: N // 8]: edit(X, n)                                            # edited by a person
for n in ms[N // 8: N // 4]: edit(OP, n, cause=auto)                         # edited by the operator under an automation's cause
for n in ms[N // 4: N // 2]: edit(OP, n); edit(OP, n)                        # edited by the operator alone
for n in ms[: N // 4: 3]: w.run(X, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 1}', 'plain')", (n,))   # stated on by others
for n in ms[N // 2: N // 2 + 4]: w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 2}', 'plain')", (n,))
for i, n in enumerate(ms[N // 2: N // 2 + N // 8]):                          # moved: another key now names it
    w.run(OP, "SELECT core_key_alias(NULL, %s, %s)", ("page:m/moved%d" % i, n))
G = w.run(OP, "SELECT id FROM core_node_key('group:g', %s)", (J({"kind": "Group", "name": "g"}),))[0][0]
w.link(OP, OP, G, MEMBER)
spaced = [w.run(OP, "SELECT id FROM core_node_space_key(%s, %s, %s)", (G, "page:m/in-g%d" % i, J({"kind": "Page", "name": "g%d" % i})))[0][0] for i in range(N // 8)]
w.run(OP, "SELECT core_key_alias(%s, 'page:m/g-alias', %s)", (G, spaced[0]))
own = [w.run(X, "SELECT id FROM core_node_key(%s, %s)", ("page:x/%d" % i, J({"kind": "Page", "name": "x%d" % i})))[0][0] for i in range(N // 8)]
for n in own[:2]: edit(X, n)
caused = []                                                                  # made by the operator under an automation's cause
for i in range(4):
    with As(w.app, OP) as c:
        c.execute("SELECT set_config('core.cause', %s, true)", (J({"automation": auto, "rev": 1, "item": auto, "depth": 1}),))
        caused.append(c.execute("SELECT id FROM core_node_key(%s, %s)", ("page:m/c%d" % i, J({"kind": "Page", "name": "c%d" % i}))).fetchone()[0])
edit(OP, caused[0])                                                          # and one of them edited by the operator later
lent = [w.run(X, "SELECT id FROM core_node_key(%s, %s)", ("page:m/x%d" % i, J({"kind": "Page", "name": "x%d" % i})))[0][0] for i in range(2)]
for n in lent: w.link(X, OP, n, CHANGE); edit(OP, n)                         # made by a person, then written by the operator
put(release("M", 2, N, keep=lambda i: i % 7 != 3))                           # a next version: some records end
put(release("Q", 2, N // 2))

# ---- the readers, side by side
KEY_OLD = """(SELECT f.body FROM fact f WHERE f.node = %(n)s AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1)"""
ASK = """SELECT core_apply_op_written(%(n)s), core_apply_folder(%(n)s, 'setup'), core_apply_folder(%(n)s, 'collection'), core_apply_folder(%(n)s, 'page'),
  (SELECT core_release_may_end(x.id, b2_json(x.body)) FROM node x WHERE x.id = %(n)s),
  (CASE WHEN core_pkg_rows() THEN core_pkg_made_key(%(n)s) ELSE """ + KEY_OLD + """ END)->>'key',
  (CASE WHEN core_pkg_rows() THEN core_pkg_made_key(%(n)s) ELSE """ + KEY_OLD + """ END)->>'space',
  CASE WHEN core_pkg_rows() THEN core_pkg_edited_by_others(%(n)s) ELSE EXISTS (SELECT 1 FROM fact f WHERE f.node = %(n)s AND f.source = 'core'
       AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit' AND NOT core_place_hand(f.by)) END,
  CASE WHEN core_pkg_rows() THEN core_pkg_said_by_others(%(n)s, true) ELSE (SELECT count(*) FROM (SELECT 1 FROM fact f WHERE f.node = %(n)s
       AND f.source <> 'core' AND NOT core_place_hand(f.by) LIMIT 1000) z) END,
  CASE WHEN core_pkg_rows() THEN core_pkg_said_by_others(%(n)s, false) ELSE (SELECT count(*) FROM (SELECT 1 FROM fact f WHERE f.node = %(n)s
       AND f.source <> 'core' AND f.by IS DISTINCT FROM core_keeper_now() LIMIT 1000) z) END,
  CASE WHEN core_pkg_rows() THEN EXISTS (SELECT 1 FROM node_key x WHERE x.node = %(n)s AND x.how = 3) ELSE EXISTS (SELECT 1 FROM fact f
       WHERE f.node = %(n)s AND f.source = 'core' AND f.body->>'op' = 'key.alias') END"""

def asked(rows, sql, params):
    with As(w.su, OP) as c:
        c.execute("SET LOCAL ROLE core_owner"); c.execute("SELECT set_config('core.pkg_rows', %s, true)", (rows,))
        return [tuple(r) for r in c.execute(sql, params).fetchall()]

ids = [r[0] for r in w.rows("SELECT id FROM node ORDER BY id")]
C.add("there are at least 200 records of every shape", len(ids) >= 200 if N >= 120 else True, len(ids))
C.add("the fills are done on a new brain", w.one("SELECT core_names_filled() AND core_now_filled()"))
diff = [(n, a, b) for n in ids for a, b in [(asked("off", ASK, {"n": n}), asked("on", ASK, {"n": n}))] if a != b]
C.add("every record: who wrote it, its folder, whether a release may end it, its key, other hands' edits and statements, an alias: the same",
      not diff, diff[:3])
shapes = w.rows("""SELECT count(*) FILTER (WHERE h.edits > 0 AND h.by <> n.by), count(*) FILTER (WHERE h.caused > 0), count(*) FILTER (WHERE h.said > 0)
                     FROM node_hand h JOIN node n ON n.id = h.node""")[0]
C.add("the shapes are there: edits by another hand, under a cause, statements", all(x > 0 for x in shapes), shapes)
C.add("records the second release ended are there", w.one("SELECT count(*) FROM node_end") > 0)

keys = w.rows("SELECT DISTINCT space, own, key FROM node_key")
IDQ = "SELECT core_apply_id(%(me)s, %(sp)s, %(k)s)"
kd = [(k, me) for sp, own_, k in keys for me in (OP, X)
      for q in [{"me": me, "sp": None if own_ else sp, "k": k}] if asked("off", IDQ, q) != asked("on", IDQ, q)]
C.add("every key, asked by the operator and by a person, names the same record (aliases first)", not kd, kd[:3])

SET = "SELECT id, tx FROM core_release_setups(%(p)s) ORDER BY id"
C.add("the setups of each package are the same", all(asked("off", SET, {"p": p}) == asked("on", SET, {"p": p}) for p in ("M", "Q", "none")),
      [asked("on", SET, {"p": "M"})])
MF = "SELECT core_release_made_first(%(p)s, 'group:g', %(g)s)"
C.add("whether a package made a group first is the same", asked("off", MF, {"p": "M", "g": G}) == asked("on", MF, {"p": "M", "g": G}))

# ---- 2. whole looks
take = [{"key": "page:m/%s" % k, "body": {"kind": "Page", "name": k}, "links": [{"kind": "in", "dst_key": "setup:m/3"}]} for k in ("c0", "c1")]
nxt = release("M", 3, N, keep=lambda i: i % 5 != 1, extra=take)
OWN = "SELECT core_apply_op_written(%(n)s)"
C.add("made by the operator under a cause, or by a person: never the operator's alone, from the history or the rows",
      all(asked(r, OWN, {"n": n}) == [(False,)] for n in caused + lent for r in ("off", "on")),
      [(asked("off", OWN, {"n": n}), asked("on", OWN, {"n": n})) for n in caused + lent])
a, b = apply(nxt, True, "off"), apply(nxt, True, "on")
C.add("the look at a next release is the same from the history and from the rows", a == b, (str(a)[:300], str(b)[:300]))
C.add("... and it takes in none of those records: each stands in the way", not isinstance(a, tuple)
      and {x.get("name") for x in a.get("in_the_way", [])} >= {"page:m/c0", "page:m/c1"}, sorted(x.get("name", "") + " " + x.get("why", "") for x in a.get("in_the_way", []) if "/r" not in x.get("name", "")))
grab = release("Q", 3, 2, extra=[{"key": "page:m/r1", "body": {"kind": "Page", "name": "taken"}, "links": [{"kind": "in", "dst_key": "setup:q/3"}]}])
a, b = apply(grab, True, "off"), apply(grab, True, "on")
C.add("a release that takes a record another package holds is refused or flagged the same way", a == b, (str(a)[:300], str(b)[:300]))
C.add("... and it is not taken silently", isinstance(a, tuple) or any(x.get("package") == "Q" for x in a.get("in_the_way", [])), str(a)[:300])

# ---- 3. while the fills run
w.run_owner(OP, "DELETE FROM core_setting WHERE key = 'node_key_filled'")
with As(w.su, OP) as c:
    c.execute("SET LOCAL ROLE core_owner")
    first = c.execute("SELECT core_pkg_rows()").fetchone()[0]
    c.execute("INSERT INTO core_setting (key, value) VALUES ('node_key_filled', 'true')")
    again = c.execute("SELECT core_pkg_rows()").fetchone()[0]
C.add("an install begun while a fill runs reads the history, and keeps that answer to its end", (first, again) == (False, False), (first, again))
after = w.run_owner(OP, "SELECT core_pkg_rows()")[0][0]
C.add("one begun after the fills ended reads the rows", after is True, after)
w.run_owner(OP, "DELETE FROM core_setting WHERE key = 'node_now_filled'")
with As(w.su, OP) as c:
    c.execute("SET LOCAL ROLE core_owner"); c.execute("SELECT set_config('core.pkg_rows', 'on', true)")
    forced = c.execute("SELECT core_pkg_rows()").fetchone()[0]
w.run_owner(OP, "INSERT INTO core_setting (key, value) VALUES ('node_now_filled', 'true')")
C.add("a session that sets the switch on itself while a fill runs still reads the history", forced is False, forced)
w.run_owner(OP, "DELETE FROM core_setting WHERE key = 'node_now_filled'")
during = apply(nxt, True); w.run_owner(OP, "INSERT INTO core_setting (key, value) VALUES ('node_now_filled', 'true')")
C.add("the look while a fill runs is the look from the history", during == apply(nxt, True, "off"))
finish("rows_read", C, "the package readers answer from names and hands as from the history")
