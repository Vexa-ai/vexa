"""A find answers only what the caller may see now, and a right that goes closes at once (decision 3: rows only; a missing row closes).
  1 the owner finds all its notes; a stranger finds none
  2 a reader finds what it was granted: directly, through a group at any depth, inside a collection it sees
  3 a grant removed, or one whose term passed, closes at once: the record is not found
  4 no caller, or a caller that has ended, finds nothing
Every person here is invented; every record is a short note with the word «plum»."""
from lib import *

w = World("reading_sees_only"); C = Checks()
OWNER, READER, STRANGER, GONE = (w.person(100 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("owner", "reader", "stranger", "gone")))
note = lambda i: new(w, OWNER, {"kind": "Note", "text": "plum %d" % i})
direct, by_group, by_parent, in_box, removed, lapsing, hidden = (note(i) for i in range(7))

team = new(w, OWNER, {"kind": "Group", "name": "team"}); parent = new(w, OWNER, {"kind": "Group", "name": "parent"})
w.link(OWNER, team, team, SEE); w.link(OWNER, parent, parent, SEE)
w.join(OWNER, READER, team); w.link(OWNER, team, parent, MEMBER)                       # reader is in team, team is in parent
box = new(w, OWNER, {"kind": "Collection", "name": "box"}); w.link(OWNER, in_box, box, IN)

w.link(OWNER, READER, direct, SEE)
w.link(OWNER, team, by_group, SEE)
w.link(OWNER, parent, by_parent, SEE)
w.link(OWNER, READER, box, SEE)
w.link(OWNER, READER, removed, SEE)
w.must(OWNER, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (READER, lapsing))
w.link(OWNER, GONE, direct, SEE)

all_notes = {direct, by_group, by_parent, in_box, removed, lapsing, hidden}
C.add("1 the owner finds every note it wrote", set(find(w, OWNER, "Note", "plum")) == all_notes)
C.add("1 a stranger finds none of them", find(w, STRANGER, "Note", "plum") == [])

seen = set(find(w, READER, "Note", "plum"))
C.add("2 a reader finds what was granted to it directly", direct in seen)
C.add("2 a reader finds what was granted to its group, and to a group its group is in", {by_group, by_parent} <= seen)
C.add("2 a reader finds what lies inside a collection it sees", in_box in seen)
C.add("2 a reader never finds what was granted to nobody it is", hidden not in seen)

w.unlink(OWNER, READER, removed, SEE)
C.add("3 a grant removed closes at once", removed not in find(w, READER, "Note", "plum"))
C.add("3 a grant whose term passed closes when it passes", until(lambda: lapsing not in find(w, READER, "Note", "plum"), 10))
C.add("3 the reader's other notes stay found", {direct, by_group, by_parent, in_box} <= set(find(w, READER, "Note", "plum")))

C.add("4 no caller finds nothing", w.run(None, FIND, ("Note", "plum", None, None, False, None, False, 50)) == [])
w.run_owner(GONE, "SELECT core_end_rec(%s, 'node.end', '{\"reason\": \"person\", \"because\": null}'::jsonb)", (GONE,))
C.add("4 a caller that has ended finds nothing, though its grant stands", find(w, GONE, "Note", "plum") == [])

finish("reading_sees_only", C, "a find answers only what the caller may see now")
