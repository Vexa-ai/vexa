"""The tables made from the truth: each is what the truth says after ordinary writes, says so when it is not, and can be put right.
  1 after writes of every sort nothing differs, and the view, the count and the repair know the same tables;
  2 a row taken out, a row too many and a row changed are each counted, and a repair puts back exactly what was there;
  3 a head names a record's kind as the rest of the core reads it, whatever the text;
  4 nobody but the owner reads or calls any of it."""
import json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

w = World("core_prepared"); C = Checks(); J = json.dumps
A, B = w.person(1, J({"kind": "Person", "name": "anna"})), w.person(2, J({"kind": "Person", "name": "ben"}))
w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (A,))
owner = lambda sql, p=None: w.run_owner(A, sql, p)
names = [r[0] for r in w.rows("SELECT name FROM core_prepared() ORDER BY name")]
off = lambda: {n: owner("SELECT prepared_difference(%s)", (n,))[0][0] for n in names}
well = {n: 0 for n in names}

w.run(A, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["pages"]}),))
team = w.node(A, 10, J({"kind": "Group", "name": "team"})); w.link(A, A, team, MEMBER); w.join(A, B, team)
box = w.node(A, 11, J({"kind": "Collection", "name": "box"})); w.link(A, team, box, SEE)
notes = [w.node((A, B)[i % 2], 100 + i, J({"kind": "Note", "name": "note %d" % i, "pages": i})) for i in range(12)]
for n in notes[::2]: w.link(A, n, box, IN)
w.run(A, "SELECT core_end(%s, 'done')", (notes[4],))
w.must(B, "UPDATE node SET body = %s, rev = 2 WHERE id = %s", (J({"kind": "Plan", "name": "moved"}), notes[1]))
odd = ["words", "", "   ", "{", '{"kind": ', '["Note"]', '{"kind": ["Note"]}', '{"kind": 7}', '{"kind": null}', '  {"kind": "Note"}', '\n\t{"kind": "Note"}',
       '{"kind": "Note", "kind": "Plan"}', '{"kind": "\\ud83d\\ude00"}', '{"kind": "\\ud83d"}', '{"kind": "Note", "x": "\\u0000"}', '{"a": {"kind": "Note"}}', "7", '"Note"']
odd = [w.node(A, 200 + i, b) for i, b in enumerate(odd)]
queue = w.node(A, 300, J({"kind": "Queue"})); w.link(A, w.node(A, 301, J({"kind": "Item"})), queue, IN)
w.run(None, "SELECT * FROM core_search_drain(500, 10000)")
C.add("1 after every sort of write each is what the truth says", off() == well, off())
C.add("1 each is complete", w.one("SELECT bool_and(complete) FROM core_prepared()"))
C.add("1 a repair of what is right changes nothing", {n: owner("SELECT prepared_repair(%s)", (n,))[0][0] for n in names} == well)
try: owner("SELECT prepared_repair('node')"); no = None
except psycopg.Error as e: no = e.sqlstate
C.add("1 a table that is not one of them is refused", no == "22023", no)

KEY = {"closure": "node", "node_end": "node", "node_head": "node", "cgrant": "dst", "search_idx": "node", "sort_key": "node", "queue_open": "item"}
CHANGED = {"node_head": "UPDATE node_head SET kind = 'Wrong' WHERE node = %s", "sort_key": "UPDATE sort_key SET seq = seq + 1 WHERE node = %s",
           "closure": "UPDATE closure SET paths = paths + 1 WHERE node = %s"}
table = lambda n: sorted(r[0] for r in w.rows("SELECT to_jsonb(t)::text FROM %s t" % n))
C.add("2 every one of them is tried", sorted(KEY) == names, names)
for n in names:
    was = table(n); at = w.one("SELECT %s::text FROM %s ORDER BY 1 LIMIT 1" % (KEY[n], n))
    def with_triggers_off(sql, p):
        with w.su.transaction():
            w.su.execute("SET LOCAL session_replication_role = replica"); w.su.execute(sql, p)
    with_triggers_off("DELETE FROM %s WHERE %s = %%s" % (n, KEY[n]), (at,))
    gone = owner("SELECT prepared_difference(%s)", (n,))[0][0]; mended = owner("SELECT prepared_repair(%s)", (n,))[0][0]
    C.add("2 %s: rows taken out are counted and put back" % n, gone > 0 and mended >= gone and table(n) == was, (gone, mended, len(was), len(table(n))))
    if n in CHANGED:
        with_triggers_off(CHANGED[n], (at,)); bad = owner("SELECT prepared_difference(%s)", (n,))[0][0]; owner("SELECT prepared_repair(%s)", (n,))
        C.add("2 %s: a row that says something else is counted and put right" % n, bad > 0 and table(n) == was, bad)
with w.su.transaction(): w.su.execute("SET LOCAL session_replication_role = replica"); w.su.execute("INSERT INTO node_head VALUES (gen_random_uuid(), 'Note', 1, now(), 1)")
C.add("2 node_head: one with no record is counted and goes", owner("SELECT prepared_difference('node_head')")[0][0] == 1
      and owner("SELECT prepared_repair('node_head')")[0][0] == 1 and off() == well)

apart = w.rows("SELECT n.id::text FROM node n JOIN node_head h ON h.node = n.id WHERE h.kind IS DISTINCT FROM b2_json(n.body) ->> 'kind'")
C.add("3 a head's kind is the kind the core reads, for every text", not apart and w.one("SELECT count(*) FROM node_head WHERE node = ANY (%s::uuid[])", (odd,)) == len(odd), apart)

for sql in ("SELECT * FROM prepared", "SELECT * FROM core_prepared()", "SELECT prepared_difference('closure')", "SELECT prepared_repair('closure')", "SELECT * FROM core_node_head_diff()"):
    C.add("4 not for a caller: " + sql, "permission denied" in w.act(A, sql), w.act(A, sql))
finish("prepared", C, "every table made from the truth is what the truth says, says so when it is not, and can be put right")
