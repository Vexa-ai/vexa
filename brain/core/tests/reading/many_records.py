"""Reading many records in one call gives each what reading it alone gives; one record is a list of one (decision 5).
  1 for the writer and a reader: each answer of the many-read equals the read of that id alone
  2 an id the caller may not see gives no answer; a repeated id gives one
  3 the links shown are those the caller could read through the walls: a link to a record hidden from the reader is not shown"""
from lib import *

w = World("reading_many_records"); C = Checks()
WRITER, READER = w.person(500, J({"kind": "Person", "name": "writer"})), w.person(501, J({"kind": "Person", "name": "reader"}))
notes = [new(w, WRITER, {"kind": "Note", "text": "fig %d" % i}) for i in range(6)]
for n in notes[:4]: w.link(WRITER, READER, n, SEE)
w.link(WRITER, notes[0], notes[1], IN); w.link(WRITER, notes[0], notes[5], IN)          # notes[5] is hidden from the reader

READ = ("SELECT id::text, body, rev, links::text FROM core_nodes_read(%s::uuid[], NULL, NULL, 20, 5, NULL, NULL, NULL, NULL, 50, false,"
        " false, false, NULL, NULL, NULL, 20)")
# links of kind 5 (in), newest first, at most 50; grants: at most 20
read = lambda who, ids: {r[0]: r[1:] for r in w.run(who, READ, (ids,))}

for who, name in ((WRITER, "writer"), (READER, "reader")):
    many = read(who, notes)
    alone = {}
    for n in notes: alone.update(read(who, [n]))
    C.add("1 %s: each record read with the others is the record read alone" % name, many == alone)
C.add("2 the reader gets an answer only for the four it sees", set(read(READER, notes)) == set(notes[:4]))
C.add("2 a repeated id gives one answer", len(w.run(READER, READ, ([notes[0]] * 3,))) == 1)
C.add("3 the writer sees both links of the first note", notes[5] in read(WRITER, [notes[0]])[notes[0]][2])
C.add("3 the reader is not shown the link to the record hidden from it", notes[5] not in read(READER, [notes[0]])[notes[0]][2]
      and notes[1] in read(READER, [notes[0]])[notes[0]][2])

finish("reading_many_records", C, "many records in one read get what each gets alone")
