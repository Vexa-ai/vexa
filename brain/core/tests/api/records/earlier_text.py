"""An edit keeps the text before it once, whole, by whom and at which revision (decision 7). A stranger reads no earlier text.
As core_app, a person as the caller."""
import _here
from lib import *

w = World("doors_earlier"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
long = "first text " + "x" * 20000
r = w.node(ann, 100, long)
for text in ("second text", "third text"):
    w.must(ann, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (text, r))

kept = w.rows("SELECT rev, prev, by::text FROM node_rev WHERE node = %s ORDER BY rev", (r,))
C.add("two edits keep two earlier texts, one a revision", [k[0] for k in kept] == sorted(set(k[0] for k in kept)) and len(kept) == 2)
C.add("the first text is kept whole, every byte", kept and kept[0][1] == long)
C.add("the second text is kept once", sum(1 for k in kept if k[1] == "second text") == 1)
C.add("each says who wrote over it", all(k[2] == ann for k in kept))
C.add("the record reads its last text", w.one("SELECT body FROM node WHERE id = %s", (r,)) == "third text")
C.add("a stranger reads no earlier text", w.act(ben, "SELECT prev FROM node_rev WHERE node = %s", (r,)) in ("nothing",) or
      w.act(ben, "SELECT prev FROM node_rev WHERE node = %s", (r,)).startswith("refused"))

finish("doors_earlier_text", C, "an edit keeps the earlier text once, whole")
