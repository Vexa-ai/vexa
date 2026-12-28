"""A search finds a record by a word in it, and only for someone who may see it (decision 2: one search; decision 3: rights by rows).
As core_app, a person as the caller."""
import _here, json, time
from lib import *

SEARCH = "SELECT id::text FROM core_search(%s, 20) AS s(id)"

w = World("doors_search"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
r = w.node(ann, 100, json.dumps({"kind": "Note", "text": "the quarterly heliotrope plan"}))
other = w.node(ann, 101, json.dumps({"kind": "Note", "text": "nothing to see"}))

def found(caller, word):
    return {x[0] for x in w.run(caller, SEARCH, (word,))}

C.add("the maker finds her record by a word in it", found(ann, "heliotrope") == {r})
C.add("a word in no record finds nothing", found(ann, "zeppelinoid") == set())
C.add("a stranger finds nothing by the same word", found(ben, "heliotrope") == set())
w.link(ann, ben, r, SEE)
C.add("given the right to see, he finds it", found(ben, "heliotrope") == {r})
w.must(ann, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Note", "text": "the yearly plan"}), r))
C.add("after an edit the old word no longer finds it", found(ann, "heliotrope") == set())
C.add("and the new one does", r in found(ann, "yearly"))
C.add("an empty search answers nothing, not everything", found(ann, "") == set())

finish("doors_search_sees_only_yours", C, "a search finds by word, only what you may see")
