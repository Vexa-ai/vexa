"""Before an erase a person stops themselves, and only themselves: not "all", not the operator, not nobody; a second stop changes
nothing, and an undo takes the stop back. As core_app, a person as the caller."""
import _here
from lib import *

STOP = "SELECT core_erase_stop(%s)"

w = World("doors_erase_stop"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann = w.person(2, "Ann")

C.add('"all" cannot stop itself', w.act(ALL, STOP, (True,)).startswith("refused"))
C.add("nobody cannot stop", w.act(None, STOP, (True,)).startswith("refused"))
C.add("one who is not a record cannot stop", w.act(fid(77), STOP, (True,)).startswith("refused"))
C.add("a person stops herself", w.run(ann, STOP, (True,)) == [(True,)])
C.add("a second stop changes nothing", w.run(ann, STOP, (True,)) == [(False,)])
C.add("the undo takes the stop back", w.run(ann, STOP, (False,)) == [(True,)])
C.add("she is not erased by a stop", w.run(ann, "SELECT core_erased(%s)", (ann,)) == [(False,)])
C.add("the stop and its undo are on her record, by her",
      w.rows("SELECT body->>'op', by::text FROM fact WHERE node = %s AND source = 'erase' ORDER BY id", (ann,)) == [("begin", ann), ("resume", ann)])

finish("doors_erase_stop", C, "only a person stops themselves for an erase")
