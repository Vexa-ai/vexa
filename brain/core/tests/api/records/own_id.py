"""Only you create the record at your own id; the application names no other id. As core_app, a person as the caller."""
import _here
from lib import *

w = World("doors_own_id"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = fid(2), fid(3)

C.add("a person creates her own record at her own id", w.run(ann, "SELECT core_node_self(%s)::text", ("Ann",)) == [(ann,)])
C.add("a second create at the same id is refused",
      w.act(ann, "SELECT core_node_self(%s)", ("Ann again",)).startswith("refused"))
C.add("the application cannot write a node at an id it chooses",
      w.act(ann, "INSERT INTO node (id, body) VALUES (%s, 'mine now')", (ben,)).startswith("refused"))
C.add("so the id of somebody who has not come yet stays free", w.one("SELECT count(*) FROM node WHERE id = %s", (ben,)) == 0)
new = w.run(ann, "SELECT core_node_new(%s)::text", ("a note",))[0][0]
C.add("a new record gets an id the core gives, and its maker sees it", new not in (ann, ben) and w.may(ann, new))
C.add("without a caller nothing is created",
      w.act(None, "SELECT core_node_new(%s)", ("from nobody",)).startswith("refused"))

finish("doors_own_id", C, "only you create your own id")
