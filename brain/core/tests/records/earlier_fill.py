"""The fill of the earlier texts and the writers agree (core/sql/records/history.sql, node_rev).
1. A brain whose edits are older than the table: its check counts no fault while the fill runs, and names every missing row.
2. The fill runs in small batches while people edit records and one of them erases themselves: afterwards every edit that keeps its text
   has its row, the erased person's texts are not there, and the check finds 0.
3. The drain that runs all the time goes on with the fill by itself.
4. Repair: a wrong text and a row whose edit is gone are found, put right, and nothing else changes."""
import json, threading
from lib import *

su, app = fresh_db("core_earlier_fill"); w = World("core_earlier_fill", su, app); C = Checks()
OP = w.person(9500, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))   # an erase needs one
A = w.person(9501, "writer"); B = w.person(9502, json.dumps({"kind": "Person", "name": "leaves"}))
recs = [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Note', 'i', g)::text)::text FROM generate_series(1, 400) g")]
mine = [r[0] for r in w.run(B, "SELECT core_node_new(json_build_object('kind', 'Note', 'secret', g)::text)::text FROM generate_series(1, 50) g")]
EDIT = "UPDATE node SET body = (body::jsonb || jsonb_build_object('e', rev))::text, rev = rev + 1 WHERE id = ANY (%s::uuid[])"
for _ in range(3): w.run(A, EDIT, (recs,)); w.run(B, EDIT, (mine,))
check = lambda: w.one("SELECT core_node_rev_check()")
missing = lambda: w.one("SELECT count(*) FROM core_node_rev_diff() WHERE what = 'missing'")


def older():
    """the brain as it was before the table: no rows, and the fill switched on"""
    su.execute("DELETE FROM node_rev"); su.execute("DELETE FROM core_setting WHERE key IN ('node_rev_filled', 'node_rev_fill')")
    su.execute("INSERT INTO core_setting (key, value) VALUES ('node_rev_fill', '{}')")


# 1
older()
C.add("1. before the fill: no fault counted, every edit named missing", check() == 0 and missing() == 3 * 450, (check(), missing()))

# 2
stop = threading.Event()
def edits():
    c = app_conn("core_earlier_fill")
    while not stop.is_set(): w.run(A, EDIT, (recs[:40],), c=c)
    c.close()
def fill():
    c = connect("core_earlier_fill")
    while not c.execute("SELECT EXISTS (SELECT 1 FROM core_setting WHERE key = 'node_rev_filled')").fetchone()[0]:
        c.execute("SELECT core_node_rev_fill_more(1)")
    c.close()
su.execute("SET session_replication_role = replica")   # more history, so the fill takes many batches
su.execute("INSERT INTO fact (node, body, source, by) SELECT r::uuid, jsonb_build_object('kind', 'note', 'g', g), 'plain', %s "
           "FROM unnest(%s::text[]) r, generate_series(1, 20) g", (A, recs))
su.execute("SET session_replication_role = origin")
t1, t2 = threading.Thread(target=edits), threading.Thread(target=fill); t1.start(); t2.start()
w.run(B, "SELECT core_erase_self(%s)", ("hash-fill-2",))
t2.join(); stop.set(); t1.join()
C.add("2. after a fill that raced with edits and an erase: filled, and the check finds 0",
      w.one("SELECT EXISTS (SELECT 1 FROM core_setting WHERE key = 'node_rev_filled')") and check() == 0, check())
C.add("...no row missing, none left of the erased person", missing() == 0
      and w.one("SELECT count(*) FROM node_rev WHERE node = ANY (%s::uuid[]) OR prev LIKE '%%secret%%'", ([B] + mine,)) == 0
      and w.one("SELECT count(*) FROM node WHERE id = ANY (%s::uuid[])", (mine,)) == 0)

# 3
older()
with As(app, A) as c:
    for _ in range(20):
        c.execute("SELECT * FROM core_search_drain(500, 2000)")
C.add("3. the drain goes on with the fill by itself", check() == 0 and missing() == 0
      and w.one("SELECT EXISTS (SELECT 1 FROM core_setting WHERE key = 'node_rev_filled')"), (check(), missing()))

# 4
rows = w.one("SELECT md5(string_agg(v::text, '' ORDER BY node, rev)) FROM node_rev v")
su.execute("UPDATE node_rev SET prev = 'wrong' WHERE (node, rev) = (SELECT node, rev FROM node_rev ORDER BY node, rev LIMIT 1)")
su.execute("INSERT INTO node_rev (node, rev, by, prev) VALUES (%s, 99, %s, 'left over')", (recs[0], A))
found = check(); fixed = w.one("SELECT core_node_rev_repair()")
C.add("4. repair: a wrong text and a row whose edit is gone are found and put right, nothing else changes",
      found == 2 and fixed == 2 and check() == 0 and w.one("SELECT md5(string_agg(v::text, '' ORDER BY node, rev)) FROM node_rev v") == rows, (found, fixed))
C.add("...node_rev is closed to the application", not w.one("SELECT has_table_privilege('core_app', 'node_rev', 'select')")
      and not w.one("SELECT has_table_privilege('core_app', 'node_rev', 'insert')"))
su.close(); app.close()
finish("earlier_fill", C, "the fill of the earlier texts agrees with the writers after racing with edits and an erase",
       {"edits": 3 * 450}, "core/sql; history made before the table by deleting its rows as the stand's superuser")
