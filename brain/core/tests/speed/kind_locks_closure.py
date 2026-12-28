"""Links of one kind made at the same moment share their kind's lock, and the closure stays exact: path counts equal a walk of the links."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
J = json.dumps
C = Checks(); DB = "kind_locks_closure"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
ann = w.person(1, J({"kind": "Person", "name": "ann"}))
new = lambda name: w.run(ann, "SELECT core_node_new(%s)::text", (J({"kind": "Note", "name": name}),))[0][0]
EDIT = "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s"
n = [new("n%d" % i) for i in range(12)]
INS = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)"
pairs = [(n[i], n[(i - 1) // 2]) for i in range(1, 12)] + [(n[7], n[2]), (n[9], n[1]), (n[11], n[3])]
out = w.race([(ann, INS, p) for p in pairs])
for _ in range(4):   # a write refused with «start again» (40001) is begun again, as the API's write does (records/batch.py STARTS)
    again = [i for i, o in enumerate(out) if "start again" in o]
    for i, o in zip(again, w.race([(ann, INS, pairs[i]) for i in again])): out[i] = o
C.add("1 every link made at once is made, those refused with «start again» begun again", all(o in ("ok", "no row") for o in out) and w.one("SELECT count(*) FROM link WHERE kind = 5") == len(pairs), out)
C.add("2 the closure's own check finds no difference", w.one("SELECT core_closure_check()") == 0)
C.add("3 the closure, with path counts, equals the walk of the links", closure_truth(w.su) == closure_stored(w.su), "%d rows" % w.one("SELECT count(*) FROM closure"))
finish("kind_locks_closure", C, "links of one kind made at once keep the closure exact")
