"""An open write makes nobody wait who does not change the same record; who does change it waits for it."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
J = json.dumps
C = Checks(); DB = "open_write_waits"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
ann = w.person(1, J({"kind": "Person", "name": "ann"}))
new = lambda name: w.run(ann, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "name": name}),))[0][0]
EDIT = "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s"
a, b = new("a"), new("b")
body = lambda s: J({"kind": "Note", "name": s})
waited, r = w.blocked_then((ann, EDIT, (body("a1"), a)), (ann, EDIT, (body("b1"), b)))
C.add("1 a write on another record goes on at once", not waited and r == "ok", r)
waited, r = w.blocked_then((ann, EDIT, (body("a2"), a)), (ann, "SELECT body FROM node WHERE id = %s", (a,)))
C.add("2 a read of the record being written goes on at once", not waited and r == "ok", r)
waited, r = w.blocked_then((ann, EDIT, (body("a3"), a)), (ann, EDIT, (body("a4"), a)))
C.add("3 a write on the same record waits for it, then is made", waited and r == "ok", r)
finish("open_write_waits", C, "an open write makes nobody wait who does not change the same record")
