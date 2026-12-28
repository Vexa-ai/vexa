"""Made tables (core/sql/operating/made.sql): every table made from node, link and fact is listed once, can be checked and made again.
  1 each listed table has its rebuild and its check; the register is whole
  2 on a brain where people worked, every check is 0 and no row names a record that is gone
  3 a planted fault in a made table is counted by its own check alone, and one rebuild puts it right
  4 the rebuild runs only with the door shut, and never for the application"""
import json
from lib import *

w = World("core_made_tables"); C = Checks(); J = json.dumps
A, B = w.person(9891, "maker"), w.person(9892, "a member")
diff = lambda: {r[0]: r[1] for r in w.rows("SELECT name, differences FROM core_made_differences()")}

# 1 the register
names = [r[0] for r in w.rows("SELECT name FROM core_made() ORDER BY place")]
C.add("1 the register names each table once", len(names) == len(set(names)) and "node_now" in names and "closure" in names, names)
C.add("1 every listed table has its rebuild and its check", w.one("SELECT core_made_check()") == 0)

# 2 a working brain
G = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "g"}),))[0][0]
w.join(A, B, G)
for i in range(5):
    n = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Card", "n": i}),))[0][0]
    w.link(A, n, G, IN)
    w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "n": i, "v": 2}), n))
C.add("2 every check is 0 after people worked", all(v == 0 for v in diff().values()), diff())
C.add("2 no row names a record that is gone", w.one("SELECT core_orphans_check()") == 0)

# 3 a fault is found and put right
w.run_owner(A, "UPDATE node_now SET kind = 'Wrong' WHERE node = %s", (n,))
d = diff()
C.add("3 the fault is counted by its own table alone", d["node_now"] == 1 and all(v == 0 for k, v in d.items() if k != "node_now"), d)
w.app.close()
w.su.execute("SELECT core_made_rebuild()")
C.add("3 one rebuild puts it right", all(v == 0 for v in diff().values()), diff())

# 4 the door
w.app = app_conn(w.db)
try:
    w.su.execute("SELECT core_made_rebuild()"); refused = ""
except psycopg.Error as e: refused = str(e)
C.add("4 the rebuild waits for a shut door", "door shut" in refused, refused)
C.add("4 the application may not run it", w.act(A, "SELECT core_made_rebuild()").startswith("refused"))
finish("made_tables", C, "every made table is listed, checked and made again from the truth")
