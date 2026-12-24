"""84_land_no_heads.py · a landing while no node has its node_head row, as in a database whose nodes were written before step 103 and are
not filled yet (a new database has the row for every node). It never reads node whole, for one refuse-mode kind or for five: it finds
the records of its kinds through the index node_b2_kind (step 116). And it finds them all: a kind its records miss is refused, with
every one of them counted, one holding a surrogate escape included, which that index keeps apart. The answers, and the reading once
every node has its row, are 84_land_one_read.py."""
import json
import psycopg
from lib import *
from land_reads import K2, land_setup, passes

w = World("core_land_no_heads"); C = Checks(); J = json.dumps
A = w.person(1, J({"kind": "Person", "name": "Ana"}))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
for i in range(2000): w.run(A, "SELECT core_node_new(%s)", (J({"kind": ("Ant", "Bee", "Cat")[i % 3], "a": i}),))
w.run(A, "SELECT core_node_new(%s)", (J({"kind": "Ant", "a": "\U0001f600"}),))   # json.dumps writes it as two surrogate escapes
for t in ("node", "link", "node_head"): w.su.execute("ANALYZE " + t)
base, one, five = (passes(w, A, m, n, heads=False) for m, n in (("warn", 5), ("refuse", 1), ("refuse", 5)))
C.add("no node_head rows: neither one refuse-mode kind nor five read node whole", (base, one, five) == (0, 0, 0), (base, one, five))


def lands(name, fields):
    """what a landing of one refuse-mode kind answers while no node has a head: None, or its refusal"""
    st = land_setup(w, A, "one " + name + J(fields), 1, K2(name, "refuse", fields))
    try:
        with w.su.transaction(force_rollback=True):
            w.su.execute("SELECT set_config('core.caller', %s, true)", (A,)); w.su.execute("DELETE FROM node_head")
            w.su.execute("SELECT b2_land_kinds(%s, %s, NULL, 'one')", (ALL, st))
    except psycopg.Error as e: return e.diag.message_primary


no = lands("Ant", {})
C.add("no node_head rows: a kind its records miss is refused, all 668 of them counted", no is not None and no.startswith("kind Ant") and "(668 " in no, no)
C.add("no node_head rows: the same kind, once it declares their field, lands", lands("Ant", {"a": {}}) is None)
finish("84_land_no_heads", C, "a landing while no node has its head row: one refuse-mode kind reads node whole %d times, five %d times" % (one, five))
