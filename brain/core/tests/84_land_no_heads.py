"""84_land_no_heads.py · how often a landing reads node whole while no node has its node_head row, as in a database whose nodes were written
before step 103 and are not filled yet (a new database has the row for every node): for five refuse-mode kinds as often as for one, the
records once (schema step 61) and at most once more to ask whether any record has no head (step 105). The answers, and the reading once
every node has its row, are 84_land_one_read.py."""
import json
from lib import *
from land_reads import passes

w = World("core_land_no_heads"); C = Checks(); J = json.dumps
A = w.person(1, J({"kind": "Person", "name": "Ana"}))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
for i in range(2000): w.run(A, "SELECT core_node_new(%s)", (J({"kind": ("Ant", "Bee", "Cat")[i % 3], "a": i}),))
for t in ("node", "link", "node_head"): w.su.execute("ANALYZE " + t)
base, one, five = (passes(w, A, m, n, heads=False) for m, n in (("warn", 5), ("refuse", 1), ("refuse", 5)))
C.add("no node_head rows: five refuse-mode kinds read node whole as often as one kind does: the records once, and at most once more to ask whether any record has no head",
      1 <= five - base <= 2 and one == five, (base, one, five))
finish("84_land_no_heads", C, "a landing while no node has its head row: one refuse-mode kind reads node %d times, five read it %d times" % (one, five))
