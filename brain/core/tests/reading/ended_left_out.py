"""A record that has ended is left out of a find and a search unless the ended ones are asked for; then it is there, and only for who sees it.
  1 an ended note is not found by kind, nor by words
  2 asked with the ended ones, the writer finds it, the reader it was shown to finds it, a stranger does not
  3 the notes that did not end are found either way"""
from lib import *

w = World("reading_ended_left_out"); C = Checks()
WRITER, READER, STRANGER = (w.person(300 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("writer", "reader", "stranger")))
live = [new(w, WRITER, {"kind": "Note", "text": "pear %d" % i}) for i in range(5)]
done = [new(w, WRITER, {"kind": "Note", "text": "pear done %d" % i}) for i in range(3)]
for n in live + done: w.link(WRITER, READER, n, SEE)
for n in done: w.run(WRITER, "SELECT core_end(%s, 'done')", (n,))

for who, name in ((WRITER, "writer"), (READER, "reader")):
    C.add("1 %s: an ended note is not found by kind" % name, not set(done) & set(find(w, who, "Note")))
    C.add("1 %s: nor by words" % name, not set(done) & set(find(w, who, "Note", "pear")))
    C.add("1 %s: nor by search" % name, not set(done) & {r[0] for r in w.run(who, "SELECT x::text FROM core_search('pear', 50) x")})
    C.add("2 %s: asked with the ended ones, it is found" % name, set(done) <= set(find(w, who, "Note", ended=True)))
    C.add("3 %s: the live notes are found either way" % name, set(live) <= set(find(w, who, "Note")) and set(live) <= set(find(w, who, "Note", ended=True)))
C.add("2 a stranger finds no ended note, asked with the ended ones", find(w, STRANGER, "Note", ended=True) == [])

finish("reading_ended_left_out", C, "an ended record is left out unless asked for")
