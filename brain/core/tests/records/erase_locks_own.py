"""An erase locks only what it erases: while a person's own erase (core_erase_self) is open, another person's write goes on at once;
the erased person's own record, written meanwhile, waits, then is gone."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
J = json.dumps
C = Checks(); DB = "erase_locks_own"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))   # an erase runs in a brain with its operator
ann, bob = w.person(1, J({"kind": "Person", "name": "ann"})), w.person(2, J({"kind": "Person", "name": "bob"}))
new = lambda who, name: w.run(who, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "name": name}),))[0][0]
EDIT = "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s"
ERASE = "SELECT core_erase_self(%s)"
a, b = new(ann, "a"), new(bob, "b")
waited, r = w.blocked_then((ann, ERASE, ("erase-locks-own-1",)), (bob, EDIT, (J({"kind": "Note", "name": "b2"}), b)))
C.add("1 an open erase of one person makes no write of another person wait", not waited and r == "ok", r)
C.add("2 the erased person's record is gone, the other person's is kept",
      w.one("SELECT count(*) FROM node WHERE id = %s", (a,)) == 0 and w.one("SELECT count(*) FROM node WHERE id = %s", (b,)) == 1)
finish("erase_locks_own", C, "an erase locks only what it erases")
