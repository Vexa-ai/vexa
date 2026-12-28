"""An edit, an end and its undo need the right to change; seeing is not enough. A refused write leaves the record as it was.
As core_app, a person as the caller."""
import _here
from lib import *

w = World("doors_change"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
r = w.node(ann, 100, "draft")
w.link(ann, ben, r, SEE)
EDIT = "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s"

C.add("one who only sees cannot edit", w.act(ben, EDIT, ("ben was here", r)) != "done")
C.add("one who only sees cannot end", w.act(ben, "SELECT core_end(%s, 'done')", (r,)).startswith("refused"))
C.add("the record is as it was", w.one("SELECT body FROM node WHERE id = %s", (r,)) == "draft")
C.add("an end names its reason in one word", w.act(ann, "SELECT core_end(%s, 'two words')", (r,)).startswith("refused"))

w.link(ann, ben, r, CHANGE)
C.add("with the right to change he edits", w.act(ben, EDIT, ("second draft", r)) == "done")
C.add("and ends it", w.act(ben, "SELECT core_end(%s, 'done')", (r,)) == "seen")
C.add("an ended record says when it ended", w.run(ann, "SELECT core_ended_at(%s)", (r,))[0][0] is not None)
C.add("its undo brings it back", w.act(ann, "SELECT core_unend(%s, 'again')", (r,)) == "seen"
      and w.run(ann, "SELECT core_ended_at(%s)", (r,))[0][0] is None)

finish("doors_change_needs_right", C, "an edit and an end need the right to change")
