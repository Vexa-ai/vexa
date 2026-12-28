"""A record you may not see answers exactly as one that does not exist, and many records read at once answer as each read alone.
Decisions 3 (a missing row closes) and 5 (one record is a list of one). As core_app, a person as the caller."""
import _here, json
from lib import *

READ = ("SELECT id::text, body, rev FROM core_nodes_read(%s::uuid[], NULL, NULL, 10, 10, NULL, NULL, NULL, NULL, 10, false, false, false,"
        " NULL, NULL, NULL, 10) ORDER BY id")
HEADS = "SELECT node, kind FROM core_node_heads(%s::uuid[]) ORDER BY node"

w = World("doors_unseen"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
mine = [w.node(ann, 100 + i, json.dumps({"kind": "Note", "text": "note %d" % i})) for i in range(3)]
nowhere = fid(999)

C.add("the maker reads her own record", len(w.run(ann, READ, ([mine[0]],))) == 1)
C.add("a stranger's read of it answers as a read of an id that does not exist",
      w.run(ben, READ, ([mine[0]],)) == w.run(ben, READ, ([nowhere],)) == [])
C.add("a stranger learns no kind from the heads either", w.run(ben, HEADS, (mine,)) == [])
C.add("a may_see check says no for the stranger, yes for the maker", w.may(ben, mine[0]) is False and w.may(ann, mine[0]) is True)

many = w.run(ann, READ, (mine + [nowhere],))
alone = sorted(r for m in mine for r in w.run(ann, READ, ([m],)))
C.add("three records read at once equal the three read one by one", many == alone)
C.add("an id that is not there is left out, not answered empty", len(many) == 3)

w.link(ann, ben, mine[1], SEE)
C.add("a see right opens exactly the one record", [r[0] for r in w.run(ben, READ, (mine,))] == [mine[1]])
w.unlink(ann, ben, mine[1], SEE)
C.add("taking the right back closes it again", w.run(ben, READ, (mine,)) == [])

finish("doors_unseen_is_missing", C, "a record you may not see is missing, and many reads equal reads one by one")
