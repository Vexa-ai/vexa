"""The day a record was last used (core/sql/records/life.sql): one column of its head, always on.
  1 a write of its text, a person's statement on it and its opening by someone who may see it move the day to today
  2 the Brain's own work on it (the worker, the queue, the core) does not; nor an opening by someone who may not see it
  3 the day only moves forward; who used it is never kept"""
import json
from lib import *

w = World("core_used_day"); C = Checks(); J = json.dumps
A, E = w.person(9881, "maker"), w.person(9882, "a stranger")
new = lambda: w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Card"}),))[0][0]
day = lambda n: w.one("SELECT (current_date - used_on) FROM node_now WHERE node = %s", (n,))
back = lambda n, d: w.su.execute("UPDATE node_now SET used_on = current_date - %s WHERE node = %s", (d, n))

# 1 a use
P = new(); back(P, 100)
w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "v": 2}), P))
C.add("1 a write of its text is a use today", day(P) == 0, day(P))
back(P, 100); w.run(A, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": \"seen\"}', 'plain')", (P,))
C.add("1 a person's statement is a use today", day(P) == 0, day(P))
back(P, 100); w.run(A, "SELECT core_used(ARRAY[%s]::uuid[])", (P,))
C.add("1 an opening by its maker is a use today", day(P) == 0, day(P))

# 2 not a use
back(P, 100); w.run(E, "SELECT core_used(ARRAY[%s]::uuid[])", (P,))
C.add("2 an opening by one who may not see it is no use", day(P) == 100, day(P))
for source in ("worker", "queue"):   # the Brain's own sources are core_reserved_source's (records/tables.sql); no writer names "clock"
    w.run_owner(A, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"kind\": \"note\"}', %s)", (P, source))
C.add("2 the Brain's own work on it is no use", day(P) == 100, day(P))

# 3 forward only, nobody named
w.su.execute("UPDATE node_now SET used_on = current_date + 1 WHERE node = %s", (P,)); w.run(A, "SELECT core_used(ARRAY[%s]::uuid[])", (P,))
C.add("3 the day never moves back", day(P) == -1, day(P))
cols = {r[0] for r in w.rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'node_now'")}
C.add("3 the head keeps the day and not who used it", "used_on" in cols and not cols & {"used_by", "by"}, sorted(cols))
C.add("3 the application reads no row of the head itself", w.act(A, "SELECT used_on FROM node_now LIMIT 1").startswith("refused"))
finish("used_day", C, "a record's used day moves with uses by people, never by the Brain's own work")
